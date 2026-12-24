"""PlaySession 믹스인들이 같이 쓰는 import·상수·도우미와 GameEngine (원래 gameplay.py 앞부분)."""
from collections import OrderedDict, deque
from copy import deepcopy
from dataclasses import asdict, fields
import hashlib
import json
import math
from pathlib import Path
import re
from secrets import token_urlsafe
from threading import Event as CancellationEvent, RLock
import time

from diagnostic_export import current_request_id, current_stage
from diagnostic_export import public_snapshot, enrich_turn
from evidence import covered_handoff
from actions import plain_text, nonexecution_reason, explicit_acceptance, shopping_intent, descent_request, descent_intent, plan_commit_style, public_roles, imperative_action_request, descend
from campaign import CONVERSATION_MILESTONES, EARLY_AMBIENT_ACTIONS, INTRODUCTION_SOURCES, NPC_STAGE, ROOM_STAGE, ROOM_INTRODUCTIONS, INTRODUCTION_CONTENT, INTRODUCTION_SPEECH, OBSERVATION_INTRODUCTIONS, pending_stage, reached
from game.content import Content, npc_name
from game.dice import Dice, DICE_EXPR
from game.engine import Engine, fmt_money
from game.events import josa
from campaign import CampaignProgressionMixin, extend_campaign, migrate_scene3_state, migrate_scene3_choice_id, chapter_arrived_npcs
from evidence import (project_scenario_handoff, record_displayed_room_entry_observations,
                      public_room_entry_observations, record_displayed_choice_observations,
                      inspiration_choice_source, ROOM_ENTRY_OBSERVATIONS_KEY)
from game.events import Event, ChoiceView
from game.model import Character, GameState, ABILITY_KO
from game.startup import apply_starting_equipment
from actions import apply_preparation_loadout, well_preparation_hint, build_descent_plan, WORLD_PRESENTATION_POLICY, present_world_observation, world_action_label
from actions import equipment_rows
from state_projection import (new_ledger, before_action, record_action, restore_ledger,
    player_party, npc_party, player_snapshot, model_state,
    native_conversation_history)


TRANSACTION_BINDINGS = json.loads(Path(__file__).resolve().parent.parent.joinpath("transaction_bindings.json").read_text(encoding="utf-8"))

# 원본 엔진의 한 지역 안에서 실제로 드나드는 공간만 화면·상호작용 층으로 나눕니다.
MARKET_SPACES = {
    "village_market:forge": {"name": "대장간", "npc_id": "scn-m-npc-smith", "service": "shop"},
    "village_market:inn": {"name": "여관", "npc_id": "scn-m-npc-innkeeper", "service": "inn"},
}

# 지도에서 같은 목적지를 부르는 공개 이름입니다. 행동을 강제하는 예외가 아닙니다.
# 예: '우물 광장'과 '우물가'의 부분 일치보다 우물 자체의 지도 별칭을 우선합니다.
# 별칭이 가리키는 장소가 잠겼다면 다른 장소로 대체하지 않고 조건을 안내합니다.
PLACE_NAME_ALIASES = {"well_side": ("우물",)}
# 눈치로 저절로 알아채는 기술 (SRD 수동 점수: 10 + 수정치). 이 기술 판정이 걸린 조사 행동만 수동 점수로 가린다
NOTICE_SKILLS = {"perception", "insight", "investigation"}

# 긴 이동 동사를 먼저 읽습니다. '돌아간다'를 목적지의 '돌아' + '간다'로
# 나누면 공개 지도에 없는 목적지가 되어 귀환 경로를 찾지 못합니다.
_BASIC_GO = r"(?:간다|갑니다|가요|가겠다|가겠습니다|갈게요|가본다|가봅니다|가볼게요|가보겠습니다)"
_TRAVEL_GO = r"(?:(?:되)?돌아\s*" + _BASIC_GO + r"|" + _BASIC_GO + r")"


def _question_form(message):
    """문장 끝의 질문 표지는 실제 행동 실행보다 우선합니다."""
    text = message.strip().strip('"“”‘’')
    if text.startswith("**") and text.endswith("**"):
        text = text[2:-2].strip()
    if re.search(r"[?？]\s*$|(?:까요|나요|습니까|입니까|인가요|는지요|은지요|인지요|(?<!니)까|느냐|냐)[.!。！]?\s*$", text):
        return True
    formal = re.search(r"([가-힣])니까[.!。！]?\s*$", text)
    # 격식 질문의 받침 ㅂ + 니까와 원인 설명의 ~하니까를 구별합니다.
    return bool(formal and (ord(formal[1]) - ord("가")) % 28 == 17)


def _information_question(message):
    """정보를 묻는 질문이 인사와 섞였다는 이유로 근거 없이 처리되지 않게 합니다."""
    explanation = re.search(r"(?:알려|설명해|말씀해)\s*(?:주실|주시겠|줄\s*수|주세요|주십시오|줘)", message)
    if explanation:
        return True
    if not _question_form(message):
        return False
    # '어떻게 지내세요' 같은 안부의 어떻게만으로는 정보 질문을 강제하지 않습니다.
    return bool(re.search(r"누구|누군|누가|어디|어딘|무엇|무슨|언제|얼마|몇|왜|어떤", message))




def _navigation_request(message):
    """단순 이동 선언의 목적지와 방향을 나눕니다. 질문·복합 행동은 실행하지 않습니다."""
    if _question_form(message):
        return None
    text = message.strip().strip("*").strip().rstrip(".!。！").strip()
    labelled = bool(re.match(r"^(?:\[이동\]|이동\s*:)", text))
    text = re.sub(r"^(?:\[이동\]|이동\s*:)\s*", "", text)
    text = re.sub(r"^(?:(?:나는|내가|저는|제가|우리는|우리가|일행은|일행이|그럼|그러면|이제|먼저|일단|다시|직접)\s+|(?:지금|바로|나를|저를|우리를|일행을)\s*)+", "", text)
    requested = re.fullmatch(r"(?P<target>.+?(?:쪽으로|으로|까지|로|에))\s*(?:보내|데려\s*가|이동\s*시켜)\s*(?:줘|주세요|주시오|주십시오)", text)
    if requested:
        # 목적지 조사가 있는 자기 이동 요청만 기존 이동 선언과 같은 경로로 보냅니다.
        # 사람·물품을 보내는 요청이나 인용·가정은 이동 실행으로 바꾸지 않습니다.
        target = requested["target"]
        if nonexecution_reason(message) or re.search(r'''["“”‘’']|에게|한테|께|(?:을|를)(?:\s|[,，]|$)''', target):
            return None
        text = target + " 간다"
    go = _BASIC_GO
    verbs = (("meet", r"(?:찾아\s*" + go + r"|(?:만나러|이야기하러|대화하러)\s*" + go
              + r"|만난다|만납니다|이야기한다|대화한다|말을\s*건다)"),
             ("down", r"내려\s*" + go), ("up", r"올라\s*" + go),
             ("enter", r"들어\s*" + go), ("exit", r"나" + go),
             ("travel", _TRAVEL_GO + r"|이동(?:한다|합니다|하겠다|하겠습니다|할게요)|향(?:한다|합니다|하겠습니다)"))
    for direction, verb in verbs:
        match = re.fullmatch(r"(?P<target>.*?)\s*(?:" + verb + r")", text)
        if not match:
            continue
        target = match["target"].strip()
        # '밧줄을 묶고 내려간다'의 장비 사용까지 단순 이동으로 생략하지 않습니다.
        if re.search(r"(?:하고|묶고|열고|사고|한\s*뒤|해서|하며|찾아|만나러|찾으러|이야기하러|대화하러)", target):
            return None
        target = re.sub(r"\s*(?:으로|쪽으로|까지|로|에게|한테|와|과|을|를|에)\s*$", "", target).strip()
        origin = re.fullmatch(r"(?P<origin>.+?)(?:에서|로부터)\s*(?P<destination>.+)", target)
        result = {"target": origin["destination"].strip() if origin else target, "direction": direction}
        if origin:
            result["origin"] = origin["origin"].strip()
        return result
    return {"target": text, "direction": "travel"} if labelled and text else None


def _navigation_target_score(target, label):
    """전체 이름을 우선하고, 짧은 이름은 후보가 하나일 때만 쓰도록 점수화합니다."""
    key = lambda value: re.sub(r"[\W_]+", "", re.sub(r"\([^)]*\)", "", value)).casefold()
    wanted, name = key(target), key(label)
    if not wanted or not name:
        return 0
    if wanted == name:
        return 3
    return 1 if len(wanted) >= 2 and wanted in name else 0


class GameEngine(CampaignProgressionMixin, Engine):
    """게임 규칙에 개발자 조작을 명시적으로 추가한 엔진입니다."""

    def __init__(self, *args, **kwargs):
        self.developer = False
        self.next_success = False
        self.pending_roll_override = None
        super().__init__(*args, **kwargs)
        apply_starting_equipment(self)
        # 기본 무기·방어구와 금액은 유지하고 새 게임의 탐사 가방만 구성합니다.
        # 최초 체크포인트도 같은 가방·메디킷 사용횟수를 저장해야 합니다.
        apply_preparation_loadout(self)
        self._save_checkpoint("게임 시작")

    def _level_up(self, char, to_level):
        """고정 HP 방식에 드워프의 레벨당 추가 HP도 적용합니다."""
        events = []
        while char.level < to_level:
            char.level += 1
            dwarf_bonus = 1 if "dwarven_toughness" in char.traits else 0
            gain = max(1, self.c.rules["fixed_hp_per_level"][char.cls] + char.mod("con") + dwarf_bonus)
            char.hp_max += gain
            char.hp += gain
            char.hd_left += 1
            self.init_resources(char)
            events.append(Event("status", f"{josa(char.name, '가')} {char.level}레벨이 되었다. 최대 HP +{gain} → {char.max_hp}"))
        return events

    def _long_rest(self, cost_per_person):
        """원본 회복·시간·저장 규칙을 실행한 뒤 실제 장소에 맞춰 표시합니다."""
        cost = cost_per_person * sum("dead" not in member.conditions for member in self.s.party)
        events = super()._long_rest(cost_per_person)
        if not any(event.kind == "rest" for event in events):
            return events
        room = self.c.rooms[self.s.room]
        for event in events:
            if event.kind == "rest":
                place = "여관에서 하룻밤을 보냈다." if self.s.room == "village_market" else (
                    room["name"] + "에서 긴 휴식을 마쳤다.")
                event.text = place + " (긴 휴식: HP와 체력 주사위를 모두 회복) 종소리는 밤새 이어졌다."
        return [event for event in events if not (
            cost == 0 and event.kind == "gold" and event.text.startswith("숙박비 "))]

    def _force(self, event):
        if not self.developer:
            return None
        actor = event.data.get("char", event.data.get("actor"))
        override = self.pending_roll_override
        if override is not None and actor == override["actor_id"] and event.data.get("side") != "enemy":
            success = override["success"]
            self.pending_roll_override = None
        elif self.next_success and actor == self.hero.id:
            success, self.next_success = True, False
        elif (event.data.get("side") != "enemy" and actor in {member.id for member in self.s.party}
              and event.data.get("success", event.data.get("hit")) is False):
            success = True                  # 개발자 모드: 일행의 판정·구원·공격은 운으로 실패하지 않는다 (엔딩 시험용)
        else:
            return None
        self.s.vars["developer_used"] = True
        event.data["developer_override"] = True
        event.data["developer_forced_outcome"] = "success" if success else "failure"
        event.data["natural_success"] = event.data.get("success", event.data.get("hit"))
        if "hit" in event.data:
            event.data["hit"] = success
            if not success:
                event.data["crit"] = False
        else:
            event.data["success"] = success
        # 실제 주사위 값은 남기고, 테스트용 결과 변경을 별도로 표시합니다.
        label = "성공" if success else "실패"
        event.text = event.text.split("→", 1)[0] + f"→ {label} [개발자: 결과 강제 {label}]"
        return success

    def roll_check(self, char, chk, method_index=None):
        ok, event = super().roll_check(char, chk, method_index)
        forced = self._force(event)
        return (ok if forced is None else forced), event

    def roll_save(self, char, ability, dc, advantage=False, avoids=None):
        ok, event = super().roll_save(char, ability, dc, advantage, avoids)
        forced = self._force(event)
        return (ok if forced is None else forced), event

    def _attack_roll(self, monster, bonus, label):
        hit, critical, mode, event = super()._attack_roll(monster, bonus, label)
        forced = self._force(event)
        if forced is not None:
            hit, critical = forced, critical if forced else False
        return hit, critical, mode, event

    def require_developer(self):
        if not self.developer:
            raise ValueError("개발자 모드를 먼저 켜세요.")

    def arm_success(self):
        self.require_developer()
        self.next_success = True
        return [Event("developer", "다음 플레이어 능력 판정·구원·공격 1회를 성공시킵니다. 적의 굴림에는 적용되지 않습니다.")]

    def force_victory(self):
        self.require_developer()
        if not self.s.combat:
            raise ValueError("진행 중인 전투가 없습니다.")
        for enemy in self.living_enemies():
            enemy["hp"], enemy["out"] = 0, "dead"
            self.s.combat["xp"] += self.c.monsters[enemy["kind"]].get("xp", 0)
        self.s.vars["developer_used"] = True
        return [Event("developer", "개발자 조작으로 전투를 승리 처리했습니다.")] + self._end_combat("victory")

    def full_heal(self):
        self.require_developer()
        self.s.ended = ""
        self.hero.conditions.clear()
        self.hero.hp_max_loss = 0
        self.hero.ability_loss.clear()
        self.hero.hp = self.hero.max_hp
        self.init_resources(self.hero)
        self.s.vars["developer_used"] = True
        return [Event("developer", "개발자 조작으로 HP·상태·직업 자원을 회복했습니다.")]


def _jsonable(value):
    if isinstance(value, set):
        return [_jsonable(v) for v in sorted(value)]
    if isinstance(value, (tuple, list)):
        return [_jsonable(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    return value


def _tuples(value):
    return tuple(_tuples(v) for v in value) if isinstance(value, list) else value


# 믹스인 파일들이 밑줄 이름까지 그대로 쓰도록 전부 내보낸다
__all__ = [name for name in dir() if not name.startswith("__")]
