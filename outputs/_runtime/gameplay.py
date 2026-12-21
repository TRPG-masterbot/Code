# 출력 — 배준호 · 마지막 수정: 2026-12-16 17:07 (한국시간)
"""게임 상태·행동·AI 대화를 연결합니다.

규칙 판정은 game.Engine, 대사 생성은 전달받은 출력 모듈이 담당합니다.
자연어로 제안된 행동은 확인을 받고, 버튼이나 **행동** 선언은 직접 실행합니다.
"""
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


TRANSACTION_BINDINGS = json.loads(Path(__file__).with_name("transaction_bindings.json").read_text(encoding="utf-8"))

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


class PlaySession:
    """접속자 한 명의 게임과 대화. 다른 접속자의 상태를 공유하지 않습니다."""

    def __init__(self, content, api, character, seed=None):
        content = extend_campaign(content)
        self.content, self.api = content, api
        self.engine = GameEngine(content=content, char_id=character, seed=seed)
        self.messages, self.histories, self.audit = [], {}, []
        self.engine._public_observation_messages = self.messages
        # 채팅 원문과 별도로 턴별 측정값을 보존합니다. 미측정 값은 None입니다.
        self.turn_records = []
        self._active_route_diagnostics = None
        self._failed_dialogue = None
        self.diagnostics_meta = {"schema": "trpg_output_diagnostics_1",
            "model": api.get("MODEL_NAME") if api else None, "code_sha256": None,
            "version_hash": api.get("_bae_loaded_runtime_fingerprint") if api else None,
            "model_digest": None, "quantization": None, "options": None, "output_version": None,
            "runtime_info": {}, "gpu": None}
        self._refresh_diagnostics_meta()
        self.npc = ""
        self.scene_focus_explicit = False  # 장면/게임 마스터를 직접 고른 상태
        self.pending = None
        self.revision = 0
        self.last_result = None
        self.debug = {}
        self.last_status = "게임을 시작했습니다."
        self.rule_mode = "available"
        self.suggestions = []
        self._recommendation_epoch = 0
        self._recommendation_cancel = CancellationEvent()
        self._pending_recommendation = None
        self._active_recommendation_job_id = None
        self.last_generation_seconds = 0.0
        self.action_generation_calls = 0
        self.turn_intent = None
        self.transaction_ledger = new_ledger()
        self.turn_needs_information = False
        self.turn_needs_state = False
        self.last_input_kind = None
        self.action_plan = None
        self.disclosure_obligations = []
        self.disclosure_state = {}
        self._current_input_before = None
        self._travel_transit = False
        # 되돌리기 기록은 현재 게임과 불러오기 이후의 이력에만 속합니다.
        self._game_id = token_urlsafe(12)
        self._history_epoch = 0
        self._developer_snapshots = []
        self._developer_snapshot_serial = 0
        self._restoring_developer_snapshot = False
        self.memory_session = api["create_memory_session"]() if api else None
        self._record(self.engine.opening, player_input="게임을 시작한다", opening_scene=True)
        auto = self.content.rooms[self.engine.s.room].get("auto_meet")
        if auto and auto in self.content.cards:
            card = self.content.cards[auto]
            approach = self._approach(card)
            if approach in {choice.id for choice in self.choices()}:
                self._record(self.engine.choose(approach), choice_id=approach,
                             player_input=self.content.choices[approach]["label"])
            else:
                self.talk_to(npc_name(card))
        self.refresh_suggestions()
        self._capture_developer_checkpoint("게임 시작")

    def _refresh_diagnostics_meta(self, backend=None):
        """출력 연결이 실제로 확인한 모델·GPU 정보를 복사 기록에도 보존합니다."""
        metadata = {}
        read_metadata = self.api.get("diagnostics_metadata") if self.api else None
        if callable(read_metadata):
            try:
                value = read_metadata()
                if isinstance(value, dict):
                    metadata = deepcopy(value)
            except Exception:
                pass  # 진단 정보 조회 실패 때문에 기존 게임 처리를 중단하지 않습니다.
        if isinstance(backend, dict):
            runtime = metadata.get("runtime_info")
            request_runtime = backend.get("runtime_info")
            metadata.update(deepcopy(backend))
            if isinstance(runtime, dict) and isinstance(request_runtime, dict):
                metadata["runtime_info"] = {**deepcopy(runtime), **deepcopy(request_runtime)}
        details = metadata.get("model_details")
        details = details if isinstance(details, dict) else {}
        for key, value in (("model", metadata.get("model")),
            ("code_sha256", metadata.get("source_sha256")),
            ("output_version", metadata.get("output_version")),
            ("model_digest", metadata.get("model_digest", metadata.get("digest"))),
            ("quantization", metadata.get("quantization") or details.get("quantization_level"))):
            if isinstance(value, str):
                self.diagnostics_meta[key] = value
        runtime = metadata.get("runtime_info")
        if isinstance(runtime, dict):
            previous = self.diagnostics_meta.get("runtime_info")
            self.diagnostics_meta["runtime_info"] = {
                **(deepcopy(previous) if isinstance(previous, dict) else {}), **deepcopy(runtime)}
            if isinstance(runtime.get("gpu"), str):
                self.diagnostics_meta["gpu"] = runtime["gpu"]
        return metadata

    def _record_turn_diagnostics(self, kind, message, payload, result, started, *,
                                 route_debug=None, blocks=None, error=None, history=None):
        """실제 전달·생성·엔진 결과의 공개 필드만 한 턴에 한 번 복사합니다.

        카드 원문이나 전체 입력 payload를 다시 수집하지 않습니다. 검색 근거는
        팀 I3가 반환한 목록만 사용하고, 미측정 시간·토큰을 0으로 추정하지 않습니다.
        """
        payload = payload if isinstance(payload, dict) else {}
        result = result if isinstance(result, dict) else {}
        if getattr(self, "_collecting_purchase_receipts", False) and kind == "action":
            # 개별 거래의 상태·장부는 보관하지만 화면에는 뒤의 합산 영수증만 표시합니다.
            result = {**result, "text": "", "blocks": [], "response_origin": "transaction_unit_record"}
            blocks = []
        handoff = payload.get("input_handoff", payload)
        handoff = handoff if isinstance(handoff, dict) else {}
        route = dict(route_debug if isinstance(route_debug, dict) else self._active_route_diagnostics or {})
        if isinstance(self._current_input_before, dict):
            route.setdefault("input_before", deepcopy(self._current_input_before))
        measured = handoff.get("input_metrics") or {}
        measured = measured if isinstance(measured, dict) else {}
        number = lambda value: value if type(value) in (int, float) and math.isfinite(value) else None
        stages = result.get("stage_metrics", getattr(error, "stage_metrics", None))
        stages = stages if isinstance(stages, list) else []
        stage_rows = [{key: deepcopy(row[key]) for key in
            ("seconds", "load_seconds", "prompt_seconds", "decode_seconds", "input_tokens",
             "output_tokens", "done_reason", "generation_limit", "stage")
            if key in row and isinstance(row[key], (str, int, float, bool, type(None)))}
            for row in stages if isinstance(row, dict)]
        for copied, original in zip(stage_rows, (row for row in stages if isinstance(row, dict))):
            if isinstance(original.get("request_options"), dict):
                copied["request_options"] = {key: value for key, value in original["request_options"].items()
                    if key in {"num_ctx", "num_predict", "sample", "temperature", "top_p", "top_k", "seed", "thinking", "structured_response"}
                    and isinstance(value, (str, int, float, bool, type(None)))}
            if isinstance(original.get("validation"), dict):
                copied["validation"] = deepcopy(original["validation"])
            # 받은 검색 결과 전체와 각 요청에서 실제로 사용한 자료를 구분합니다.
            # 자유 대화의 첫 요청은 새 검색 원문을 사용하지 않아 빈 목록입니다.
            if isinstance(original.get("text"), str):
                copied["text"] = original["text"]
            if isinstance(original.get("messages"), list):
                copied["messages"] = [{"role": row["role"], "content": row["content"]}
                    for row in original["messages"] if isinstance(row, dict)
                    and row.get("role") in {"system", "user", "assistant"}
                    and isinstance(row.get("content"), str)]
            if isinstance(original.get("provided_sources"), list):
                copied["provided_sources"] = [{key: deepcopy(row.get(key, (row.get("metadata") or {}).get(key)))
                    for key in ("label", "source", "card_id", "title", "page", "score", "text")
                    if isinstance(row.get(key, (row.get("metadata") or {}).get(key)), (str, int, float, bool, type(None)))}
                    for row in original["provided_sources"] if isinstance(row, dict)]
        durations = [number(row.get("seconds")) for row in stage_rows]
        # 형식 재작성과 의미 대조는 다른 작업입니다. 두 번째 요청이라는 이유만으로
        # 모두 형식 교정 시간으로 합치지 않습니다.
        repairs = [number(row.get("seconds")) for row in stage_rows
                   if row.get("stage") in {"format_repair", "source_rebuild"}]
        meaning_checks = [number(row.get("seconds")) for row in stage_rows
                          if row.get("stage") == "semantic_review"]
        generation = number(result.get("generation_seconds"))
        if generation is None and durations and all(value is not None for value in durations):
            generation = sum(durations)
        repair = (sum(repairs) if repairs and all(value is not None for value in repairs)
                  else number(result.get("format_repair_seconds")))
        meaning_seconds = (sum(meaning_checks) if meaning_checks and all(value is not None for value in meaning_checks)
                           else number(result.get("meaning_review_seconds")))
        sources, counts = [], {}
        context = handoff.get("retrieved_context")
        groups = (("rules", "rules"), ("scenarios", "scenarios"))
        if not isinstance(context, dict):
            context = handoff.get("retrieval") or {}
            groups = (("rule_results", "rules"), ("scenario_results", "scenarios"))
        for key, label in groups:
            rows = context.get(key) if isinstance(context, dict) else None
            counts[label] = len(rows) if isinstance(rows, list) else None
            for row in rows if isinstance(rows, list) else []:
                if not isinstance(row, dict):
                    continue
                meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
                sources.append({name: deepcopy(row.get(name, meta.get(name))) for name in
                    ("source", "card_id", "title", "page", "score", "text")
                    if isinstance(row.get(name, meta.get(name)), (str, int, float, bool, type(None)))})
        versions = result.get("versions", getattr(error, "versions", None)) or {}
        backend = result.get("backend", getattr(error, "backend", None)) or {}
        versions = versions if isinstance(versions, dict) else {}
        backend = self._refresh_diagnostics_meta(backend if isinstance(backend, dict) else {})
        for key, value in (("model", backend.get("model")),
            ("code_sha256", versions.get("output_code_sha256")),
            ("output_version", versions.get("output_version", backend.get("output_version"))),
            ("model_digest", backend.get("model_digest", backend.get("digest"))),
            ("quantization", backend.get("quantization") or
                (backend.get("model_details") or {}).get("quantization_level"))):
            if isinstance(value, str):
                self.diagnostics_meta[key] = value
        if isinstance(backend.get("options"), dict):
            self.diagnostics_meta["options"] = {key: value for key, value in backend["options"].items()
                if key in {"temperature", "top_p", "top_k", "num_ctx", "num_predict", "seed", "repeat_penalty", "sample", "thinking"}
                and isinstance(value, (str, int, float, bool, type(None)))}
        state = self.rag_state()
        public_state = {key: deepcopy(state[key]) for key in
            ("scene", "current_room", "inventory", "gold_cp", "money", "hero", "combat") if key in state}
        controller_event = payload.get("controller_event")
        event = (controller_event if isinstance(controller_event, dict) else self.last_result or {}) if kind == "action" else {}
        delta = event.get("engine_delta") or {}
        public_delta = {key: deepcopy(delta[key]) for key in
            ("executed_action_id", "executed_action_ids", "room_before", "room_after", "method_index",
             "gold_cp_change", "inventory_changes", "hp_change", "engine_pending") if key in delta}
        raw_guard = result.get("response_guard", getattr(error, "guard_report", None))
        guard = ({key: deepcopy(raw_guard[key]) for key in
            ("status", "valid", "errors", "warnings", "repaired", "checks", "reason", "issues", "hard_issues", "scope",
             "protected_fact_validation", "protected_fact_fallback") if key in raw_guard}
            if isinstance(raw_guard, dict) else None)
        turn_started = number(route.get("_turn_started"))
        if turn_started is None:
            turn_started = started
        def token_total(key):
            value = number(result.get(key))
            values = [number(row.get(key)) for row in stage_rows]
            return value if value is not None else (sum(values) if values
                and all(item is not None for item in values) else None)
        def prompt_messages(value):
            if not isinstance(value, list):
                return None
            return [{"role": row["role"], "content": row["content"]} for row in value
                if isinstance(row, dict) and row.get("role") in {"system", "user", "assistant", "tool"}
                and isinstance(row.get("content"), str)]
        input_trace = handoff.get("input_trace") or {}
        input_trace = input_trace if isinstance(input_trace, dict) else {}
        upstream = handoff.get("upstream_handoff") or {}
        upstream = upstream if isinstance(upstream, dict) else {}
        query = result.get("retrieval_query", getattr(error, "retrieval_query", input_trace.get("retrieval_query")))
        reply_to = result.get("reply_to", getattr(error, "reply_to", None))
        if isinstance(reply_to, dict):
            reply_to = {key: value for key, value in reply_to.items()
                if key in {"role", "text", "content", "speaker_id", "speaker"}
                and isinstance(value, (str, type(None)))}
        elif not isinstance(reply_to, str):
            reply_to = None
        actor = payload.get("actor_context") or {}
        active_npc = ({key: actor[key] for key in ("name", "card_id", "speaker_id")
                       if isinstance(actor.get(key), str)} if isinstance(actor, dict) else None)
        actual_options = (stage_rows[-1].get("request_options") if stage_rows else None)
        attempted_options = result.get("request_options", getattr(error, "request_options", None))
        if isinstance(attempted_options, dict):
            actual_options = {key: value for key, value in attempted_options.items()
                if key in {"num_ctx", "num_predict", "sample", "temperature", "top_p", "top_k", "seed",
                           "thinking", "think", "structured_response", "repeat_penalty"}
                and isinstance(value, (str, int, float, bool, type(None)))}
        if actual_options is None and isinstance(backend.get("options"), dict):
            actual_options = deepcopy(self.diagnostics_meta.get("options"))
        next_id = self.turn_records[-1]["turn_id"] + 1 if self.turn_records else 1
        self.turn_records.append({"turn_id": next_id, "request_id": current_request_id(), "kind": kind,
            "input": {"text": route.get("_player_input", message), "request": message,
                      "kind": "action" if kind == "action" else self.last_input_kind or "speech",
                      "npc_name": payload.get("npc_name", self.npc if kind == "dialogue" else ""),
                      "original_player_input": input_trace.get("original_player_input", handoff.get("player_input")),
                      "retrieval_query": query if isinstance(query, str) else None,
                      "upstream_player_input": upstream.get("player_input"),
                      "retry_of_turn_id": route.get("retry_of_turn_id")},
            "status": "error" if error is not None else "completed",
            "timing": {"search_seconds": number(measured.get("search_seconds")),
                "handoff_seconds": number(measured.get("handoff_seconds")),
                "input_seconds": number(route.get("seconds")),
                "input_pipeline_seconds": number(measured.get("total_seconds")),
                "classification_seconds": number(route.get("classification_seconds")),
                "mapper_seconds": number(route.get("mapper_seconds")),
                "generation_seconds": generation, "modelgen_seconds": durations[0] if durations else None,
                "repair_seconds": repair, "meaning_review_seconds": meaning_seconds,
                "total_seconds": round(time.perf_counter() - turn_started, 6)},
            "tokens": {"input": token_total("input_tokens"), "output": token_total("output_tokens")},
            "stage_metrics": stage_rows, "sources_count": counts, "sources_public": sources,
            "prompt_trace": {"messages": prompt_messages(result.get("messages", getattr(error, "messages", None))),
                "context_messages": prompt_messages(result.get("context_messages", getattr(error, "context_messages", None))),
                "draft_messages": prompt_messages(result.get("draft_messages", getattr(error, "draft_messages", None))),
                "review_messages": prompt_messages(result.get("review_messages", getattr(error, "review_messages", None))),
                "reply_to": reply_to, "retrieval_query": query if isinstance(query, str) else None,
                "active_npc": active_npc, "phase": (payload.get("dialogue_state") or {}).get("phase"),
                "history_roles": [row["role"] for row in history if isinstance(row, dict)
                    and row.get("role") in {"user", "assistant"}] if isinstance(history, list) else None,
                "model": backend.get("model"), "options": deepcopy(actual_options)},
            "versions": {key: versions[key] for key in ("output_code_sha256", "system_prompt_sha256", "output_version",
                                                       "opening_lines_sha256", "output_policy_sha256", "conversation_prompt_sha256")
                         if isinstance(versions.get(key), str)},
            "output": {"raw": result.get("raw_text", getattr(error, "raw_response", None)),
                "draft": result.get("draft_text", getattr(error, "draft_response", None)),
                "shown": result.get("text") if error is None or blocks is not None else None,
                "blocks": deepcopy(blocks if blocks is not None else result.get("blocks", []))
                          if error is None or blocks is not None else [],
                "guard": guard, "response_origin": result.get("response_origin"),
                "model_generated": result.get("model_generated"),
                "protected_fact_validation": deepcopy(result.get("protected_fact_validation")),
                "protected_fact_fallback": bool((result.get("response_guard") or {}).get("protected_fact_fallback")),
                "meaning_review": deepcopy(result.get("meaning_review", getattr(error, "meaning_review", None))),
                "error": {"code": type(error).__name__, "message": str(error),
                          "validation": deepcopy(getattr(error, "guard_report", None)),
                          "attempts": deepcopy(getattr(error, "validation_attempts", None))} if error is not None else None},
            "engine": {"event_id": event.get("event_id"),
                "executed_action_ids": deepcopy(event.get("executed_action_ids", [])),
                "outcome": deepcopy(event.get("outcome")),
                "delta": public_delta or None, "state_after": public_state,
                "rolls": [{key: deepcopy(row["data"][key]) for key in
                    ("actor", "char", "side", "roll", "rolls", "mod", "total", "dc", "ac", "success", "hit", "crit", "critical", "mode",
                     "ability", "skill", "tool", "developer_override", "developer_forced_outcome", "natural_success")
                    if key in row["data"]} for row in event.get("public_event_records", [])
                    if row.get("kind") == "check" and isinstance(row.get("data"), dict)]}})
        try:
            enrich_turn(self, self.turn_records[-1], payload, route, event, result)
        except Exception as diagnostic_error:
            self.debug["진단 확장 오류"] = repr(diagnostic_error)
            self.turn_records[-1]["diagnostics_error"] = {
                "type": type(diagnostic_error).__name__, "message": str(diagnostic_error)}
        self._capture_developer_checkpoint(f"{next_id} · " + str(message)[:65])

    def close(self):
        self.cancel_recommendations()
        if self.api and self.memory_session:
            self.api["close_memory_session"](self.memory_session)

    def cancel_recommendations(self):
        """새 입력·이동 뒤에는 이전 턴의 추천을 생성하거나 적용하지 않습니다."""
        self._recommendation_cancel.set()
        self._pending_recommendation = None
        self._active_recommendation_job_id = None
        self._recommendation_epoch += 1

    def take_recommendation_job(self):
        """본문을 표시한 뒤 UI가 실행할 선택적 추천 작업을 한 번만 가져갑니다.

        호출과 결과 반영은 세션 잠금 안에서, generate_recommendations는 잠금
        밖에서 실행합니다. 작업은 생성에 필요한 사본만 가지며 게임을 바꾸지 않습니다.
        """
        job, self._pending_recommendation = self._pending_recommendation, None
        return job if job is not None and not job["cancel_event"].is_set() else None

    def generate_recommendations(self, job):
        """저장된 본문에 붙일 추천을 생성하며 세션 상태에는 쓰지 않습니다."""
        cancelled = job["cancel_event"]
        if cancelled.is_set():
            return {"called": False, "reason": "cancelled", "wall_seconds": 0.0}
        started = time.perf_counter()
        result = {"called": True, "reason": "generated", "seconds": 0.0}
        current_stage("recommendations", detail="다음 선택지 생성", npc_name=job.get("speaker"))
        try:
            value = self.api["generate_followup_question"](
                job["payload"], job["reply"], history=job["history"], cancel_event=cancelled)
            if not isinstance(value, dict):
                raise ValueError("추천 생성 결과 형식이 올바르지 않습니다.")
            result.update(value)
        except Exception as error:
            if cancelled.is_set() or isinstance(error, self.api.get("OutputStreamCancelled", ())):
                result.update(reason="cancelled")
            else:
                result.update(reason="error", error=repr(error))
        result["wall_seconds"] = time.perf_counter() - started
        if cancelled.is_set():
            result["reason"] = "cancelled"
        current_stage("recommendations", detail="다음 선택지 생성 종료", status=result["reason"],
                      elapsed_seconds=result["wall_seconds"], error=result.get("error"))
        return result

    def apply_recommendations(self, job, result):
        """같은 턴·인물일 때만 늦게 도착한 추천을 화면과 저장 이력에 반영합니다."""
        # 부적합한 이전 작업은 화면뿐 아니라 새 게임의 진단 기록도 바꾸지 않습니다.
        if (job.get("applied") or not job.get("job_id")
                or job.get("job_id") != self._active_recommendation_job_id
                or job.get("game_id") != self._game_id or job.get("history_epoch") != self._history_epoch
                or job["cancel_event"].is_set() or job["epoch"] != self._recommendation_epoch
                or job["revision"] != self.revision or job["speaker"] != self.npc
                or job["room"] != self.engine.s.room):
            return False
        record = next((row for row in reversed(self.turn_records)
                       if row["turn_id"] == job.get("diagnostic_turn_id")), None)
        if record is not None:
            for source, target in (("seconds", "followup_seconds"), ("wall_seconds", "followup_wall_seconds")):
                value = result.get(source)
                if type(value) in (int, float) and math.isfinite(value):
                    record["timing"][target] = value
            record["recommendations"] = {key: deepcopy(result[key]) for key in
                ("called", "reason", "suggestions", "recommendation_options", "text", "input_tokens", "output_tokens", "error")
                if key in result}
        job["applied"] = True
        self._active_recommendation_job_id = None
        rows, seen = [], set()
        values = result.get("recommendation_options")
        if not isinstance(values, list):
            values = result.get("suggestions")
        if not isinstance(values, list):
            values = [result.get("text", "")]
        offered = {row.get("id") for row in (job.get("payload") or {}).get("available_actions", [])
                   if isinstance(row, dict) and isinstance(row.get("id"), str)}
        available = {choice.id: choice for choice in self.choices()}
        if result.get("reason") not in {"error", "cancelled"}:
            for value in values:
                text = value.get("text", "") if isinstance(value, dict) else value
                if not isinstance(text, str) or not 1 <= len(text.strip()) <= 90:
                    continue
                text = text.strip()
                key = re.sub(r"[\W_]+", "", text).casefold()
                if not key or key in seen or self._asked_recently(text, job["player_message"]):
                    continue
                option = {"label": text, "text": text, "source": "model"}
                if isinstance(value, dict):
                    option["kind"] = value.get("kind", "dialogue")
                    action_id = value.get("action_id")
                    if action_id:
                        # 모델이 본 선택지와 지금 가능한 엔진 행동이 모두 일치해야 실행합니다.
                        if not isinstance(action_id, str) or action_id not in offered or action_id not in available:
                            continue
                        # 실제 실행과 다른 모델 문구를 버튼에 표시하지 않습니다.
                        option.update(action_id=action_id, model_text=text,
                                      label=available[action_id].label, text=available[action_id].label)
                        key = action_id
                        if key in seen:
                            continue
                rows.append(option)
                seen.add(key)
                if len(rows) >= job["count"]:
                    break
            if not rows:
                result = {**result, "reason": "invalid_or_repeated_question"}
        self.refresh_suggestions(rows, player_message=job["player_message"])
        history = self.histories.get(job["speaker"], [])
        for record in reversed(history):
            if record.get("role") == "assistant" and record.get("memory_turn") == job["memory_turn"]:
                record["suggestions"] = [row["text"] for row in rows]
                break
        try:
            self.api["save_dialogue_history"](self.memory_session, job["speaker"], history)
        except Exception as error:
            result = {**result, "history_save_error": repr(error)}
        self.debug["후속 질문"] = deepcopy(result)
        self.debug["추천"] = deepcopy(rows)
        self.debug.setdefault("호출 수", {})["generate_followup_question"] = int(bool(result.get("called")))
        timings = self.debug.setdefault("처리 시간", {})
        timings["followup_seconds"] = float(result.get("seconds", 0))
        timings["followup_wall_seconds"] = round(float(result.get("wall_seconds", 0)), 3)
        timings["recommendation_finished_after_body_seconds"] = round(time.perf_counter() - job["queued_at"], 3)
        return True

    def npc_cards(self):
        """원본 카드의 표시 이름으로 NPC 카드를 찾습니다. 카드 내용은 바꾸지 않습니다."""
        return {npc_name(card): card for card in self.content.cards.values() if npc_name(card)}

    def current_place(self):
        """엔진 지역 ID는 유지하고 현재 들어가 있는 대장간·여관만 구분합니다."""
        native = self.engine.s.room
        place = self.engine.s.vars.get("presentation_place", "village_market:forge") if native == "village_market" else native
        if place not in MARKET_SPACES and native == "village_market":
            place = "village_market:forge"
        return {"id": place, "native_id": native,
                "name": MARKET_SPACES[place]["name"] if place in MARKET_SPACES else self.content.room_name(native)}

    def _person_place(self, card):
        return next((key for key, value in MARKET_SPACES.items() if value["npc_id"] == card.get("id")), card.get("room"))

    def _place_aliases(self, identifier):
        """지도 이름만 정규화합니다. 원본 장소·경로·실행 조건은 바꾸지 않습니다."""
        declared = self.content.rooms.get(identifier, {}).get("navigation_aliases", [])
        declared = declared if isinstance(declared, (list, tuple)) else []
        return list(dict.fromkeys(value.strip() for value in
            [*PLACE_NAME_ALIASES.get(identifier, ()), *declared] if isinstance(value, str) and value.strip()))

    def _person_present(self, card):
        return card.get("room") == self.engine.s.room and self._person_place(card) == self.current_place()["id"]

    def _place_allowed(self, place):
        if place not in MARKET_SPACES:
            return self._story_room_allowed(place)
        if not self._story_room_allowed("village_market"):
            return False
        card = self.content.cards[MARKET_SPACES[place]["npc_id"]]
        return self._story_person_allowed(card)

    def _request_candidates(self, speaker=None):
        """현재 실제로 마주한 NPC의 원본 수락 선언만 찾습니다."""
        speaker = self.npc if speaker is None else speaker
        card = self.npc_cards().get(speaker, {})
        if not card or not self._person_present(card) or card["id"] not in self.engine.s.shown:
            return []
        legal = {row.id for row in self.engine.available_choices()}
        return [row for row in self.content.choices.values() if row.get("interaction") == "accept"
                and row.get("target_npc") == speaker and row.get("room") == self.engine.s.room
                and (row["id"] in legal or row["id"] in self.engine.s.done)]

    def _request_quest(self, definition):
        changed = {effect["var"] for effect in definition.get("effects", []) if "var" in effect}
        def referenced(value):
            if isinstance(value, dict):
                return ({value["var"]} if "var" in value else set()) | set().union(*(referenced(x) for x in value.values()))
            if isinstance(value, list):
                return set().union(*(referenced(x) for x in value))
            return set()
        return next((quest for scene in self.content.scenes for quest in scene.get("quest_log", {}).values()
                     if changed & referenced(quest.get("accepted_when"))), {})

    def request_view(self):
        """화면에 실제로 표시한 부탁만 제안·진행·완료 상태로 반환합니다."""
        records = self.engine.s.vars.get("request_disclosures", {})
        result = []
        for identifier, record in records.items():
            definition = self.content.choices.get(identifier, {})
            if definition.get("interaction") != "accept" or not isinstance(record, dict):
                continue
            row = deepcopy(record)
            quest = self._request_quest(definition)
            accepted = identifier in self.engine.s.done
            row["status"] = ("completed" if accepted and quest.get("completed_when")
                             and self.engine.cond(quest["completed_when"]) else "accepted" if accepted else "offered")
            result.append(row)
        return result

    def _confirmed_offer(self, speaker=None):
        name = self.npc if speaker is None else speaker
        return next((row for row in self.request_view() if row["issuer"]["name"] == name), None)

    def _request_record(self, definition):
        speaker = definition["target_npc"]
        card = self.npc_cards()[speaker]
        quest = self._request_quest(definition)
        effects = definition.get("effects", [])
        grants = [{"kind": "money", "amount_cp": row["gold_cp"]} for row in effects
                  if type(row.get("gold_cp")) is int and row["gold_cp"] > 0]
        return {"event_id": "offer:" + token_urlsafe(8), "request_id": definition["id"],
                "source_choice_id": definition["id"], "issuer": {"name": speaker, "speaker_id": card["id"]},
                "status": "offered", "title": quest.get("title") or speaker + "의 부탁",
                "purpose": quest.get("summary") or definition.get("purpose") or definition["label"],
                "acceptance_label": definition["label"], "on_acceptance": grants}

    def present_request(self, identifier):
        """제안 내용을 실제로 표시한 뒤에만 수락을 엽니다. 원본 효과는 실행하지 않습니다."""
        definition = next((row for row in self._request_candidates() if row["id"] == identifier), None)
        if not definition or identifier in self.engine.s.done or self.pending or self.engine.s.pending or self.engine.s.combat:
            raise ValueError("지금 들을 수 있는 부탁이 아닙니다.")
        existing = self.engine.s.vars.setdefault("request_disclosures", {})
        if identifier in existing:
            return
        record = self._request_record(definition)
        # 제안과 수락은 별도 사건입니다. 여기서는 돈·물품 효과를 실행하지 않습니다.
        text = "**의뢰 제안 · " + record["title"] + "**\n\n" + record["purpose"]
        if record["on_acceptance"]:
            text += "\n\n수락 시 준비금: " + " · ".join(fmt_money(row["amount_cp"]) for row in record["on_acceptance"])
        self.messages.append({"role": "assistant", "speaker": "", "kind": "narration", "content": text,
                              "offer_event_id": record["event_id"]})
        existing[identifier] = record
        self.audit.append({"kind": "offer", "text": text, "data": deepcopy(record)})
        self.revision += 1
        # 부탁을 듣는 자리에서는 대장간·여관 같은 준비 장소를 지도에만 조용히 엽니다.
        # 할빅의 안내 대사는 의뢰를 수락한 뒤 확정 결과와 함께 붙습니다.
        self._publish_next_introduction(self.npc, silent=True)
        display_event = {"event_id": record["event_id"], "executed_action_ids": [],
                         "outcome": {"status": "offered", "action_id": definition["id"]}}
        self._record_turn_diagnostics("action", "부탁의 내용을 듣는다",
            {"confirmed_offer": record, "controller_event": display_event, "npc_name": self.npc},
            {"text": text, "model_generated": False, "response_origin": "controller_offer_display"}, time.perf_counter())
        if self.api and callable(self.api.get("generate_from_handoff")):
            # 의뢰 카드는 생성 실패에도 남습니다. 자세한 부탁은 현재 NPC가 설명합니다.
            self.turn_intent, self.turn_needs_information = "listen", True
            self._generate_dialogue("부탁하시는 일과 그 이유, 준비 조건을 말씀해 주세요.", "TALK",
                {"kind": "offer", "intent": "listen", "needs_information": True, "needs_state": False,
                 "_turn_started": time.perf_counter()})
        self.refresh_suggestions()
        self.last_status = "부탁의 내용을 확인했습니다. 수락 여부를 선택할 수 있습니다."

    def dialogue_affordances(self):
        """대사와 화면이 같은 현재 서비스·공개 장비 조건을 참고합니다."""
        services = []
        # 상인이 재고를 추측하지 않도록 실제 남은 수량을 함께 넘깁니다.
        stock = {row["item_id"]: row["stock"] for row in self.catalogue_rows()}
        for choice in self.choices():
            definition = self.content.choices.get(choice.id, {})
            if choice.id.startswith("buy:") or any("long_rest" in effect for effect in definition.get("effects", [])):
                row = {"id": choice.id, "label": choice.label,
                       "kind": "purchase" if choice.id.startswith("buy:") else "rest"}
                left = stock.get(choice.id[4:]) if choice.id.startswith("buy:") else None
                if left is not None:
                    row["stock"] = left
                    row["label"] += f" · 남은 재고 {left}개"
                services.append(row)
        place = MARKET_SPACES.get(self.current_place().get("id"), {})
        if place.get("service") == "shop":
            services.insert(0, {"id": "shop:catalogue", "label": "판매 목록과 현재 재고 확인", "kind": "catalogue"})
        # 미발견 장소의 하강 조건을 미리 읽어 오지 않습니다. 화면과 같은 공개 범위입니다.
        checks = [{"label": row["label"], "requirements": row["requirement"],
                   "available": row["satisfied"], "missing": [] if row["satisfied"] else [row["requirement"]]}
                  for row in equipment_rows(self)]
        return {"services": services, "services_complete": True, "equipment_checks": checks}

    def confirmed_information(self, scope):
        """게임이 답을 가진 조회는 생성 문장으로 다시 추측하지 않고 표시합니다.

        NPC의 성격·사건 대화는 이 경로에 들어오지 않습니다. 조회만 하므로 구매,
        장비 사용·회복·의뢰 수락 효과를 실행하지 않으며, 미공개 조건도 읽지 않습니다.
        """
        conditions = self.dialogue_affordances()
        if scope == "services":
            rows = ["**현재 이용할 수 있는 도움 · " + self.current_place()["name"] + "**"]
            rows += ["- " + row["label"] for row in conditions["services"]]
            rows.append("목록에 없는 서비스는 현재 이용할 수 없습니다." if conditions["services"] else
                        "이곳에서 지금 이용할 수 있는 판매·휴식 항목은 없습니다.")
            return "\n\n".join(rows)
        owned = " · ".join(self.content.items[key]["name"] + " " + str(count) + "개"
                            for key, count in self.engine.s.inventory.items() if count > 0)
        if scope == "requirements":
            rows = ["**현재 확인한 장비 조건**", "현재 가방: " + (owned or "없음")]
            rows += [row["label"] + "\n" + row["requirements"] for row in conditions["equipment_checks"]]
            if not conditions["equipment_checks"]:
                rows.append("아직 이 장소에서 확인한 장비 조건이 없습니다. 필요한 물건이 없다는 뜻은 아닙니다. "
                            "이동할 곳을 살펴본 뒤 그 행동의 장비 조건을 확인하세요.")
            return "\n\n".join(rows)
        return ("**현재 상태**\n\n현재 장소: " + self.current_place()["name"]
                + f"\n\nHP {self.engine.hero.hp}/{self.engine.hero.max_hp} · 소지금 " + fmt_money(self.engine.s.gold_cp)
                + "\n\n현재 가방: " + (owned or "없음"))

    def _controller_message(self, text, *, origin, payload=None, event=None):
        """조회/계획도 진단에 남기되 직전 실행 결과를 이번 실행처럼 재사용하지 않습니다."""
        self.messages.append({"role": "assistant", "speaker": "", "kind": "narration", "content": text,
                              "response_origin": origin})
        controller_event = event or {"confirmed": False, "event_id": None, "executed_action_ids": [],
            "state_before": deepcopy(self._current_input_before), "engine_delta": {
                "room_before": self.engine.s.room, "room_after": self.engine.s.room, "executed_action_ids": []}}
        data = {**(payload or {}), "controller_event": controller_event, "npc_name": ""}
        self._record_turn_diagnostics("action", self.messages[-2].get("content", "조회") if len(self.messages) > 1 else "조회",
            data, {"text": text, "response_origin": origin, "model_generated": False, "stage_metrics": []}, time.perf_counter())
        self.last_generation_seconds = 0.0

    def catalogue_rows(self):
        """현재 판매자·현재 상점의 실제 상품/가격/재고만 읽습니다."""
        binding = next((row for row in TRANSACTION_BINDINGS.get("shops", [])
            if row.get("room_id") == self.engine.s.room
            and self._person_present(self.content.cards.get(row.get("seller_card_id"), {}))), None)
        if not binding:
            return []
        return [{"item_id": key, "name": self.content.items[key]["name"],
                 "price_cp": self.content.items[key].get("price_cp"),
                 "stock": self.engine.s.stock.get(key, self.content.items[key].get("stock")),
                 "owned_quantity": self.engine.s.inventory.get(key, 0), "seller_id": binding["seller_card_id"]}
                for key in self.content.shop_order]

    def open_catalogue(self, item_ids=None):
        """필요하다는 말은 구매가 아니라 실제 상품 목록을 여는 요청입니다."""
        rows = self.catalogue_rows()
        if not rows:
            text = "현재 장소에는 이용할 수 있는 판매 목록이 없습니다. 알아낸 지도에서 대장간으로 이동해 확인하세요."
            self._controller_message(text, origin="catalogue_unavailable")
            return []
        binding = next(row for row in TRANSACTION_BINDINGS["shops"] if row["seller_card_id"] == rows[0]["seller_id"])
        action = binding["menu_action_id"]
        if action in {row.id for row in self.choices()}:
            # 목록을 여는 엔진 행동의 결과 화면에 요청한 상품을 함께 전달합니다.
            # 전체 목록을 먼저 쓰고 필터한 목록을 다시 덧붙이지 않습니다.
            previous_filter = getattr(self, "_catalogue_requested_items", None)
            self._catalogue_requested_items = tuple(item_ids or ())
            try:
                self.propose(action, direct=True)
            finally:
                self._catalogue_requested_items = previous_filter
            if binding["menu_card_id"] in self.engine.s.shown:
                return [row for row in rows if not item_ids or row["item_id"] in item_ids]
        if binding["menu_card_id"] not in self.engine.s.shown:
            self._controller_message("판매자에게 먼저 말을 걸어 현재 판매 목록을 확인하세요.", origin="catalogue_unavailable")
            return []
        selected = [row for row in rows if not item_ids or row["item_id"] in item_ids]
        lines = ["**판매 목록 · " + self.current_place()["name"] + "**"]
        for row in selected:
            stock = "제한 없음" if row["stock"] is None else str(row["stock"]) + "개"
            price = fmt_money(row["price_cp"]) if type(row["price_cp"]) is int else "확인되지 않음"
            lines.append(row["name"] + " · " + price + " · 재고 " + stock)
        lines.append("원하는 상품과 수량을 말하거나 구매 행동을 선택하세요. 목록 확인만으로 결제하지 않습니다.")
        self._controller_message("\n\n".join(lines), origin="controller_catalogue", payload={"catalogue": selected})
        return selected

    def purchase_quantity(self, item_id, quantity=1):
        """총금액·재고를 먼저 확인한 뒤 원본 1개 거래를 수량만큼 정확히 실행합니다."""
        if type(quantity) is not int or not 1 <= quantity <= 20:
            raise ValueError("한 번에 구매할 수량은 1~20개로 골라 주세요.")
        rows = self.catalogue_rows()
        binding = next((entry for entry in TRANSACTION_BINDINGS["shops"]
                        if rows and entry["seller_card_id"] == rows[0]["seller_id"]), None)
        if binding and binding["menu_card_id"] not in self.engine.s.shown:
            rows = self.open_catalogue([item_id])
        row = next((row for row in rows if row["item_id"] == item_id), None)
        action_id = "buy:" + item_id
        if not row or type(row["price_cp"]) is not int or action_id not in {choice.id for choice in self.choices()}:
            raise ValueError("현재 이 상품을 구매할 수 없습니다. 판매 목록과 재고를 확인하세요.")
        total = row["price_cp"] * quantity
        if self.engine.s.gold_cp < total:
            raise ValueError("소지금이 부족합니다. 필요한 금액은 " + fmt_money(total) + "입니다.")
        if row["stock"] is not None and row["stock"] < quantity:
            raise ValueError("현재 재고보다 많은 수량입니다.")
        self.cancel_action_plan()
        before_money, before_quantity = self.engine.s.gold_cp, self.engine.s.inventory.get(item_id, 0)
        receipts = []
        self._collecting_purchase_receipts = True
        try:
            for _ in range(quantity):
                self.propose(action_id, direct=True)
                receipts.append(deepcopy(self.last_result))
        finally:
            self._collecting_purchase_receipts = False
        if (self.engine.s.inventory.get(item_id, 0) - before_quantity != quantity
                or before_money - self.engine.s.gold_cp != total):
            raise RuntimeError("실제 거래 결과가 요청한 수량과 다릅니다. 거래 진단을 확인하세요.")
        aggregate = deepcopy(receipts[-1])
        aggregate["event_id"] = "purchase-batch:" + str(receipts[0].get("event_id")) + ":" + str(quantity)
        for key in ("executed_action_ids", "transaction_records", "public_event_records"):
            aggregate[key] = [deepcopy(value) for receipt in receipts for value in receipt.get(key, [])]
        aggregate["state_before"] = deepcopy(receipts[0].get("state_before"))
        aggregate["engine_delta"] = {**aggregate.get("engine_delta", {}),
            "state_before": deepcopy((receipts[0].get("engine_delta") or {}).get("state_before")),
            "executed_action_ids": aggregate["executed_action_ids"],
            "gold_cp_change": -total,
            "inventory_changes": [{"item_id": item_id, "item_name": row["name"], "quantity_change": quantity}]}
        self._controller_message("구매 완료: " + row["name"] + " " + str(quantity) + "개 · 총 " + fmt_money(total),
            origin="controller_quantity_purchase", payload={"purchase": {"item_id": item_id, "quantity": quantity, "total_cp": total}},
            event=aggregate)
        return {"item_id": item_id, "quantity": quantity, "total_cp": total}

    def action_plan_view(self):
        plan = deepcopy(self.action_plan)
        if plan and plan.get("revision") != self.revision and plan.get("status") != "committed":
            plan["status"] = "stale"
        return plan

    def plan_action(self, message, *, preview=False):
        """준비 질문은 조회로 답하고, 실행할 방법이 있을 때만 계획을 보관합니다."""
        plan = build_descent_plan(self, message)
        methods = plan.get("methods", [])
        if methods and not preview:
            plan.update(id="plan:" + token_urlsafe(8), revision=self.revision, status="planning",
                        selected_method_id=None, commit_required=True, changes_state=False)
            self.action_plan = plan
        elif not preview:
            self.action_plan = None
        lines = ["**" + ("하강 방법·준비물" if preview else "행동 준비 · " + plan["goal"]) + "**"]
        if plan.get("blocked_reason"):
            lines.append(plan["blocked_reason"])
        for method in methods:
            requirements = " 또는 ".join(method["requirements"]) or "별도 준비물 조건 없음"
            check = method.get("check") or {}
            risk = " · 판정 DC " + str(check["dc"]) + ", 실패 시 추락 위험" if check.get("dc") else " · 판정 없음"
            lines.append(method["label"] + "\n" + requirements + risk + (" · 준비됨" if method["satisfied"] else " · 조건 미충족"))
        if methods and not preview:
            lines.append("방법을 고른 뒤 실행을 확정하세요.")
        self._controller_message("\n\n".join(lines),
            origin="controller_preparation_info" if preview or not methods else "controller_action_plan",
            payload={"preparation_info": plan} if preview or not methods else {"action_plan": plan})
        return deepcopy(plan) if preview or not methods else self.action_plan_view()

    def select_action_method(self, method_id, revision=None):
        plan = self.action_plan
        if not plan or plan.get("revision") != self.revision or revision is not None and revision != self.revision:
            raise ValueError("이전 상태의 계획입니다. 현재 조건으로 다시 확인하세요.")
        method = next((row for row in plan["methods"] if row["id"] == method_id), None)
        if not method:
            raise ValueError("현재 계획에 없는 방법입니다.")
        plan["selected_method_id"] = method_id
        plan["status"] = "ready" if method["satisfied"] else "planning"
        return self.action_plan_view()

    def cancel_action_plan(self, plan_id=None, revision=None):
        if plan_id is not None and (not self.action_plan or self.action_plan["id"] != plan_id):
            raise ValueError("현재 계획이 아닙니다.")
        if revision is not None and (not self.action_plan or self.action_plan["revision"] != revision):
            raise ValueError("이전 상태의 계획입니다.")
        self.action_plan = None

    def commit_action_plan(self, plan_id, method_id=None, revision=None):
        plan = self.action_plan
        if not plan or plan["id"] != plan_id or plan.get("status") == "committed":
            raise ValueError("현재 실행할 수 있는 계획이 아닙니다.")
        self.select_action_method(method_id or plan.get("selected_method_id"), revision=revision)
        fresh = build_descent_plan(self)
        method = next((row for row in fresh["methods"] if row["id"] == plan["selected_method_id"]), None)
        if not method or not method["satisfied"]:
            raise ValueError("선택한 방법의 현재 조건을 충족하지 않습니다. 준비물과 방법을 다시 확인하세요.")
        plan["status"] = "committed"
        self._committing_action_plan = True
        try:
            for action in method["action_ids"]:
                if action not in {row.id for row in self.choices()} or self.engine.s.pending or self.engine.s.combat:
                    raise ValueError("상황이 바뀌어 실행을 멈췄습니다. 현재 장소와 조건을 확인하세요.")
                self.propose(action, direct=not self._needs_roll(action))
                if self.pending or self.engine.s.pending:
                    break
        finally:
            self._committing_action_plan = False
        return self.action_plan_view()

    def execute_named_plan(self, message, style, method=None):
        plan = self.action_plan_view()
        if not plan or plan.get("status") in {"stale", "committed"}:
            plan = self.plan_action(message)
        if method:
            method_id = method
        elif style == "selected":
            method_id = plan.get("selected_method_id")
        else:
            candidates = [row for row in plan.get("methods", []) if row["satisfied"]
                          and (row["risk"] == "none" if style == "safe" else row["risk"] != "none")]
            method_id = candidates[0]["id"] if len(candidates) == 1 else None
        if not method_id:
            raise ValueError("실행할 방법을 하나로 정하지 못했습니다. 준비 조건과 방법을 확인하고 선택해 주세요.")
        return self.commit_action_plan(plan["id"], method_id, revision=plan["revision"])

    def _capture_developer_checkpoint(self, label, manual=False):
        """상태는 복사하고 누적 기록은 끝 위치를 공유해 최근 20개 되돌리기를 보관합니다.

        누적 기록은 새 항목을 덧붙이며, 현재 끝 항목은 추천/진단 갱신이 있을 수
        있어 따로 봉인합니다. 복원할 때에만 선택한 구간을 복사합니다.
        """
        if self._restoring_developer_snapshot:
            return
        names = ("revision", "diagnostics_meta",
                 "transaction_ledger", "npc", "pending", "last_result", "debug", "last_status", "suggestions",
                 "scene_focus_explicit", "last_generation_seconds", "action_generation_calls", "_failed_dialogue",
                  "turn_intent", "turn_needs_information", "turn_needs_state", "last_input_kind",
                  "action_plan", "disclosure_obligations", "disclosure_state")
        self._developer_snapshot_serial += 1
        def window(rows):
            return {"rows": rows, "length": len(rows), "tail": deepcopy(rows[-1]) if rows else None}
        self._developer_snapshots.append({
            "id": f"{self._game_id}:{self._history_epoch}:{self._developer_snapshot_serial}",
            "game_id": self._game_id, "history_epoch": self._history_epoch,
            "character_id": self.engine.hero.id, "serial": self._developer_snapshot_serial,
            "label": str(label)[:100], "manual": bool(manual),
            "state": deepcopy(self.engine.s), "rng": self.engine.dice.rng.getstate(),
            "engine_checkpoint": deepcopy(self.engine.checkpoint), "engine_checkpoint_label": self.engine.checkpoint_label,
            "log_windows": {key: window(getattr(self, key)) for key in ("messages", "audit", "turn_records")},
            "history_windows": {key: window(rows) for key, rows in self.histories.items()},
            "session": {key: deepcopy(getattr(self, key)) for key in names}})
        # 자동 저장은 최근 20개, 직접 저장은 따로 최근 10개 (자동 저장에 밀려 사라지지 않게)
        autos = [row for row in self._developer_snapshots if not row.get("manual")][-20:]
        manuals = [row for row in self._developer_snapshots if row.get("manual")][-10:]
        keep = {id(row) for row in autos + manuals}
        self._developer_snapshots = [row for row in self._developer_snapshots if id(row) in keep]

    def developer_save_checkpoint(self, label=""):
        """개발자 패널 '지금 저장': 이름을 붙여 지금 상태를 직접 저장합니다 (자동 저장과 따로 보관)."""
        self.engine.require_developer()
        name = str(label or "").strip() or self.content.room_name(self.engine.s.room)
        self._capture_developer_checkpoint("직접 저장 · " + name, manual=True)
        self.last_status = "지금 상태를 저장했습니다: " + name

    def developer_checkpoints(self):
        self.engine.require_developer()
        return [{"id": row["id"], "label": row["label"], "manual": bool(row.get("manual"))}
                for row in self._developer_snapshots if self._checkpoint_in_current_history(row)]

    def _checkpoint_in_current_history(self, row):
        return (row.get("game_id") == self._game_id
                and row.get("history_epoch") == self._history_epoch
                and row.get("character_id") == self.engine.hero.id)

    def developer_restore_checkpoint(self, identifier):
        self.engine.require_developer()
        row = next((item for item in self._developer_snapshots
                    if item["id"] == str(identifier) and self._checkpoint_in_current_history(item)), None)
        if row is None:
            raise ValueError("되돌릴 기록을 다시 선택하세요.")
        self.cancel_recommendations()
        dev_audit = [deepcopy(item) for item in self.audit if item.get("kind") == "developer"]
        self._restoring_developer_snapshot = True
        try:
            self.engine.s = deepcopy(row["state"])
            self.engine._campaign_sync_people()
            self.engine.dice.rng.setstate(row["rng"])
            self.engine.checkpoint = deepcopy(row["engine_checkpoint"])
            self.engine.checkpoint_label = row["engine_checkpoint_label"]
            for key, value in row["session"].items():
                setattr(self, key, deepcopy(value))
            def restore_window(saved):
                count = saved["length"]
                return deepcopy(saved["rows"][:count - 1]) + [deepcopy(saved["tail"])] if count else []
            for key, value in row.get("log_windows", {}).items():
                setattr(self, key, restore_window(value))
            self.engine._public_observation_messages = self.messages
            if "history_windows" in row:
                self.histories = {key: restore_window(value) for key, value in row["history_windows"].items()}
            self.engine.developer, self.engine.next_success = True, False
            self.engine.pending_roll_override = None
            self.engine.s.vars["developer_used"] = True
            self.revision += 1
            if self.pending:
                self.pending["revision"] = self.revision
            if self._failed_dialogue:
                self._failed_dialogue["revision"] = self.revision
            self.audit.extend(item for item in dev_audit if item not in self.audit)
            self.audit.append({"kind": "developer", "text": "개발자 조작으로 선택한 기록을 복구했습니다.",
                               "data": {"checkpoint_id": row["id"], "label": row["label"]}})
            # 되돌린 시점 뒤의 자동 저장은 지우고, 직접 저장은 남긴다 (예: '보스 직전'으로 다시 갈 수 있게)
            self._developer_snapshots = [item for item in self._developer_snapshots
                if self._checkpoint_in_current_history(item) and (item["serial"] <= row["serial"] or item.get("manual"))]
            if self.api and callable(self.api.get("create_memory_session")):
                if callable(self.api.get("close_memory_session")):
                    self.api["close_memory_session"](self.memory_session)
                self.memory_session = self.api["create_memory_session"]()
            if self.api and callable(self.api.get("save_dialogue_history")):
                for speaker, history in self.histories.items():
                    self.api["save_dialogue_history"](self.memory_session, speaker, history)
            self._active_route_diagnostics = None
            self.last_status = "선택한 기록으로 되돌렸습니다. 개발자 사용 기록은 유지됩니다."
        finally:
            self._restoring_developer_snapshot = False
        self._capture_developer_checkpoint("복구 · " + row["label"])

    def _campaign_dialogues(self):
        """공개 카드와 실제 표시된 NPC 직접 발언을 구분합니다. 이전 저장본도 호환합니다."""
        completed = set(self.engine.s.vars.get("campaign_dialogues", [])) & CONVERSATION_MILESTONES
        for history in self.histories.values():
            spoken_before = set()
            for row in history:
                if (row.get("role") != "assistant" or row.get("knowledge_only") is True
                        or row.get("generation_status", "completed") != "completed"):
                    continue
                for block in row.get("blocks") or [row]:
                    if (isinstance(block, dict) and block.get("kind") == "speech"
                            and block.get("speaker_id") in CONVERSATION_MILESTONES
                            and str(block.get("text", block.get("content", ""))).strip()):
                        identifier = block["speaker_id"]
                        milestone = row.get("conversation_milestone")
                        if milestone is True or milestone is None and identifier in spoken_before:
                            completed.add(identifier)
                        spoken_before.add(identifier)
        return completed

    def progression_context(self):
        """현재 목적과 공개된 선택지를 안내합니다. 준비 시설의 방문 순서는 정하지 않습니다."""
        state, cards = self.engine.s, self.npc_cards()
        stage = pending_stage(state, self._campaign_dialogues())
        briefed = bool(state.vars.get("halvik_briefing_completed")
            or "hh_accept" in state.vars.get("request_disclosures", {})
            or "hh_accept" in state.done or state.vars.get("quest_accepted"))
        details = {
            "sera_request": ("세라의 가족 수색", "세라의 사정을 듣고 수색을 도울지 결정하세요.", "세라", "sq_accept_help"),
            "sera_doll": ("세라가 맡기는 인형", "수락한 수색을 위해 세라가 맡기는 인형과 용도를 확인하세요.", "세라", "sq_take_doll"),
            "halvik_visit": ("수색과 마을에 관한 이야기", "우물을 바로 살펴보거나, 마을의 사정을 더 알고 싶다면 촌장 할빅과 이야기할 수 있습니다.", "할빅", "meet:scn-s1-npc-halvik"),
            "halvik_request": ("마을의 사정과 탐사 부탁", "할빅에게 마을의 사정이나 부탁의 내용을 물어볼 수 있습니다. 의뢰 수락은 별개입니다.", "할빅", "offer:hh_accept"),
            "optional_preparation": ("조사와 탐사 준비", "대장간·여관·우물가 중 필요한 곳을 선택하세요. 구매와 숙박은 선택입니다.", "", ""),
            "well_exploration": ("우물 조사", "우물 입구를 살피고 필요한 준비를 확인하세요. 메라와의 대화는 선택입니다.", "", "ws_open_well"),
            "exploration": ("실종자와 물길 조사", "현재 장소에서 확인한 길과 단서를 따라 조사하세요.", "", ""),
        }
        title, summary, name, action = details[stage]
        if stage == "sera_request" and not any(row["request_id"] == "sq_accept_help" for row in self.request_view()):
            action = "offer:sq_accept_help"
        if stage in {"optional_preparation", "well_exploration"}:
            # 도착한 장소의 첫 만남은 유지하되, 그 인물과 대화해야만 다른 시설이
            # 열리는 구조는 사용하지 않습니다.
            current = cards.get(self.npc, {})
            local = next((card for card in cards.values() if self._person_present(card)
                          and self._story_person_allowed(card)), {})
            card = current if current and self._person_present(current) else local
            name = npc_name(card) if card else ""
            if stage == "optional_preparation" and card and card["id"] not in state.shown:
                action = self._approach(card) or ""
        next_card = cards.get(name, {})
        next_room = self._person_place(next_card) if next_card else state.room
        guidance = []
        for optional in ("그란", "오단", "메라"):
            card = cards.get(optional, {})
            if card and self._introduced(card["id"]):
                place = self._person_place(card)
                guidance.append({"room_id": place,
                    "room_name": MARKET_SPACES[place]["name"] if place in MARKET_SPACES else self.content.room_name(place),
                    "npc_name": optional, "purpose": "optional_preparation", "optional": True})
        if not guidance and next_card:
            guidance = [{"room_id": next_room, "room_name": self.content.room_name(next_card["room"]),
                         "npc_name": name, "purpose": "information" if name == "할빅" else "investigation",
                         "optional": name == "할빅"}]
        accepted = "sq_accept_help" in state.done or state.vars.get("sera_help_accepted")
        if accepted and not any(row["room_id"] == "well_side" for row in guidance):
            guidance.append({"room_id": "well_side", "room_name": self.content.room_name("well_side"),
                             "purpose": "investigation", "optional": True})
        if stage == "optional_preparation":
            places = list(dict.fromkeys(row["room_name"] for row in guidance))
            summary = "알아낸 장소 중 필요한 곳을 선택하세요: " + " · ".join(places) + ". 구매와 숙박은 선택입니다."
        goal = "현재 질문에 먼저 답하고, 공개된 조사와 준비 선택지 중 필요한 도움만 안내한다. 방문 순서나 구매·숙박을 강제하지 않는다."
        if stage == "sera_request":
            goal = "남편과 딸의 수색을 부탁하는 사정을 설명한다. 수락 전 인형이 전달됐다고 말하지 않는다."
        elif stage == "sera_doll":
            goal = "인형을 수색에 맡기는 용도와 조건을 설명한다. 실제 전달은 엔진 기록을 따른다."
        elif self.npc == "세라":
            goal = "가족 수색에 관한 질문에 답한다. 마을에 관해 더 알고 싶으면 소개된 촌장 할빅과 이야기할 수 있다고 선택 사항으로 안내한다."
        elif self.npc == "할빅" and chapter_arrived_npcs(self.engine).get("scn-s1-npc-halvik"):
            goal = ("뒤따라 내려온 할빅으로서 지금 장면의 일을 돕는다. 처음 의뢰·선금 이야기를 다시 꺼내지 않는다. "
                    "speaker_profile.limitations의 지금 장면 태도를 따르고, 털어놓은 기록이 없으면 추궁받기 전까지 숨긴 일을 먼저 말하지 않는다.")
        elif self.npc == "할빅":
            goal = "마을 사정과 부탁을 설명한다. 다른 주민·시설 안내는 엔진이 따로 표시하므로 대사에서 새로 꺼내지 않는다. 소개와 의뢰 수락·선금 지급을 구분한다."
        elif self.npc == "그란":
            goal = "현재 장비·재고·수리·가격에 관해 응대한다. 구매는 선택이며 다른 인물을 먼저 만나야 한다고 하지 않는다."
        elif self.npc == "오단":
            goal = "여관의 숙박·휴식과 들은 소문에 관해 응대한다. 숙박은 선택이며 다른 시설 방문 순서를 정하지 않는다."
        elif self.npc == "메라":
            goal = "우물지기로서 아는 범위에서 질문에 답한다. 입구 개방·하강 완료는 엔진 기록을 따르며 본인과의 대화를 필수 준비로 만들지 않는다."
        pending = bool(next_card and not self._introduced(next_card["id"]) and not self._person_present(next_card))
        if state.ended:
            title = "여정 종료" if str(state.ended).startswith("campaign_") else "모험 중단"
            summary = ("여정을 마쳤습니다. 기록을 확인하거나 새 여정을 시작하세요."
                       if str(state.ended).startswith("campaign_") else
                       "모험이 끝났습니다. 새 여정을 시작하거나 개발자 기록에서 이전 선택을 복구할 수 있습니다.")
            name, action, next_room, guidance, pending = "", "", state.room, [], False
            goal = "확정된 결말을 유지한다. 추가 조사나 새로운 의뢰를 안내하지 않는다."
        improvised = getattr(self, "_improvising", None)
        if improvised:
            goal = ("플레이어가 선택지에 없는 행동(improvised_action)을 시도했다. 그 시도와 결과를 GM 서술(narration) 블록으로 먼저 짧게 쓰고, 이어서 현재 NPC가 있으면 그 반응 대사를 쓴다. "
                    "소지품·돈·HP·위치·의뢰·판정 기록은 바뀌지 않으므로 획득·지급·부상·사망·이동이 일어났다고 말하지 않는다. "
                    "NPC는 죽거나 쓰러지지 않고 성격대로 반응한다(거절, 경계, 분노, 말리기 등). 보수·선금은 의뢰 기록에 있는 금액만 말한다. "
                    "GM 서술은 GM의 평서문(~한다)으로 쓰고, NPC의 말투나 대사를 서술 안에 옮겨 적지 않는다. 자료에 없는 무기·갑옷·장비를 지어내지 않는다. "
                    "NPC의 반응 대사는 마을 사정이나 부탁 설명으로 돌아가지 않고 이번 행동에 대한 반응만 말한다.")
            attacks = getattr(self, "_attacks", 0)
            if attacks == 1:
                goal += " 플레이어가 이 NPC를 처음 공격했다. NPC는 크게 경계하며 한 번 더 그러면 내쫓겠다고 경고한다."
            elif attacks >= 2:
                # 내쫓기는 엔진이 이번 응답 직후 실제로 이동시키므로 이동을 서술해도 됩니다.
                goal += (" 플레이어가 이 NPC를 거듭 공격했다. NPC는 대화를 끊고 플레이어를 이 장소에서 내쫓는다. "
                         "서술로 밀려나는 모습을, 대사로 당장 나가라는 말을 쓴다. 이 내쫓김은 엔진이 실제로 실행한다.")
        return {"stage": stage, "title": title, "summary": summary, "next_step": summary,
                "improvised_action": improvised or "",
                "player_story_actions": deepcopy(state.vars.get("story_actions", [])[-6:]),
                "next_npc": name, "next_action_id": action, "next_room_id": next_room,
                "response_goal": goal, "allowed_guidance": guidance, "reference_required": False,
                "introduction_pending": pending, "first_contact_guidance": False,
                "halvik_briefed": briefed, "optional_npcs": [row["npc_name"] for row in guidance if row.get("optional") and row.get("npc_name")],
                "optional_visits": bool(accepted)}

    def _story_room_allowed(self, room_id):
        if self.engine.s.scene != 1 or room_id == self.engine.s.room:
            return True
        # 데이터에서 '이름만으로 알 수 있는 이웃'으로 표시한 곳은 진행 조건 없이 공개합니다.
        if any(room_id in self.content.rooms[rid].get("open_exits", []) for rid in self.engine.s.visited):
            return True
        if room_id in {"well_side", "shaft_upper"}:
            # 마른 우물은 이미 눈앞에 있습니다. 수색 수락 뒤의 물리적 접근에
            # 촌장 방문·탐사 의뢰 수락·메라 대화 조건을 덧붙이지 않습니다.
            return ("sq_accept_help" in self.engine.s.done or self.engine.s.vars.get("sera_help_accepted"))
        owners = ROOM_INTRODUCTIONS.get(room_id, ())
        return not owners or any(self._introduced(identifier) for identifier in owners)

    def _story_person_allowed(self, card):
        if self.engine.s.scene != 1:
            return True
        # 명시적 개발자 이동을 한 현장은 조사할 수 있습니다. 모드를 켰다는
        # 이유만으로 다른 장소의 인물까지 일반 선택지에 노출하지는 않습니다.
        if self.engine.developer and self._person_present(card):
            return True
        if card.get("id") == "scn-s1-npc-mera" and self._person_present(card):
            return True  # 우물가에 실제 있는 인물은 그곳에서 직접 발견할 수 있습니다.
        return self._introduced(card["id"]) if card.get("id") in NPC_STAGE else True

    def _introduced(self, identifier):
        """원본 인물을 이미 만났거나, 현재 진행에서 실제로 소개를 들었는지 읽습니다."""
        record = self.engine.s.vars.get("campaign_introductions", {}).get(identifier, {})
        return (identifier not in INTRODUCTION_SOURCES or identifier in self.engine.s.shown
                or isinstance(record, dict) and record.get("origin") == "controller_disclosure"
                and (record.get("source_npc_id") == INTRODUCTION_SOURCES[identifier]
                     or identifier in OBSERVATION_INTRODUCTIONS.get(record.get("source_action_id"), ())
                     and record.get("source_kind") == "engine_observation"
                     and record.get("source_action_id") in self.engine.s.done
                     and record.get("source_room_id") == self.content.choices.get(record.get("source_action_id"), {}).get("room")
                     and record.get("source_room_id") in self.engine.s.visited
                     and record.get("performer_id") == self.engine.hero.id)
                and record.get("target_npc_id") == identifier)

    def _record_introductions(self, blocks):
        """호환용 진입점. 생성 대사의 이름만으로 경로를 해금하지 않습니다."""
        return None

    def _display_place_introductions(self, targets, source_name, provenance, silent=False):
        """소개를 화면에 먼저 표시한 뒤 같은 대상·출처를 공개 원장에 기록합니다.
        silent면 표시 없이 장소만 열고, 나중의 일반 소개 때 대사를 한 번 보여 줍니다."""
        records = self.engine.s.vars.get("campaign_introductions", {})
        targets = [target for target in targets if not self._introduced(target["id"])
                   or not silent and (records.get(target["id"]) or {}).get("silent")]
        if not targets:
            return ""
        if silent:
            for target in targets:
                records = self.engine.s.vars.setdefault("campaign_introductions", {})
                records[target["id"]] = {"origin": "controller_disclosure", **deepcopy(provenance), "silent": True,
                    "target_npc_id": target["id"], "room_id": self._person_place(target)}
            self._update_discovery()
            return ""
        lines = []
        for target in targets:
            place = self._person_place(target)
            place_name = MARKET_SPACES[place]["name"] if place in MARKET_SPACES else self.content.room_name(place)
            lines.append(npc_name(target) + " · " + place_name + "\n" + INTRODUCTION_CONTENT.get(target["id"], ""))
        text = "**" + source_name + "의 안내**\n\n" + "\n\n".join(lines)
        if len(targets) > 1:
            text += "\n\n방문 순서는 자유이며 장비 구매와 숙박은 선택입니다."
        index = len(self.messages)
        npc_source = provenance.get("source_kind") == "npc"
        if npc_source:
            # 확정 결과 영수증과 안내 대사를 시각적으로 구분합니다. 이 문장은
            # 원본 카드를 낭독한 것이 아니라 사용자가 지정한 소개 목적 데이터입니다.
            text = " ".join(INTRODUCTION_SPEECH.get(target["id"], INTRODUCTION_CONTENT.get(target["id"], "")) for target in targets)
            if len(targets) > 1:
                text += " 필요한 곳부터 둘러보시오."
        self.messages.append({"role": "assistant", "speaker": source_name if npc_source else "",
                              "speaker_id": provenance.get("source_npc_id") if npc_source else None,
                              "kind": "speech" if npc_source else "narration", "content": text,
                              "response_origin": "controller_disclosure"})
        for target in targets:
            record = {"origin": "controller_disclosure", **deepcopy(provenance),
                "target_npc_id": target["id"], "room_id": self._person_place(target), "message_index": index,
                "stage": pending_stage(self.engine.s, self._campaign_dialogues()),
                "event_id": (self.last_result or {}).get("event_id")}
            self.engine.s.vars.setdefault("campaign_introductions", {})[target["id"]] = record
            self.audit.append({"kind": "controller_disclosure", "text": text, "data": deepcopy(record)})
        self._update_discovery()
        return text

    def _publish_next_introduction(self, speaker, silent=False):
        """세라는 촌장을 권유하고, 촌장은 실제 사정 설명 뒤 선택 시설을 함께 소개합니다.
        silent면 대사 없이 장소만 지도에 엽니다."""
        source = self.npc_cards().get(speaker, {})
        state = self.engine.s
        if state.scene != 1 or not source or not self._can_address(source) or self._travel_blocked():
            return ""
        if getattr(self, "_improvising", None):
            # 즉흥 행동(때리기 등) 직후에는 안내를 붙이지 않고 다음 평범한 대화로 미룹니다.
            return ""
        if source["id"] == "scn-q1-npc-sera" and not (
                ("sq_accept_help" in state.done or state.vars.get("sera_help_accepted"))
                and ("sq_take_doll" in state.done or "got_rina_doll" in state.flags)):
            return ""
        if source["id"] == "scn-s1-npc-halvik":
            accepted = (state.vars.get("halvik_briefing_completed")
                        or "hh_accept" in state.done or state.vars.get("quest_accepted"))
            heard = "hh_accept" in state.vars.get("request_disclosures", {})
            # 장소는 부탁을 들은 때 열고, 안내 대사는 수락한 뒤에만 보여 줍니다.
            if not (accepted or silent and heard):
                return ""
        targets = [self.content.cards[target] for target, owner in INTRODUCTION_SOURCES.items()
                   if owner == source["id"] and target in self.content.cards]
        return self._display_place_introductions(targets, speaker,
            {"source_kind": "npc", "source_npc_id": source["id"]}, silent=silent)

    def _publish_observed_introduction(self, action_id):
        """실제 조사 완료 뒤 준비 정보가 가리킨 장소만 공개하는 helper 연결점입니다."""
        event = self.last_result or {}
        definition = self.content.choices.get(action_id, {})
        delta = event.get("engine_delta") or {}
        executed = event.get("executed_action_ids", [])
        if (action_id not in OBSERVATION_INTRODUCTIONS or event.get("confirmed") is not True
                or action_id not in executed or delta.get("executed_action_ids") != executed
                or action_id not in self.engine.s.done or self._travel_blocked()
                or self.engine.s.room != definition.get("room")
                or delta.get("room_before") != self.engine.s.room or delta.get("room_after") != self.engine.s.room):
            return ""
        rows = self.engine.s.log[-len(executed):] if executed else []
        if ([row.get("choice") for row in rows] != executed
                or any(row.get("actor") not in (None, self.engine.hero.id) for row in rows)):
            return ""
        targets = [self.content.cards[identifier] for identifier in OBSERVATION_INTRODUCTIONS[action_id]
                   if identifier in self.content.cards]
        return self._display_place_introductions(targets, self.current_place()["name"] + " 조사",
            {"source_kind": "engine_observation", "source_action_id": action_id,
             "source_room_id": self.engine.s.room, "performer_id": self.engine.hero.id})

    def _story_choice_allowed(self, identifier):
        if identifier.startswith("npc:attack:"):
            card = self.content.cards.get(identifier[len("npc:attack:"):], {})
            if card and (not self._person_present(card) or not self._story_person_allowed(card)):
                return False
        definition = self.content.choices.get(identifier, {})
        owner = self.npc_cards().get(definition.get("target_npc")) or next((person for person in self.npc_cards().values()
            if identifier in (person.get("dialogue") or {}).get("action_ids", [])), None)
        if owner and (not self._person_present(owner) or not self._story_person_allowed(owner)):
            return False
        place = self.current_place()["id"]
        if self.engine.s.room == "village_market":
            if (identifier in {"mk_smith", "mk_goods"} or identifier.startswith("buy:")) and place != "village_market:forge":
                return False
            if identifier in {"mk_innkeeper", "mk_rest"} and place != "village_market:inn":
                return False
        card = next((card for card in self.npc_cards().values()
                     if identifier in {self._approach(card), "talk:" + card["id"], "meet:" + card["id"]}), None)
        if card and not identifier.startswith("meet:") and not self._person_present(card):
            return False
        if self.engine.s.scene != 1:
            return True
        if identifier in EARLY_AMBIENT_ACTIONS:
            return False
        if identifier.startswith("travel:"):
            return self._place_allowed(identifier[7:])
        if identifier.startswith("move:"):
            return self._story_room_allowed(identifier[5:])
        # 입구 조사와 하강은 원본 엔진의 장소·입구·장비 조건을 따릅니다.
        # 메라/대장간/여관 방문 여부를 추가 선행 조건으로 붙이지 않습니다.
        definition = self.content.choices.get(identifier, {})
        if definition.get("interaction") == "accept" and identifier not in self.engine.s.vars.get("request_disclosures", {}):
            return False
        return not card or (self._story_person_allowed(card)
            and (identifier.startswith("meet:") or self._person_present(card)))

    def _action_respondent(self, identifier):
        """행동의 기존 대상·인물별 action_ids에서 실제 응답 주인을 읽습니다."""
        definition = self.content.choices.get(identifier, {})
        direct = self.npc_cards().get(definition.get("target_npc"))
        if direct:
            return direct
        owners = [card for card in self.npc_cards().values()
                  if identifier in (card.get("dialogue") or {}).get("action_ids", [])]
        return owners[0] if len(owners) == 1 else {}

    def _public_card_event_text(self, event):
        """이번 사건에서 실제로 공개한 카드 부분만 반환합니다."""
        card = self.content.cards.get(event.data.get("id"), {})
        if (event.kind != "card" or not card or card.get("kind") == "secret"
                or not card.get("player_text")
                or self.engine.hero.id not in self.engine.s.shown.get(card.get("id"), [])
                or "known_by" in event.data and self.engine.hero.id not in event.data["known_by"]):
            return ""
        # _view_text의 조건부 문장을 다시 전체 player_text로 확장하지 않습니다.
        # 지연 공개 part 사건은 known_by가 없으며 기존 shown 권한을 사용합니다.
        return event.text.strip() if isinstance(event.text, str) else ""

    def _register_disclosure_obligations(self, events, choice_id):
        """실제로 공개된 카드만 미전달 지식으로 보관합니다. 검색 후보는 등록하지 않습니다."""
        respondents = (self.last_result or {}).get("reply_speakers", [])
        owner = self.content.cards.get(respondents[0]["speaker_id"], {}) if len(respondents) == 1 else {}
        for event in events:
            if event.kind != "card":
                continue
            card = self.content.cards.get(event.data.get("id"), {})
            public_text = self._public_card_event_text(event)
            if not public_text or card.get("kind") in {"npc", "desc"}:
                continue
            identifier = str((self.last_result or {}).get("event_id")) + ":disclosure:" + card["id"]
            if any(row["id"] == identifier for row in self.disclosure_obligations):
                continue
            text = card["player_text"]
            row = {"id": identifier, "source_card_id": card["id"], "source_action_id": choice_id,
                "speaker_id": owner.get("id"), "kind": card.get("kind", "knowledge"), "status": "pending",
                "public_text": present_world_observation(self.engine, public_text, source_kind="card", source_id=card["id"]), "original_public_text": text,
                "semantic_verified": False, "display_message_index": None}
            self.disclosure_obligations.append(row)
            self.disclosure_state[identifier] = {"status": "pending", "source_card_id": card["id"]}

    def _confirmed_request_grants(self, speaker, request):
        """원본 수락 행동과 실제 지급 delta가 같은 기록만 의뢰의 지급 이력으로 읽습니다."""
        action_id = request.get("source_choice_id") or request.get("request_id")
        definition = self.content.choices.get(action_id, {})
        if (definition.get("interaction") != "accept" or definition.get("target_npc") != speaker
                or action_id not in self.engine.s.done or request.get("status") not in {"accepted", "completed"}):
            return []
        promised = sum(row.get("amount_cp", 0) for row in request.get("on_acceptance", [])
                       if row.get("kind") == "money" and type(row.get("amount_cp")) is int and row["amount_cp"] > 0)
        source_grant = sum(row["gold_cp"] for row in definition.get("effects", [])
                           if type(row.get("gold_cp")) is int and row["gold_cp"] > 0)
        if promised <= 0 or promised != source_grant:
            return []
        result, seen = [], set()
        for turn in self.turn_records:
            event = turn.get("engine") or {}
            delta = event.get("delta") or {}
            amount = delta.get("gold_cp_change")
            if action_id not in event.get("executed_action_ids", []) or type(amount) is not int or amount != source_grant:
                continue
            identity = (action_id, event.get("event_id") or turn.get("turn_id"))
            if identity in seen or identity[1] is None:
                continue
            seen.add(identity)
            result.append({"action_id": action_id, "request_id": request.get("request_id"),
                "turn_id": turn.get("turn_id"), "event_id": event.get("event_id"), "amount_cp": amount,
                "formatted_amount": fmt_money(amount), "issuer": speaker, "recipient": self.engine.hero.name,
                "kind": "acceptance_grant", "source": "recorded_acceptance_delta"})
        return result

    def _confirmed_reports_for(self, speaker):
        """실제로 실행한 보고의 수신자와 원본 효과만 NPC의 최신 지식으로 연결합니다."""
        card = self.npc_cards().get(speaker, {})
        if not card.get("id"):
            return []
        reports = []
        for index, entry in enumerate(self.engine.s.log):
            action_id = entry.get("choice")
            definition = self.content.choices.get(action_id, {})
            if (definition.get("operation") != "report" or definition.get("target_npc") != speaker
                    or entry.get("actor") not in {member.id for member in self.engine.s.party}):
                continue
            # 조건부 분기/AI 대사/다른 사람의 보고는 채굴하지 않습니다.
            texts = [effect["say"] for effect in definition.get("effects", [])
                     if isinstance(effect, dict) and isinstance(effect.get("say"), str)]
            if not texts:
                continue
            reports.append({"report_id": "report:" + str(index) + ":" + action_id,
                "confirmed": True, "source_log_index": index, "source_action_id": action_id,
                "recipient_speaker_id": card["id"], "topic": definition.get("report_topic", "world_report"),
                "public_text": "\n".join(texts), "facts": deepcopy(definition.get("report_facts", {}))})
        return reports

    def _completed_room_item_changes(self):
        """현재 방에서 완료한 물품 변경만 작은 읽기 자료로 복사합니다."""
        room = self.engine.s.room
        events = []
        available = None
        for turn in reversed(self.turn_records):
            if (not isinstance(turn, dict) or turn.get("kind") != "action"
                    or turn.get("status") != "completed"):
                continue
            event = turn.get("engine") or {}
            delta = event.get("delta") if isinstance(event, dict) else None
            if (not isinstance(delta, dict) or not isinstance(event.get("event_id"), str) or not event["event_id"]
                    or delta.get("room_before") != room or delta.get("room_after") != room):
                continue
            identifiers = event.get("executed_action_ids") or delta.get("executed_action_ids") or []
            if (not isinstance(identifiers, list) or not identifiers
                    or any(not isinstance(value, str) or not value for value in identifiers)):
                continue
            changes = []
            rows = delta.get("inventory_changes")
            for row in rows if isinstance(rows, list) else []:
                if not isinstance(row, dict):
                    continue
                identifier = row.get("item_id")
                quantity = row.get("quantity_change")
                current = self.engine.s.inventory.get(identifier, 0) if isinstance(identifier, str) else None
                if (not identifier or type(quantity) is not int or quantity == 0
                        or type(current) is not int or current < 0):
                    continue
                item = self.content.items.get(identifier)
                changes.append({"item_id": identifier,
                                "item_name": item.get("name") if isinstance(item, dict) and isinstance(item.get("name"), str) else None,
                                "quantity_change": quantity, "current_quantity": current})
            if not changes:
                continue
            if available is None:
                available = {row.id: row.label for row in self.choices()}
            actions = []
            for identifier in identifiers:
                definition = self.content.choices.get(identifier)
                purchase = (identifier.startswith("buy:") and identifier[4:] in self.content.items
                            and identifier[4:] in self.content.shop_order)
                once = bool(definition.get("once")) if isinstance(definition, dict) else False if purchase else None
                actions.append({"action_id": identifier,
                    "label": definition.get("label") if isinstance(definition, dict) else available.get(identifier),
                    "once": once,
                    "completed_once": identifier in self.engine.s.done if once is True else False if once is False else None,
                    "repeatable": not once if once is not None else None,
                    "currently_available": identifier in available})
            events.append({"event_id": event["event_id"],
                "source_actions": actions,
                "item_changes": changes})
            if len(events) == 4:
                break
        return {"room_id": room, "authority": "completed_engine_inventory_delta",
                "scope": "recent_up_to_four_item_change_actions_not_complete_history",
                "events": list(reversed(events))}

    def _conversation_context_fields(self, speaker):
        """자유 대화에도 화자와 본인 의뢰는 유지하고, 미표시 지식은 현재 화자에게만 전달합니다."""
        card = self.npc_cards().get(speaker, {})
        profile = card.get("dialogue") or {}
        contacts = []
        if card.get("id"):
            for identifier, receipt in self.engine.s.vars.get("campaign_introductions", {}).items():
                target = self.content.cards.get(identifier, {})
                if (not target or not isinstance(receipt, dict) or receipt.get("origin") != "controller_disclosure"
                        or receipt.get("silent") or receipt.get("source_npc_id") != card["id"] or receipt.get("target_npc_id") != identifier
                        or not self._introduced(identifier)):
                    continue
                place = self._person_place(target)
                contacts.append({"speaker_id": identifier, "name": npc_name(target), "room_id": place,
                    "room_name": MARKET_SPACES[place]["name"] if place in MARKET_SPACES else self.content.room_name(place),
                    "introduction_text": INTRODUCTION_CONTENT.get(identifier, ""),
                    "source_message_index": receipt.get("message_index")})
        owned = [row for row in self.disclosure_obligations if row.get("speaker_id") == card.get("id")]
        pending = [deepcopy(row) for row in owned if row.get("status") == "pending"]
        pending += [deepcopy(row) for row in owned if row.get("status") == "displayed"][-2:]
        requests, confirmed_grants = [], []
        for original in self.request_view():
            if original.get("issuer", {}).get("name") != speaker:
                continue
            request = deepcopy(original)
            grants = self._confirmed_request_grants(speaker, request)
            request["confirmed_grants"] = grants
            request["grant_history_status"] = "verified" if grants else "unverified"
            requests.append(request)
            confirmed_grants.extend(grants)
        speaker_profile = {"speaker_id": card.get("id"), "name": speaker,
                    "public_text": self._presentation_text(card.get("player_text", "")),
                    "role": profile.get("appearance"), "voice": profile.get("style"),
                    "disposition": profile.get("disposition"), "knowledge": deepcopy(profile.get("knowledge", {})),
                    "known_contacts": contacts}
        arrival = chapter_arrived_npcs(self.engine).get(card.get("id"))
        if arrival:
            # 뒤따라온 뒤에는 마을 첫 만남 카드 대신 합류 카드가 현재 모습과 태도를 정합니다.
            joined = self.content.cards.get(arrival, {})
            speaker_profile["public_text"] = self._presentation_text(joined.get("player_text", ""))
            speaker_profile["limitations"] = [
                "마을 의뢰와 모른다는 프로필 설명은 초기 상태다. 현재 장면에서 이 화자가 실제 참여한 확정 사건과 "
                "본인에게 확인된 보고가 명시한 범위만 우선한다. 의뢰 수락·지급·가족의 생사는 추정하지 않고 실제 기록을 따른다.",
                "지금 장면의 태도: " + (joined.get("gm_only_text") or joined.get("text", ""))]
        return {"speaker_profile": speaker_profile,
                "quest_context": {"issued_requests": requests, "confirmed_grants": confirmed_grants,
                    "confirmed_reports": self._confirmed_reports_for(speaker),
                    "interaction": self.interaction_context(speaker), "completion_authority": "engine",
                    "confirmed_item_handovers": [deepcopy(row) for row in (self.last_result or {}).get("item_handovers", [])
                                                if row.get("source_npc") == speaker]},
                "disclosure_obligations": pending, "world_policy": deepcopy(WORLD_PRESENTATION_POLICY),
                "completed_room_item_changes": self._completed_room_item_changes()}

    def _acknowledge_displayed_disclosures(self, result, blocks, message_start):
        """등록된 의무의 실제 표시 본문을 확인한 뒤에만 원장의 표시 상태를 바꿉니다."""
        by_id = {row["id"]: row for row in self.disclosure_obligations}
        for displayed in result.get("displayed_disclosures", []):
            if not isinstance(displayed, dict):
                continue
            obligation = by_id.get(displayed.get("id"))
            text = displayed.get("text")
            if (not obligation or obligation.get("status") != "pending" or not isinstance(text, str) or not text.strip()
                    or displayed.get("source_card_id") not in (None, obligation["source_card_id"])):
                continue
            index = next((index for index in range(message_start, len(self.messages))
                          if text in self.messages[index].get("content", "")), None)
            if index is None:
                continue
            obligation.update(status="displayed", display_message_index=index, displayed_text=text, semantic_verified=False)
            self.disclosure_state[obligation["id"]] = {"status": "displayed", "message_index": index,
                "source_card_id": obligation["source_card_id"], "semantic_verified": False}

    def discovery_view(self):
        """발견한 장소·인물·현재 행동을 화면과 모델이 같은 기준으로 읽습니다."""
        routes = self.map_locations()
        people = [{"name": row["name"], "card_id": row["card_id"], "here": place["current"],
                   "room_id": place["id"], "room_name": place["name"], "can_meet": row["can_meet"]}
                  for place in routes for row in place["npcs"]
                  if row["card_id"] in self._known_npcs()]
        clues = []
        for identifier in self.engine.player_known_cards(self.engine.hero.id):
            card = self.content.cards.get(identifier, {})
            if card.get("kind") in {"clue", "fact", "rumor"} and isinstance(card.get("player_text"), str):
                title = card.get("title") or card["player_text"].split("\n", 1)[0]
                clues.append({"id": identifier, "title": self._presentation_text(title[:100])})
        return {"current_room": self.current_place(),
                "people": people, "routes": routes,
                "actions": [{"id": row.id, "label": row.label, "check": row.check_text,
                             "requires": bool(self.content.choices.get(row.id, {}).get("requires"))}
                            for row in self.choices() if not row.id.startswith("npc:attack:")],
                "objective": self.progression_context(), "requests": self.request_view(), "clues": clues}

    def allowed_speakers(self):
        """현재 현장에서 공개되고 대화 가능한 원본 인물 ID만 허용합니다."""
        arrived = chapter_arrived_npcs(self.engine)
        return [{"speaker_id": card["id"], "name": name} for name, card in self.npc_cards().items()
                if self._person_present(card) and (card["id"] in self.engine.s.shown or card["id"] in arrived)
                and self._story_person_allowed(card)
                and self.engine.eligible(card["id"]) and self.engine.npc_can_talk(card["id"])]

    def dialogue_state(self, speaker="", input_kind=None):
        """실제 발화 기록으로 대화 단계를 구분합니다. 인물 설정은 입력 자료가 제공합니다."""
        card = self.npc_cards().get(speaker, {})
        player = {"kind": "player", "id": self.engine.hero.id, "name": self.engine.hero.name}
        spoken = bool(card) and any(row.get("role") == "assistant" and row.get("kind") != "narration"
            and (row.get("speaker_id") == card["id"] or row.get("speaker") == speaker)
            and isinstance(row.get("content"), str) and row["content"].strip() for row in self.messages)
        # 합류 카드로 뒤따라온 인물은 이미 일행과 아는 사이라 첫 만남으로 다루지 않습니다.
        spoken = spoken or (bool(card) and card["id"] in chapter_arrived_npcs(self.engine))
        phase = ("first_contact" if card and not spoken else
                 "action_result" if input_kind == "action" else "continue")
        return {"current_speaker": {"kind": "npc" if card else "gm", "speaker_id": card.get("id"), "name": speaker},
                "listener": player, "performer": deepcopy(player),
                "phase": phase,
                "performer_scope": "player_input_only",
                "last_input_kind": input_kind or self.last_input_kind,
                "last_confirmed_event_id": (self.last_result or {}).get("event_id"),
                "completed_item_events": [{key: deepcopy(transfer[key]) for key in
                    ("item_id", "quantity", "from", "to") if key in transfer}
                    for receipt in (self.last_result or {}).get("transaction_records", [])
                    if receipt.get("confirmed") is True for transfer in receipt.get("transfers", [])
                    if transfer.get("transfer_completed") is True]}

    def interaction_context(self, speaker):
        """공개된 현재 요청과 조건부 전달의 역할을 엔진 선언에서 읽습니다.

        새 인물 설정이나 RAG 근거를 만들지 않습니다. 실행 가능한 현재 요청 또는
        이미 수락한 요청만 다루고, 숨은 효과·후반 설명은 내보내지 않습니다.
        전달 예정과 전달 완료는 다릅니다. 완료는 현재 확정 영수증이 있을 때만 표시합니다.
        """
        card = self.npc_cards().get(speaker, {})
        if (not card or card.get("id") not in self.engine.s.shown
                or not self._person_present(card)):
            return {"requests": []}
        available = {row.id for row in self.engine.available_choices()}
        giver = {"kind": "npc", "speaker_id": card["id"], "name": speaker}
        recipient = {"kind": "player"}
        receipts = (self.last_result or {}).get("item_handovers", [])
        requests = []
        for identifier, parent in self.content.choices.items():
            accepted = identifier in self.engine.s.done
            if (parent.get("interaction") != "accept" or parent.get("target_npc") != speaker
                    or parent.get("room") != self.engine.s.room
                    or not (identifier in available or accepted)
                    or not accepted and identifier not in self.engine.s.vars.get("request_disclosures", {})):
                continue
            transfers = []
            for child_id in parent.get("auto_followups", [])[:4]:
                child = self.content.choices.get(child_id, {})
                declared = child.get("item_handover") or {}
                if (child.get("interaction") != "handover" or child.get("target_npc") != speaker
                        or child.get("room") != self.engine.s.room or child.get("once") is not True
                        or "check" in child or declared.get("source_card_id") != card["id"]):
                    continue
                item_id = declared.get("item_id")
                if item_id not in self.content.items:
                    continue
                gives = [effect for effect in child.get("effects", []) if effect.get("give") == item_id]
                quantity = gives[0].get("n", 1) if len(gives) == 1 else None
                if type(quantity) is not int or quantity < 1:
                    continue
                receipt = next((row for row in receipts if isinstance(row, dict) and row.get("confirmed") is True
                    and row.get("action_id") == child_id and row.get("item_id") == item_id), None)
                transfer = {"action_id": child_id, "relation": "conditional_handover_to_player",
                    "item_id": item_id, "item_name": self.content.items[item_id].get("name", item_id),
                    "expected_giver": deepcopy(giver), "recipient": deepcopy(recipient),
                    "planned_quantity": quantity, "player_current_quantity": self.engine.s.inventory.get(item_id, 0),
                    "status": "confirmed_completed" if receipt else
                        "current_receipt_unavailable" if accepted else "planned_after_acceptance",
                    "requires_engine_conditions": True}
                if receipt is not None:
                    transfer["confirmed_receipt"] = deepcopy(receipt)
                transfers.append(transfer)
            requests.append({"request_id": identifier, "request_issuer": deepcopy(giver),
                "request_acceptor": deepcopy(recipient), "purpose": parent.get("purpose"),
                "status": "accepted" if accepted else "offered", "conditional_transfers": transfers})
        return {"origin": "public_engine_interaction_declarations", "requests": requests}

    def _append_model_response(self, result, default_npc=""):
        """모델 블록의 ID를 서버 원본으로 다시 확인하고 화자별 메시지를 기록합니다."""
        current_stage("validation", detail="표시할 문장과 화자 확인", npc_name=default_npc)
        phase = self.dialogue_state(default_npc).get("phase")
        allowed = {row["speaker_id"]: row["name"] for row in self.allowed_speakers()}
        blocks = result.get("blocks")
        if blocks is None:
            card = self.npc_cards().get(default_npc, {})
            blocks = [{"kind": "speech" if card else "narration", "speaker_id": card.get("id"),
                       "text": result.get("text", "")}]
        if not isinstance(blocks, list) or not blocks:
            raise ValueError("표시할 대화 블록이 없습니다.")
        checked = []
        for block in blocks:
            if not isinstance(block, dict) or not isinstance(block.get("text"), str) or not block["text"].strip():
                raise ValueError("대화 블록의 본문을 확인할 수 없습니다.")
            kind, identifier = block.get("kind"), block.get("speaker_id")
            if kind == "narration" and identifier in (None, ""):
                identifier, name = None, ""
            elif kind == "speech" and identifier in allowed:
                name = allowed[identifier]
            else:
                raise ValueError("현재 장면에서 허용되지 않은 화자입니다.")
            checked.append({"kind": kind, "speaker_id": identifier, "speaker": name, "text": block["text"].strip()})
        current_stage("render", detail="확인된 대화 블록 반영", block_count=len(checked))
        message_start = len(self.messages)
        for block in checked:
            self.messages.append({"role": "assistant", "content": block["text"],
                                  **{key: block[key] for key in ("kind", "speaker_id", "speaker")}})
        self._acknowledge_displayed_disclosures(result, checked, message_start)
        counts = (phase != "first_contact" and not str(result.get("response_origin", "")).startswith("prepared_opening")
                  and result.get("response_origin") != "neutral_conversation_recovery")
        result["conversation_milestone"] = counts
        completed = self._campaign_dialogues()
        for block in checked:
            if (counts and block["kind"] == "speech" and block["speaker_id"] in CONVERSATION_MILESTONES
                    and self._can_address(self.content.cards[block["speaker_id"]])):
                completed.add(block["speaker_id"])
        self.engine.s.vars["campaign_dialogues"] = sorted(completed)
        # 할빅의 '설명 끝남'은 부탁 공개·의뢰 수락 같은 엔진 확정 행동으로만 기록합니다.
        # 자유 대화의 정보 답변(공격·돈 요구 등 엉뚱한 턴 포함)으로는 시설 안내를 붙이지 않습니다.
        if counts:
            self._publish_next_introduction(default_npc)
        self._update_discovery()
        return checked

    def _approach(self, card):
        """현재 장면에 실제로 정의된 인물 공개 행동을 찾습니다."""
        return next((row["id"] for row in self.content.choices.values()
            if row.get("room") == card.get("room") and row.get("interaction") == "talk"
            and any(effect.get("show") == card.get("id") for effect in row.get("effects", []))), None)

    def nearby_npcs(self):
        return [(person["label"], person["card_id"]) for person in self.visible_people()]

    def _discovery(self):
        """발견은 저장된 사실이며 모델 발언이나 플레이어의 추측으로 추가하지 않습니다."""
        return self.engine.s.vars.setdefault("discovery", {"rooms": [], "npcs": [], "paths": {}})

    def _update_discovery(self, choice_id=None):
        """방문·공개 카드·실행된 시나리오 주석만 발견 기록에 반영합니다."""
        record = self._discovery()
        rooms, people = set(record.get("rooms", [])), set(record.get("npcs", []))
        rooms.update(self.engine.s.visited)
        public = self.engine.player_known_cards(self.engine.hero.id)
        sources = [self.content.cards[cid] for cid in public if cid in self.content.cards]
        sources.extend(self.content.choices[cid] for cid in self.engine.s.done
                       if cid in self.content.choices and self.content.choices[cid].get("discover"))
        if choice_id in self.content.choices:
            sources.append(self.content.choices[choice_id])
        for source in sources:
            if npc_name(source):
                people.add(source["id"])
            annotation = source.get("discover", {})
            if isinstance(annotation, dict):
                rooms.update(rid for rid in annotation.get("rooms", []) if rid in self.content.rooms)
                self.reveal(annotation.get("actions", []))
                for cid in annotation.get("npcs", []):
                    card = self.content.cards.get(cid, {})
                    if not self._story_person_allowed(card):
                        continue
                    if (npc_name(card) and card.get("owner") == "all"
                            and card.get("reveal_after", 1) <= self.engine.s.scene
                            and (not card.get("req_flag") or card["req_flag"] in self.engine.s.flags)):
                        people.add(cid)
                        rooms.add(card["room"])
        current = self.content.rooms[self.engine.s.room]
        rooms.update(rid for rid in current.get("open_exits", []) if rid in self.content.rooms)
        paths = record.setdefault("paths", {})
        for number, destination in enumerate(self.content.exits(self.engine.s.room), 1):
            if self.engine.cond(current.get("exit_requires", {}).get(destination)):
                name = self.content.room_name(destination)
                paths[destination] = current.get("exit_labels", {}).get(destination) or (
                    name if name in current.get("look_text", "") else f"눈앞에 이어진 길 {number}")
        # 컨트롤러가 실제 공개한 소개는 여러 선택 장소를 함께 가리킬 수 있습니다.
        for identifier in self.engine.s.vars.get("campaign_introductions", {}):
            card = self.content.cards.get(identifier, {})
            if card and self._introduced(identifier):
                people.add(identifier)
                rooms.add(card["room"])
        # 현재 장면의 직접 안내 대상도 같은 공개 조건으로 확인합니다.
        progress = self.progression_context()
        target = self.npc_cards().get(progress["next_npc"], {})
        if target and self._story_person_allowed(target):
            people.add(target["id"])
            rooms.add(target["room"])
        people = {cid for cid in people if cid in self.content.cards
                  and self._story_person_allowed(self.content.cards[cid])}
        rooms = {rid for rid in rooms if self._story_room_allowed(rid)}
        record["paths"] = {rid: label for rid, label in paths.items() if self._story_room_allowed(rid)}
        record.update(rooms=sorted(rooms), npcs=sorted(people))

    def _known_npcs(self):
        return {cid for cid in (set(self._discovery().get("npcs", [])) | set(self.engine.s.shown)
                               | set(chapter_arrived_npcs(self.engine)))
                if npc_name(self.content.cards.get(cid, {}))
                and self._story_person_allowed(self.content.cards[cid])}

    def _room_label(self, room_id):
        record = self._discovery()
        if room_id in record.get("rooms", []) or room_id in self.engine.s.visited:
            return self.content.room_name(room_id)
        return record.get("paths", {}).get(room_id, "아직 알지 못하는 곳")

    def _person_label(self, card):
        return npc_name(card) if card["id"] in self._known_npcs() else "낯선 사람"

    def _public_text(self, text, *, executable_label=False):
        """화면·행동 연결에 전달할 라벨에서 미발견 고유명을 제외합니다."""
        if not isinstance(text, str):
            return text
        for name, card in self.npc_cards().items():
            if card["id"] not in self._known_npcs() and name in text:
                if card["room"] != self.engine.s.room:
                    if executable_label:
                        text = text.replace(name, "그 사람")
                        continue
                    return None
                text = text.replace(name, self._person_label(card))
        known, _ = self._public_paths()
        for room_id in self.content.rooms:
            name = self.content.room_name(room_id)
            if name in text and room_id not in self.engine.s.visited and room_id not in self._discovery().get("rooms", []):
                if room_id not in known:
                    if executable_label:
                        text = text.replace(name, "앞쪽 공간")
                        continue
                    return None
                text = text.replace(name, self._room_label(room_id))
        return text

    def _presentation_text(self, text):
        """생성용 사본에서만 미발견 고유명을 가립니다. 사건·수치·원문 기록은 보존합니다."""
        if not isinstance(text, str):
            return text
        text = present_world_observation(self.engine, text)
        public = self._public_text(text)
        if public is not None:
            return public
        for name, card in self.npc_cards().items():
            if card["id"] not in self._known_npcs():
                text = text.replace(name, "낯선 사람")
        discovered = set(self._discovery().get("rooms", [])) | set(self.engine.s.visited)
        for room_id in self.content.rooms:
            if room_id not in discovered:
                text = text.replace(self.content.room_name(room_id), self._room_label(room_id))
        return text

    def progression_options(self):
        """조건을 만족한 공개 시나리오의 다음 행동만 대화의 근거로 제공합니다."""
        available = {choice.id: choice for choice in self.choices()}
        result = []
        for option in self._guided_suggestions():
            identifier = option.get("action_id")
            if identifier:
                result.append({"id": identifier, "label": option["text"],
                    "source": {"kind": "progression", "room_id": self.engine.s.room}})
        for row in self.content.rooms[self.engine.s.room].get("suggestions", []):
            identifier = row.get("action_id")
            if (identifier in available and self.engine.cond(row.get("requires"))
                    and (not row.get("npc_name") or row["npc_name"] == self.npc)
                    and self._story_choice_allowed(identifier)):
                result.append({"id": identifier, "label": available[identifier].label,
                    "source": {"kind": "authored_scene_option", "room_id": self.engine.s.room,
                               "trigger": row.get("trigger", "")}})
        return result

    def _guided_suggestions(self):
        """공개된 선택 장소와 현재 행동을 제안하며 방문 순서는 강제하지 않습니다."""
        progress = self.progression_context()
        if self.engine.s.scene != 1:
            return []
        stage, action = progress["stage"], progress["next_action_id"]
        available = {row.id: row for row in self.choices()}
        if stage in {"optional_preparation", "well_exploration"}:
            options = []
            if self.engine.s.room == "well_side":
                local = "ws_descend" if "well_entrance_known" in self.engine.s.flags else "ws_open_well"
                if local in available:
                    options.append({"text": available[local].label, "action_id": local, "source": "progression"})
            for place in self.map_locations():
                if place["reachable"] and not place["current"] and any(
                        place["id"] == row["room_id"] for row in progress["allowed_guidance"]):
                    options.append({"text": place["name"] + "으로 간다", "action_id": "travel:" + place["id"],
                                    "source": "optional_destination"})
            return options
        if progress.get("introduction_pending"):
            return []
        alternatives = []
        if ("sq_accept_help" in self.engine.s.done or self.engine.s.vars.get("sera_help_accepted")) and self.engine.s.room != "well_side":
            if any(row["id"] == "well_side" and row["reachable"] for row in self.map_locations()):
                alternatives.append({"text": "우물가로 간다", "action_id": "travel:well_side", "source": "optional_destination"})
        if action.startswith("meet:"):
            card = self.npc_cards().get(progress["next_npc"], {})
            if self._person_present(card):
                action = self._approach(card) if self._approach(card) in available else "talk:" + card.get("id", "")
        if action not in available:
            return alternatives
        text = available[action].label
        if action.startswith("offer:"):
            text = "부탁의 내용을 듣는다"
        elif action.startswith("meet:"):
            text = josa(progress["next_npc"], "을") + " 찾아간다"
        return [{"text": text, "action_id": action, "source": "progression"}, *alternatives]

    def _public_paths(self):
        """방문·출처 안내·직접 관찰한 출구만 경로 탐색에 사용합니다."""
        record = self._discovery()
        known = {rid for rid in set(self.engine.s.visited) | set(record.get("rooms", []))
                 | set(record.get("paths", {})) | {self.engine.s.room} if self._story_room_allowed(rid)}
        # 전체 지형을 여는 조작은 보라색 개발자 이동 도구에만 둡니다.
        paths, queue = {self.engine.s.room: []}, deque([self.engine.s.room])
        while queue:
            origin = queue.popleft()
            room = self.content.rooms[origin]
            for destination in self.content.exits(origin):
                if (destination in known and destination not in paths
                        and self.engine.cond(room.get("exit_requires", {}).get(destination))):
                    paths[destination] = paths[origin] + [destination]
                    queue.append(destination)
        return known, paths

    def _travel_blocked(self):
        return bool(self.pending or self.engine.s.pending or self.engine.s.combat or self.engine.s.ended)

    def map_locations(self):
        """공개 장소와 만날 수 있는 인물만 반환하며 실제 이동은 실행하지 않습니다."""
        known, paths = self._public_paths()
        blocked = self._travel_blocked()
        locations = []
        for room_id in self.content.rooms:
            if room_id not in known:
                continue
            reachable = room_id in paths and not blocked
            people = []
            for name, card in self.npc_cards().items():
                if (card["room"] != room_id or not self._story_person_allowed(card) or (
                        card.get("owner") != "all" or card.get("reveal_after", 1) > self.engine.s.scene
                        or card.get("req_flag") and card["req_flag"] not in self.engine.s.flags
                        or card["id"] not in self._known_npcs() and room_id != self.engine.s.room)):
                    continue
                people.append({"name": self._person_label(card), "card_id": card["id"],
                               "can_meet": reachable and self.engine.npc_can_talk(card["id"])})
            locations.append({"id": room_id, "name": self._room_label(room_id), "aliases": self._place_aliases(room_id),
                              "current": room_id == self.engine.s.room, "reachable": reachable, "npcs": people})
        projected = []
        for location in locations:
            if location["id"] != "village_market":
                projected.append({**location, "native_id": location["id"]})
                continue
            for place, info in MARKET_SPACES.items():
                if not self._place_allowed(place):
                    continue
                projected.append({"id": place, "native_id": "village_market", "name": info["name"],
                    "aliases": self._place_aliases(place),
                    "current": self.current_place()["id"] == place,
                    "reachable": location["reachable"],
                    "npcs": [row for row in location["npcs"] if row["card_id"] == info["npc_id"]]})
        return projected

    def _move_local_place(self, place):
        if place not in MARKET_SPACES or self.engine.s.room != "village_market" or not self._place_allowed(place):
            raise ValueError("지금 들어갈 수 있는 장소가 아닙니다.")
        if self._travel_blocked():
            raise ValueError("현재 판정이나 전투를 먼저 마쳐 주세요.")
        if place == self.current_place()["id"]:
            return
        before = self.current_place()["id"]
        self.engine.s.vars["presentation_place"] = place
        self.npc = ""
        self._record([Event("move", "== " + MARKET_SPACES[place]["name"] + " ==",
                            {"from_place": before, "to_place": place, "native_room": "village_market"})],
                     player_input=MARKET_SPACES[place]["name"] + "으로 이동한다")
        self._auto_meet_target()

    def _auto_meet_target(self):
        """목적지에서 현재 안내 대상과 첫 만남만 연결합니다. 수락·지급은 하지 않습니다.
        방 데이터에 "meet_on_arrival": false가 있으면 연결하지 않고, 등장 문장 뒤 플레이어가 말을 걸게 둡니다."""
        if self.content.rooms[self.engine.s.room].get("meet_on_arrival") is False:
            return
        if self._travel_transit or self._travel_blocked() or any(row.get("kind") in {"check", "damage", "trap", "combat", "end"}
                for row in (self.last_result or {}).get("public_event_records", [])):
            return
        name = self.progression_context().get("next_npc")
        card = self.npc_cards().get(name, {})
        if not card or not self._person_present(card):
            local = [self.content.cards[row["card_id"]] for row in self.visible_people()
                     if row["card_id"] not in self.engine.s.shown]
            card = local[0] if len(local) == 1 else {}
        if not card or card["id"] in self.engine.s.shown or not self._can_address(card):
            return
        approach = self._approach(card)
        if approach in {row.id for row in self.choices()}:
            self.propose(approach, direct=True)

    def travel_to(self, room_id, npc_name=None):
        """공개 경로를 한 칸씩 실제 실행하고, 요청한 인물은 도착 후 접근합니다."""
        if self._travel_blocked():
            raise ValueError("현재 전투·판정·확인 대기를 먼저 마쳐 주세요.")
        room_id = "village_market:forge" if room_id == "village_market" else room_id
        locations = {row["id"]: row for row in self.map_locations()}
        destination = locations.get(room_id)
        if not destination or not destination["reachable"]:
            raise ValueError("현재 공개된 경로로 갈 수 없는 장소입니다.")
        card = next((card for card in self.npc_cards().values() if npc_name in
                     {card["id"], self._person_label(card)}), None) if npc_name else None
        if npc_name and (not card or not any(person["card_id"] == card["id"] and person["can_meet"] for person in destination["npcs"])):
            raise ValueError("그 장소에서 만날 수 있는 인물이 아닙니다.")
        native = destination.get("native_id", room_id)
        _, paths = self._public_paths()
        executed = []
        steps = paths[native]
        try:
            for index, step in enumerate(steps):
                action_id = "move:" + step
                if self._travel_blocked() or action_id not in {choice.id for choice in self.choices()}:
                    self.last_status = "이동 중 상황이 바뀌어 멈췄습니다. 현재 행동을 확인해 주세요."
                    return False
                self._travel_transit = index < len(steps) - 1
                if step == "village_market" and room_id in MARKET_SPACES:
                    self.engine.s.vars["presentation_place"] = room_id
                self.propose(action_id, direct=True)
                executed.append(action_id)
                if self._travel_blocked() or any(row.get("kind") in {"check", "damage", "trap", "combat", "end"}
                        for row in (self.last_result or {}).get("public_event_records", [])):
                    self.last_status = "이동 중 사건이 발생해 현재 장소에서 멈췄습니다."
                    return False
        finally:
            self._travel_transit = False
            self.debug["지도 이동"] = {"실행한 행동": executed, "도착": self.engine.s.room == native}
        if room_id in MARKET_SPACES and self.current_place()["id"] != room_id:
            self._move_local_place(room_id)
        if npc_name:
            if (card.get("room") != self.engine.s.room or not self.engine.eligible(card["id"])
                    or not self.engine.npc_can_talk(card["id"])):
                raise ValueError("도착 후 대화할 수 없는 상태로 바뀌었습니다.")
            choices = {choice.id for choice in self.choices()}
            approach = self._approach(card)
            talk = "talk:" + card["id"]
            action_id = approach if approach in choices else talk if talk in choices else None
            if self.npc_cards().get(self.npc, {}).get("id") == card["id"] and card["id"] in self.engine.s.shown:
                action_id = None
            elif action_id:
                self.propose(action_id, direct=True)
                executed.append(action_id)
            else:
                self.talk_to(card["id"])
            if self._travel_blocked():
                self.debug["지도 이동"] = {"실행한 행동": executed, "도착": True}
                return False
        self.debug["지도 이동"] = {"실행한 행동": executed, "도착": True, "대화 상대": self.npc}
        self.refresh_suggestions()
        self._auto_meet_target()
        return True

    def visit_npc(self, name):
        """공개 지도에서 인물을 다시 확인한 뒤 이동과 만남을 연결합니다."""
        for room in self.map_locations():
            person = next((person for person in room["npcs"] if name in {person["name"], person["card_id"]} and person["can_meet"]), None)
            if person:
                return self.travel_to(room["id"], npc_name=person["card_id"])
        raise ValueError("현재 공개된 경로로 만날 수 없는 인물입니다.")

    def visible_people(self):
        """현재 장소의 공개 조건을 통과한 사람과 실제 접근 행동만 노출합니다."""
        available = {choice.id for choice in self.choices()}
        people = []
        for name, card in self.npc_cards().items():
            if (not self._person_present(card) or not self._story_person_allowed(card)
                    or not self.engine.eligible(card["id"]) or not self.engine.npc_can_talk(card["id"])):
                continue
            approach = self._approach(card)
            people.append({"card_id": card["id"], "name": self._person_label(card), "label": self._person_label(card),
                "presence": self._presence(card),
                "approach_action": (approach if approach in available
                                    else "talk:" + card["id"] if "talk:" + card["id"] in available else None),
                "met": card["id"] in self.engine.s.shown})
        return people

    def scene_context(self):
        """엔진의 위치·관찰·인물·출구만 전달합니다. 카드 본문은 팀 입력을 통해 받습니다."""
        room = self.content.rooms[self.engine.s.room]
        aftermath = []
        for name, card in self.npc_cards().items():
            if self._person_present(card):
                status = self.engine.npc_state(card["id"])
                if not status["can_talk"]:
                    aftermath.append({"name": self._person_label(card), "status": status["status"], "hp": status["hp"]})
        place = self.current_place()
        return {"room_id": self.engine.s.room, "place_id": place["id"], "room_name": place["name"],
                "observation": self._public_text(present_world_observation(self.engine, room.get("look_text", ""), source_kind="room")) or "", "people": self.visible_people(),
                "aftermath": aftermath,
                "exits": [{"id": choice.id, "destination": self._room_label(choice.id[5:])}
                          for choice in self.choices() if choice.id.startswith("move:")]}

    def _presence(self, card):
        """이곳에 있는 인물 한 줄. 아직 만나지 않았으면 카드의 등장 문장(presence_text)으로 보여 준다."""
        text = (card.get("dialogue") or {}).get("presence_text")
        if text and card["id"] not in self.engine.s.shown:
            return text
        label = self._person_label(card)
        return label + ("이" if (ord(label[-1]) - ord("가")) % 28 else "가") + " 이곳에 있다."

    def _stranger(self, card):
        """아직 만나지 않은 인물을 부르는 말. 카드에 겉모습(appearance)이 있으면 그것, 없으면 이름(모르면 '낯선 사람')."""
        look = (card.get("dialogue") or {}).get("appearance")
        if look and card["id"] not in self.engine.s.shown:
            return look
        return self._person_label(card)

    def scene_opportunities(self, exclude_card_ids=()):
        context = self.scene_context()
        parts = [person["presence"] for person in context["people"]
                 if person["presence"] and person["card_id"] not in exclude_card_ids]
        for person in context["aftermath"]:
            label = {"dead": "숨진 채 쓰러져 있다", "unconscious": "의식을 잃고 쓰러져 있다"}.get(person["status"], "전투 중이다")
            parts.append(josa(person["name"], "는") + " " + label + ".")
        if context["exits"]:
            parts.append("이어진 길: " + " · ".join(item["destination"] for item in context["exits"]) + ".")
        return "\n\n".join(parts)

    def _asked_recently(self, text, player_message=None):
        """현재 인물에게 이미 한 말은 띄어쓰기·문장부호가 달라도 다시 추천하지 않습니다."""
        normalize = lambda value: re.sub(r"[\W_]+", "", re.sub(r"^\s*\[(?:대화|행동|이동)\]\s*", "", value)).casefold()
        previous = [row["content"] for row in self.histories.get(self.npc, [])[-12:]
                    if row.get("role") == "user" and isinstance(row.get("content"), str)]
        if player_message:
            previous.append(player_message)
        if self.messages and self.messages[-1]["role"] == "user":
            previous.append(self.messages[-1]["content"])
        target = normalize(text)
        return bool(target) and target in {normalize(value) for value in previous}

    def _suggestion_option(self, value):
        """표시 종류와 실제 전송할 원문을 나누고 행동 종류는 엔진 정의를 따릅니다."""
        option = dict(value) if isinstance(value, dict) else {"text": value, "source": "model"}
        text = re.sub(r"^\s*\[(?:대화|행동|이동)\]\s*", "", option.get("text", "")).strip()
        action_id, kind = option.get("action_id", ""), option.get("kind", "dialogue")
        if action_id:
            definition = self.content.choices.get(action_id, {})
            if action_id.startswith("move:"):
                kind = "move"
            elif action_id.startswith("meet:"):
                card = self.content.cards.get(action_id[5:], {})
                kind = "dialogue" if self._person_present(card) else "move"
            elif action_id.startswith("travel:"):
                kind = "move"
            else:
                kind = "dialogue" if action_id.startswith("talk:") or definition.get("interaction") == "talk" else "action"
        if not isinstance(kind, str) or kind not in {"dialogue", "action", "move"}:
            kind = "dialogue"
        label = option.get("label") or text
        label = re.sub(r"^\s*\[(?:대화|행동|이동|판정)\]\s*", "", label).strip()
        is_check = bool(action_id and self.content.choices.get(action_id, {}).get("check"))
        tag = "판정" if is_check else {"dialogue": "대화", "action": "행동", "move": "이동"}[kind]
        return {**option, "kind": kind, "text": text, "is_check": is_check,
                "label": "[" + tag + "] " + label}

    def refresh_suggestions(self, generated=None, player_message=None):
        """첫 만남 선택지와 현재 턴의 새 추천을 구분하고 유효한 진행 선택지를 섞습니다."""
        if self.pending or self.engine.s.combat or self.engine.s.ended:
            self.suggestions = []
            return
        choices = self.shown()
        available = {choice.id for choice in choices}
        available.update("meet:" + person["card_id"] for room in self.map_locations()
                         for person in room["npcs"] if person["can_meet"] and person["name"] != self.npc)
        used = self.engine.s.vars.get("used_suggestion_groups", [])
        rows = []
        group = None
        # 실패·생성 중인 질문은 첫 만남을 완료한 것으로 세지 않습니다.
        # 이전 저장 파일은 성공 뒤에만 사용자 행을 쌓았으므로 상태가 없으면 완료로 봅니다.
        discussed = any(row.get("role") == "user" and (row.get("dialogue_turn") or "memory_turn" in row)
                        and row.get("generation_status", "completed") == "completed"
                        for row in self.histories.get(self.npc, []))
        for option in self.content.rooms[self.engine.s.room].get("suggestions", []):
            if any(row["id"] not in self.engine.s.vars.get("request_disclosures", {})
                   for row in self._request_candidates()):
                continue
            if not self._campaign_suggestion_allowed(option):
                continue
            if option.get("npc_name") and option["npc_name"] != self.npc:
                continue
            if option.get("once_key") in used or not self.engine.cond(option.get("requires")):
                continue
            if option.get("action_id") and option["action_id"] not in available:
                continue
            if discussed and option.get("trigger") in {"first_contact", "first_offer"}:
                continue
            if group is not None and option.get("once_key") != group:
                continue
            group = option.get("once_key")
            rows.append({**option, "source": "scene"})
        fresh = list(generated or [])
        target_count = (1 if self.last_generation_seconds > 6 else 3) if fresh else 2
        candidates = self._guided_suggestions() + fresh + rows
        latest_action = ((self.last_result or {}).get("engine_delta") or {}).get("executed_action_id")
        selected, seen = [], set()
        for value in candidates:
            option = dict(value) if isinstance(value, dict) else {"label": value, "text": value, "source": "model"}
            action_id, text = option.get("action_id"), option.get("text", "")
            if not self._campaign_suggestion_allowed(option):
                continue
            if not isinstance(text, str) or not text.strip():
                continue
            if self._public_text(text) != text:
                continue
            if action_id and action_id not in available:
                continue
            if action_id and action_id == latest_action:
                continue
            if not action_id and self._asked_recently(text, player_message):
                continue
            key = action_id or re.sub(r"[\W_]+", "", text).casefold()
            if key not in seen:
                selected.append(self._suggestion_option(option))
                seen.add(key)
        # 실행하지 않은 물리 행동을 만들어 빈 칸을 채우지는 않습니다.
        self.suggestions = selected[:target_count]

    def _campaign_suggestion_allowed(self, option):
        """익명 주민 소문 고정 행동을 추천·저장된 버튼에서 제외합니다."""
        if self.engine.s.scene != 1:
            return True
        identifier = option.get("action_id", "") if isinstance(option, dict) else ""
        if identifier and not self._story_choice_allowed(identifier):
            return False
        text = option.get("text", option.get("label", "")) if isinstance(option, dict) else str(option)
        if not isinstance(text, str):
            return False
        if self._public_text(text) != text:
            return False
        named = any(name in text for name in self.npc_cards())
        return named or not (re.search(r"(?:마을\s*사람|주민들?).*(?:묻|물어|소문)", text)
                             or re.search(r"소문(?:을|\s)*\s*(?:듣|들어|들으|모으|모은|수집|알아)", text))

    def _consume_suggestions(self, selected=None):
        groups = self.engine.s.vars.setdefault("used_suggestion_groups", [])
        if selected and selected.get("once_key") and selected["once_key"] not in groups:
            groups.append(selected["once_key"])
        self.suggestions = []

    def choose_suggestion(self, index):
        """추천 버튼도 같은 사용자 입력·게임 행동 경로로 보냅니다."""
        if type(index) is not int or not 0 <= index < len(self.suggestions):
            raise ValueError("현재 표시된 선택지를 다시 골라 주세요.")
        option = dict(self.suggestions[index])
        if not self._campaign_suggestion_allowed(option):
            raise ValueError("현재 진행 순서에 맞는 선택지를 다시 골라 주세요.")
        revision_before = self.revision
        once_key = option.get("once_key")
        already_used = once_key in self.engine.s.vars.get("used_suggestion_groups", [])
        self._consume_suggestions(option)
        if option.get("action_id"):
            self.last_input_kind = "action"
            self.messages.append({"role": "user", "content": option["text"], "input_kind": "action",
                                  "action_id": option["action_id"],
                                  "speaker_id": self.engine.hero.id, "speaker": self.engine.hero.name})
            if option["action_id"].startswith("meet:"):
                self.visit_npc(option["action_id"][5:])
            else:
                self.propose(option["action_id"], direct=True)
            self.refresh_suggestions()
        else:
            try:
                self.send(option["text"], input_kind="action" if option.get("kind") in {"action", "move"} else "speech")
            except Exception:
                # 대답이 나오기 전에 실패한 순수 대화만 선택 그룹을 되돌립니다.
                # 이동·거래 등 이미 확정된 엔진 행동과 다른 그룹의 기록은 유지합니다.
                if (option.get("kind", "dialogue") == "dialogue" and once_key and not already_used
                        and self.revision == revision_before and self.retryable_dialogue_turn_id() is not None):
                    groups = self.engine.s.vars.get("used_suggestion_groups", [])
                    self.engine.s.vars["used_suggestion_groups"] = [key for key in groups if key != once_key]
                    self._failed_dialogue["suggestion_once_key"] = once_key
                raise

    def quest_journal(self):
        """시나리오에 정의된 실제 조건을 읽어 목표와 현재 단계를 보여 줍니다."""
        lines = []
        disclosed = {row["title"] for row in self.request_view()}
        for scene in self.content.scenes:
            for quest in scene.get("quest_log", {}).values():
                condition = quest.get("accepted_when")
                accepted = bool(condition) and self.engine.cond(condition)
                done_condition = quest.get("completed_when")
                done = bool(done_condition) and self.engine.cond(done_condition)
                if not self.engine.developer:
                    if quest["title"] not in disclosed:
                        continue
                    visible = quest.get("visible_when")
                    if (visible is not None and not self.engine.cond(visible)
                            or visible is None and not (accepted or done)):
                        continue
                lines.append(("✓ " if done else "진행 · " if accepted else "의뢰 · ") + quest["title"])
                lines.append(quest.get("summary", ""))
                for step in quest.get("steps", []):
                    if step.get("when") and self.engine.cond(step["when"]):
                        lines.append("  ✓ " + step["label"])
        return "\n\n".join(lines)

    def _story_say_texts(self):
        """장면 효과에 선언된 문장만 구분해 주사위·함정의 계산 안내와 나눕니다."""
        if not hasattr(self, "_declared_story_says"):
            declared = set()

            def collect(value):
                if isinstance(value, dict):
                    for field in ("say", "end_scene"):
                        if isinstance(value.get(field), str):
                            declared.add(value[field])
                    for child in value.values():
                        collect(child)
                elif isinstance(value, list):
                    for child in value:
                        collect(child)

            collect(self.content.scenes)
            collect(self.content.effect_sets)
            self._declared_story_says = declared
        return self._declared_story_says

    def _record(self, events, transaction_record=None, choice_id=None, player_input="", engine_delta=None,
                opening_scene=False, before_state=None):
        """엔진 사건과 공개 지식을 기록한 뒤 이야기 표현만 출력 모델에 맡깁니다.

        새 게임의 도입은 장면 정의를 표시합니다. 공개된 원본 카드·장면 문장은
        감사 기록과 참고 자료에 남깁니다. 출력 모델이 실패하면 실제 공개된 부분만
        보존합니다. 수치·주사위·거래·함정의 계산 안내는 확정 결과로 표시합니다.
        """
        started, message_start = time.perf_counter(), len(self.messages)
        self.cancel_recommendations()
        events = list(events)
        if getattr(self.content, "campaign_chapter_source", None) == "scenario_rag_preview":
            self.engine._campaign_sync_people()
        self._update_discovery(choice_id)
        movement_scene = any(event.kind == "move" for event in events)
        quiet_transit = self._travel_transit and movement_scene and not any(
            event.kind in {"check", "damage", "trap", "combat", "end"} for event in events)
        opening_text = ""
        if opening_scene and movement_scene:
            room = self.content.rooms[self.engine.s.room]
            intro = room.get("opening_narration")
            if isinstance(intro, str) and intro.strip():
                # 시작 도입은 재방문·일반 대화와 분리해 원문 순서대로 한 번 표시합니다.
                opening_text = intro
                arrival = room.get("arrival_hook")
                if isinstance(arrival, str) and arrival.strip():
                    opening_text += "\n\n" + arrival
                else:
                    # 먼저 다가오는 인물이 없으면, 이곳에 있는 인물의 등장 문장을 도입 뒤에 붙인다 ('여인이 서 있다')
                    people = [person["presence"] for person in self.scene_context()["people"] if person["presence"]]
                    if people:
                        opening_text += "\n\n" + "\n\n".join(people)
        opening_inserted = False
        if movement_scene and not self.engine.s.combat and not quiet_transit:
            room = self.content.rooms[self.engine.s.room]
            key = "arrival_hook:" + self.engine.s.room
            parts = []
            arrival_hook = ""
            introduced = set()
            if room.get("arrival_hook") and key not in self.engine.s.once_done:
                self.engine.s.once_done.add(key)
                parts.append(room["arrival_hook"])
                arrival_hook = room["arrival_hook"]
                if room.get("auto_meet"):
                    introduced.add(room["auto_meet"])
            opportunities = self.scene_opportunities(exclude_card_ids=introduced)
            if opportunities:
                parts.append(opportunities)
            if parts:
                events.append(Event("scene_cue", "\n\n".join(parts), {"arrival_hook": arrival_hook}))
        public, public_records, narratives = [], [], []
        for event in events:
            card_id = event.data.get("id") if event.kind == "card" else None
            card = self.content.cards.get(card_id, {}) if card_id else {}
            text = event.text
            if npc_name(card):
                self.npc = npc_name(card)
                self.scene_focus_explicit = False
            story = (event.kind in {"card", "scene_cue", "interaction"}
                     or event.kind in {"say", "end"} and event.text in self._story_say_texts())
            if opening_text and story:
                # 최초 배경은 위 도입으로 표시하고, 공개 사건·감사 기록은 그대로 남깁니다.
                pass
            elif story and not quiet_transit:
                reference = {"kind": event.kind,
                             "source_id": choice_id or "", "knowledge_only": event.kind == "card"}
                if card_id:
                    reference.update(source_card_id=card_id,
                                     known_by=deepcopy(event.data.get("known_by", [])),
                                     public_text=self._public_card_event_text(event))
                else:
                    reference["text"] = event.text
                narratives.append(reference)
            elif event.kind != "flag" and not quiet_transit and not getattr(self, "_collecting_purchase_receipts", False):
                self.messages.append({"role": "assistant", "content": text,
                                      "speaker": "", **({"response_origin": "confirmed_authored_say"}
                                                        if event.kind == "say" else {})})
                if event.kind == "move" and opening_text and not opening_inserted:
                    self.messages.append({"role": "assistant", "content": opening_text, "speaker": ""})
                    opening_inserted = True
            self.audit.append({"kind": event.kind, "text": text, "data": deepcopy(event.data)})
            if event.kind not in {"flag", "card"}:
                public.append(event.text)
                public_records.append({"kind": event.kind, "text": event.text, "data": deepcopy(event.data)})
        self.revision += 1
        if self.npc and (not self._person_present(self.npc_cards()[self.npc])
                         or not self.engine.npc_can_talk(self.npc_cards()[self.npc]["id"])):
            self.npc = ""
        if events:
            witness = self.npc if (self.npc and self.npc_cards()[self.npc]["room"] == self.engine.s.room
                and self.engine.npc_can_talk(self.npc_cards()[self.npc]["id"])) else ""
            self.last_result = {"confirmed": True, "event_id": f"game:{self.revision}",
                "state_before": deepcopy(before_state or (engine_delta or {}).get("state_before")),
                "public_events": public, "public_event_records": public_records,
                "state_after": self.rag_state(), "witness_npc": witness}
            self.last_result["revealed_card_ids"] = [event.data["id"] for event in events
                if event.kind == "card" and event.data.get("id") in self.content.cards]
            if engine_delta is not None:
                self.last_result["engine_delta"] = deepcopy(engine_delta)
            records = (transaction_record if isinstance(transaction_record, list) else
                       [transaction_record] if transaction_record is not None else [])
            if records:
                self.last_result["transaction_records"] = deepcopy(records)
                parties = {name for record in records for name in record.get("knowledge_npcs", [])}
                self.last_result["witness_npc"] = next(iter(parties)) if len(parties) == 1 else ""
            self.last_result["executed_action_ids"] = list((engine_delta or {}).get(
                "executed_action_ids", [choice_id] if choice_id else []))
            self.last_result["item_handovers"] = [deepcopy(record["item_handover"])
                for record in records if record.get("confirmed") is True and record.get("item_handover")]
            reply_ids = set()
            if not movement_scene:
                reply_ids.update(identifier for identifier in self.last_result["revealed_card_ids"]
                                 if npc_name(self.content.cards[identifier]))
                target = self.content.choices.get(choice_id, {}).get("target_npc")
                if target in self.npc_cards():
                    reply_ids.add(self.npc_cards()[target]["id"])
                owner = self._action_respondent(choice_id)
                if owner:
                    reply_ids.add(owner["id"])
                if isinstance(choice_id, str) and choice_id.startswith("talk:"):
                    reply_ids.add(choice_id[5:])
                for record in records:
                    reply_ids.update(self.npc_cards()[name]["id"] for name in record.get("knowledge_npcs", [])
                                     if name in self.npc_cards())
            self.last_result["reply_speakers"] = [{"speaker_id": identifier, "name": npc_name(self.content.cards[identifier])}
                for identifier in sorted(reply_ids) if identifier in self.content.cards
                and self._can_address(self.content.cards[identifier])]
        # 검증된 구매·숙박도 실제 상호작용입니다. 인사만 듣고 건너뛰는 경우와
        # 구분하며, 완료 안내를 표시한 뒤에만 바로 다음 대상을 공개합니다.
        completion = self._confirmed_result_display(choice_id)
        if not completion and not movement_scene:
            self._register_disclosure_obligations(events, choice_id)
        if completion and completion["sources"]:
            actor = self.npc_cards().get(completion["speaker"], {})
            if actor.get("id") in CONVERSATION_MILESTONES:
                completed = self._campaign_dialogues() | {actor["id"]}
                self.engine.s.vars["campaign_dialogues"] = sorted(completed)
        # 이번 호출의 자료만 사용하며 다음 행동으로 표시 대기를 넘기지 않습니다.
        if narratives or completion:
            action = player_input or self.content.choices.get(choice_id, {}).get("label") or "현재 장소를 확인한다"
            rendered = self._render_action_result(narratives, action, choice_id, movement_scene=movement_scene)
            record_displayed_choice_observations(self.engine, public_records, choice_id=choice_id,
                                                messages=self.messages, message_start=message_start)
            self._publish_preparation_thought(choice_id, movement_scene)
            return rendered
        if events and (choice_id or player_input):
            record_displayed_choice_observations(self.engine, public_records, choice_id=choice_id,
                                                messages=self.messages, message_start=message_start)
            shown = "\n\n".join(row["content"] for row in self.messages[message_start:])
            self._record_turn_diagnostics("action", player_input, {"npc_name": ""},
                {"text": shown, "model_generated": False}, started)
        return {"generated": False, "error": None, "narrative_count": 0}

    def _publish_preparation_thought(self, choice_id, movement_scene=False):
        """실제 우물 관찰과 현재 가방을 근거로 준비 생각을 한 번 표시합니다.

        장비를 사거나 지급하지 않습니다. 필요한 물품이 바뀌면 다시 안내하며,
        이동 중간 경유지·미완료 조사·대화만으로 새로운 장소를 공개하지 않습니다.
        """
        definition = self.content.choices.get(choice_id, {})
        inspected = definition.get("operation") == "inspect"
        if not inspected and not movement_scene:
            return
        hint = well_preparation_hint(self, choice_id if inspected else None)
        if not hint:
            return
        fingerprint = hashlib.sha256(hint["text"].encode("utf-8")).hexdigest()
        previous = self.engine.s.vars.get("preparation_advice_last", {})
        if previous.get("fingerprint") == fingerprint:
            return
        text = "**" + self.engine.hero.name + "의 생각**\n\n" + hint["text"]
        index = len(self.messages)
        self.messages.append({"role": "assistant", "speaker": "", "kind": "narration",
            "content": text, "response_origin": "player_preparation_thought"})
        record = {"fingerprint": fingerprint, "message_index": index,
            "source_action_id": hint["source_action_id"], "event_id": (self.last_result or {}).get("event_id")}
        self.engine.s.vars["preparation_advice_last"] = record
        self.audit.append({"kind": "preparation_thought", "text": text,
                           "data": {**deepcopy(record), "preparation": deepcopy(hint)}})
        self.debug["탐사 준비 안내"] = deepcopy(hint)
        if inspected and hint.get("suggested_locations"):
            # 관찰한 준비 필요와 실제 상점 자료가 일치할 때만 장소를 알립니다.
            self._publish_observed_introduction(choice_id)

    def _confirmed_result_display(self, choice_id):
        """이번 엔진 로그·차이·영수증이 맞는 중요한 완료만 표시 자료로 만듭니다."""
        event = self.last_result or {}
        executed = event.get("executed_action_ids", [])
        delta = event.get("engine_delta") or {}
        if (event.get("confirmed") is not True or not choice_id or choice_id not in executed
                or delta.get("executed_action_ids") != executed or self.engine.s.pending
                or delta.get("room_before") != self.engine.s.room or delta.get("room_after") != self.engine.s.room):
            return None
        tail = self.engine.s.log[-len(executed):] if executed else []
        if ([row.get("choice") for row in tail] != executed
                or any(row.get("actor") not in (None, self.engine.hero.id) for row in tail)):
            return None
        definition = self.content.choices.get(choice_id, {})
        owner = self.npc_cards().get(definition.get("target_npc"), {})
        accepted = (definition.get("interaction") == "accept" and "check" not in definition
                    and choice_id in self.engine.s.done and owner and self._can_address(owner))
        lines, sources = [], []
        speaker = npc_name(owner) if accepted else ""
        if accepted:
            quest = self._request_quest(definition)
            lines.extend(["의뢰 수락: " + (quest.get("title") or definition["label"]),
                          "부탁한 사람: " + speaker + " · 수행할 사람: " + self.engine.hero.name])
            purpose = quest.get("summary") or definition.get("purpose")
            if purpose:
                lines.append("목표: " + purpose)
            grants = sum(row.get("gold_cp", 0) for row in definition.get("effects", [])
                         if type(row.get("gold_cp")) is int and row["gold_cp"] > 0)
            if grants and delta.get("gold_cp_change") == grants:
                lines.append("지급 완료: " + speaker + " → " + self.engine.hero.name + " · " + fmt_money(grants))
            sources.append({"kind": "confirmed_acceptance", "action_id": choice_id,
                            "issuer_id": owner["id"], "performer_id": self.engine.hero.id})
        service_owner = self._action_respondent(choice_id)
        rests = [effect["long_rest"] for effect in definition.get("effects", []) if isinstance(effect.get("long_rest"), dict)]
        rest_completed = any(row.get("kind") == "rest" for row in event.get("public_event_records", []))
        if (len(rests) == 1 and rest_completed and service_owner and self._can_address(service_owner)
                and self.engine.s.vars.get("last_long_rest_end") == self.engine.s.minutes):
            rate = rests[0].get("cost_cp_per_person")
            cost = rate * sum("dead" not in member.conditions for member in self.engine.s.party) if type(rate) is int else None
            if cost is not None and delta.get("gold_cp_change") == -cost:
                speaker = npc_name(service_owner)
                lines.extend(["서비스 이용 완료: " + definition["label"],
                              "제공한 사람: " + speaker + " · 이용한 사람: " + self.engine.hero.name,
                              "결제 완료: " + self.engine.hero.name + " → " + speaker + " · " + fmt_money(cost)])
                sources.append({"kind": "confirmed_service", "action_id": choice_id,
                                "provider_id": service_owner["id"], "paid_cp": cost})
        changes = {row["item_id"]: row.get("quantity_change") for row in delta.get("inventory_changes", [])}
        for receipt in event.get("transaction_records", []):
            index = receipt.get("source_log_index")
            action = receipt.get("action_id")
            if (receipt.get("confirmed") is not True or action not in executed or type(index) is not int
                    or not 0 <= index < len(self.engine.s.log) or self.engine.s.log[index].get("choice") != action
                    or self.engine.s.log[index].get("actor") not in (None, self.engine.hero.id)):
                continue
            verified = []
            for transfer in receipt.get("transfers", []):
                giver, receiver = transfer.get("from", {}), transfer.get("to", {})
                giver_card = self.content.cards.get(giver.get("card_id"), {})
                item, quantity = transfer.get("item_id"), transfer.get("quantity")
                if (transfer.get("transfer_completed") is not True or receiver.get("kind") != "player"
                        or receiver.get("id") != self.engine.hero.id or type(quantity) is not int or quantity <= 0
                        or changes.get(item) != quantity or self.engine.s.inventory.get(item, 0) != transfer.get("player_quantity")
                        or not giver_card or npc_name(giver_card) != giver.get("name") or not self._can_address(giver_card)):
                    continue
                verified.append(transfer)
                lines.append("물품 전달 완료: " + giver["name"] + " → " + self.engine.hero.name
                             + " · " + self.content.items.get(item, {}).get("name", item) + " " + str(quantity) + "개")
                speaker = speaker or giver["name"]
            if not verified:
                continue
            for payment in receipt.get("payments", []):
                amount = payment.get("gold_cp")
                if (payment.get("payment_completed") is True and type(amount) is int
                        and amount == delta.get("gold_cp_change") and payment.get("from", {}).get("id") == self.engine.hero.id):
                    lines.append("결제 완료: " + self.engine.hero.name + " → "
                                 + payment.get("to", {}).get("name", "거래 상대") + " · " + fmt_money(abs(amount)))
            handover = receipt.get("item_handover") or {}
            if (handover.get("confirmed") is True and handover.get("action_id") == action
                    and handover.get("item_id") in {row["item_id"] for row in verified}
                    and isinstance(handover.get("explanation"), str)):
                lines.append("물품 참고 정보: " + handover["explanation"])
            sources.append(deepcopy(receipt))
        summary = [line for line in lines if line.startswith(("의뢰 수락:", "물품 전달 완료:", "지급 완료:", "결제 완료:", "서비스 이용 완료:"))]
        text = ("의뢰 수락됨: " + (self._request_quest(definition).get("title") or definition["label"])) if accepted else "**실행 완료**\n\n" + "\n".join(summary)
        if accepted:
            # 수락과 함께 실행된 행동(물건 건네기 등)의 데이터 서술을 영수증 아래에 같이 보여 줍니다.
            says = [row["text"] for row in event.get("public_event_records", [])
                    if row.get("kind") == "say" and isinstance(row.get("text"), str)]
            text = "\n\n".join([text] + says)
        return {"text": text, "details": lines,
                "speaker": speaker, "sources": sources} if lines else None

    def _render_action_result(self, narratives, player_input, choice_id, movement_scene=False):
        """현재 행동을 표현하고 생성 실패 시 실제 공개된 확정 결과를 보존합니다."""
        if movement_scene:
            # 도착은 이미 엔진이 실행했습니다. 다시 이야기로 생성해 목적지를
            # 되돌리거나, 주변 NPC의 대사·플레이어의 다음 결정을 추가하지 않습니다.
            # 정식 첫 만남은 이 호출 뒤 _auto_meet_target의 기존 대화 경로가 담당합니다.
            place = self.current_place()
            people = self.visible_people()
            actor = self.engine.hero.name
            final = ord(actor[-1]) - ord("가") if actor else -1
            particle = "은" if 0 <= final < 11172 and final % 28 else "는"
            text = actor + particle + " " + place["name"] + "에 도착했다."
            # 새로 만들어 낸 장면과 이미 실행된 공개 관찰은 구분합니다.
            # 방의 관찰·on_enter 사건·첫 등장 안내를 버리면 버섯/물길/문 같은
            # 다음 행동의 근거가 사라집니다. 이번 엔진 사건과 현장 관찰만 보존하고,
            # 지식 카드 전문을 NPC가 방금 말한 대사로 바꾸지는 않습니다.
            observations, displayed_entry_says = [], {}
            observation = self.scene_context().get("observation", "")
            if observation:
                observations.append(observation)
            for row in (self.last_result or {}).get("public_event_records", []):
                raw_observation = row.get("text") if row.get("kind") == "say" else (row.get("data") or {}).get("arrival_hook") if row.get("kind") == "scene_cue" else None
                if isinstance(raw_observation, str) and raw_observation:
                    public = self._presentation_text(present_world_observation(self.engine, raw_observation,
                        source_kind="action", source_id=choice_id)).strip()
                    if public and public not in observations:
                        observations.append(public)
                    if row.get("kind") == "say" and public:
                        displayed_entry_says[raw_observation] = public
            if self.content.rooms[self.engine.s.room].get("scene") == 3:
                for row in narratives:
                    card = self.content.cards.get(row.get("source_card_id"), {})
                    public = row.get("public_text")
                    if (row.get("kind") != "card" or card.get("kind") in {"secret", "desc", "npc"}
                            or not isinstance(public, str) or not public.strip()):
                        continue
                    text_part = self._presentation_text(present_world_observation(self.engine, public,
                        source_kind="card", source_id=card["id"])).strip()
                    if text_part and text_part not in observations:
                        observations.append(text_part)
            if observations:
                text += "\n\n" + "\n\n".join(observations)
            # 직전 장소에서 함께 있던 사람(뒤따라오는 동행)은 도착할 때마다 다시 알리지 않습니다.
            before = set(self.engine.s.vars.get("people_here", []))
            self.engine.s.vars["people_here"] = [person["card_id"] for person in people]
            # 이번 턴에 합류 카드가 공개된 사람은 '이곳에 있다' 대신 그 카드의 등장 서술을 보여 줍니다.
            arrived = chapter_arrived_npcs(self.engine)
            fresh = {row.get("source_card_id"): row.get("public_text") for row in narratives if row.get("kind") == "card"}
            if people:
                for person in people:
                    if person["card_id"] in before:
                        continue
                    source = arrived.get(person["card_id"])
                    intro = fresh.get(source)
                    if isinstance(intro, str) and intro.strip():
                        text += "\n\n" + self._presentation_text(present_world_observation(self.engine, intro,
                            source_kind="card", source_id=source)).strip()
                        continue
                    if person["label"] not in "\n".join(observations):
                        text += "\n\n" + person["presence"]
            blocks = [{"kind": "narration", "speaker_id": None, "speaker": "", "text": text}]
            self.messages.append({"role": "assistant", "kind": "narration", "speaker": "",
                                  "content": text, "response_origin": "confirmed_movement"})
            # 이 장소에 도착한 화면 위치. '대화를 이어간다'가 이 장소에서 일어난 일만 보게 합니다.
            previous = (self.engine.s.vars.get("arrival") or {}).get("room")
            self.engine.s.vars["arrival"] = {"room": self.engine.s.room, "index": len(self.messages) - 1, "from": previous}
            # 내쫓은 인물의 대화 거부는 플레이어가 이동할 때마다 한 칸씩 풀립니다.
            for record in self.engine.s.vars.get("npcs", {}).values():
                if record.get("refusing"):
                    record["refusing"] -= 1
            record_displayed_room_entry_observations(self.engine,
                (self.last_result or {}).get("public_event_records", []), choice_id=choice_id,
                displayed_says=displayed_entry_says, message_index=len(self.messages) - 1, displayed_text=text)
            payload = {"player_input": player_input, "npc_name": "", "movement_scene": True,
                "engine_result": deepcopy(self.last_result), "public_narratives": deepcopy(narratives),
                "scene_context": self.scene_context(), "confirmed_observations": observations,
                "player_snapshot": player_snapshot(self.engine)}
            result = {"text": text, "blocks": blocks, "model_generated": False,
                      "response_origin": "confirmed_movement", "stage_metrics": []}
            self.last_generation_seconds = 0.0
            self.debug["이동 결과"] = {"현재 장소": place, "실제 주변 인물": people, "본문 모델 요청": 0}
            self.last_status = place["name"] + "에 도착했습니다."
            self._record_turn_diagnostics("action", player_input, payload, result, time.perf_counter(), blocks=blocks)
            return {"generated": False, "error": None, "narrative_count": len(narratives)}
        catalogue = next((row for row in TRANSACTION_BINDINGS.get("shops", [])
            if row.get("menu_action_id") == choice_id and row.get("menu_card_id") in self.engine.s.shown
            and self._person_present(self.content.cards.get(row.get("seller_card_id"), {}))), None)
        if catalogue:
            rows = self.catalogue_rows()
            requested_items = getattr(self, "_catalogue_requested_items", None)
            if requested_items:
                rows = [row for row in rows if row["item_id"] in requested_items]
            seller_reply = None
            seller = self.content.cards.get(catalogue["seller_card_id"], {})
            if (catalogue["menu_card_id"] in (self.last_result or {}).get("revealed_card_ids", [])
                    and seller and self._can_address(seller)):
                seller_reply = {"kind": "speech", "speaker_id": seller["id"], "speaker": npc_name(seller),
                                "text": "필요한 물건을 골라보시오."}
                self.messages.append({"role": "assistant", "kind": "speech", "speaker_id": seller["id"],
                    "speaker": npc_name(seller), "content": seller_reply["text"],
                    "response_origin": "controller_shop_response"})
            lines = ["**판매 목록 · " + self.current_place()["name"] + "**"]
            for row in rows:
                stock = "제한 없음" if row["stock"] is None else str(row["stock"]) + "개"
                lines.append(row["name"] + " · " + fmt_money(row["price_cp"]) + " · 재고 " + stock)
            lines.append("상품과 수량을 골라 구매를 선언하세요. 목록 확인은 구매가 아닙니다.")
            self._controller_message("\n\n".join(lines), origin="controller_catalogue",
                payload={"catalogue": rows, "seller_response": seller_reply}, event=deepcopy(self.last_result))
            return {"generated": False, "error": None, "narrative_count": len(narratives)}
        completion = self._confirmed_result_display(choice_id)
        if completion:
            # 확정 지급·수락을 NPC에게 다시 설명시키지 않습니다. 이 화면은
            # 영수증/게임 상태 표시이며 실제 대화 이력에는 NPC 발언으로 넣지 않습니다.
            event_id = (self.last_result or {}).get("event_id")
            displayed = self.engine.s.vars.setdefault("controller_result_events", [])
            if event_id in displayed:
                return {"generated": False, "error": None, "narrative_count": len(narratives)}
            text = completion["text"]
            if not getattr(self, "_collecting_purchase_receipts", False):
                self.messages.append({"role": "assistant", "speaker": "", "kind": "narration", "content": text,
                                      "response_origin": "controller_confirmed_result"})
            displayed.append(event_id)
            introduction = "" if getattr(self, "_collecting_purchase_receipts", False) else self._publish_next_introduction(completion["speaker"])
            blocks = [{"kind": "narration", "speaker_id": None, "text": text}]
            if introduction:
                shown = self.messages[-1]
                blocks.append({"kind": shown.get("kind", "narration"), "speaker_id": shown.get("speaker_id"), "text": introduction})
            result = {"text": "\n\n".join(row["text"] for row in blocks), "blocks": blocks,
                "response_origin": "controller_confirmed_result", "model_generated": False, "stage_metrics": []}
            payload = {"npc_name": "", "engine_result": deepcopy(self.last_result),
                       "confirmed_records": completion["sources"], "receipt_details": completion["details"]}
            self._record_turn_diagnostics("action", player_input, payload, result, time.perf_counter(), blocks=blocks)
            self.last_generation_seconds = 0.0
            self.last_status = "확정된 실행 결과와 다음 안내를 표시했습니다."
            return {"generated": False, "error": None, "narrative_count": len(narratives)}
        npc = ""
        current = self.npc_cards().get(self.npc, {})
        handovers = (self.last_result or {}).get("item_handovers", [])
        allowed_cards = {current.get("id")} | {identifier for row in handovers
            if row.get("source_npc") == self.npc for identifier in row.get("knowledge_card_ids", [])}
        if (current and not movement_scene and self._person_present(current)
                and self.engine.npc_can_talk(current["id"])
                and (self.last_result or {}).get("witness_npc") == self.npc
                and all(row["kind"] in {"say", "interaction"} or row["kind"] == "card"
                        and row.get("knowledge_only") is True
                        and row.get("source_card_id") in allowed_cards for row in narratives)):
            definition = self.content.choices.get(choice_id, {})
            source = json.dumps(definition.get("source", {}), ensure_ascii=False)
            if (definition.get("target_npc") == self.npc or choice_id == "talk:" + current["id"]
                    or current["id"] in {row.get("source_card_id") for row in narratives}
                    or current["id"] in source or any(row.get("source_npc") == self.npc for row in handovers)):
                npc = self.npc
        replies = (self.last_result or {}).get("reply_speakers", [])
        if len(replies) == 1:
            npc = replies[0]["name"]
            current = self.npc_cards().get(npc, {})
        actor_context = {"name": npc, "card_id": current["id"]} if npc else {}
        definition = self.content.choices.get(choice_id, {})
        player_role = {"kind": "player", "name": self.engine.hero.name}
        participant_roles = {"performer": player_role}
        if npc:
            participant_roles["respondent"] = {"kind": "npc", "name": npc}
        if definition.get("interaction") == "accept" and definition.get("target_npc"):
            participant_roles.update(request_issuer={"kind": "npc", "name": definition["target_npc"]},
                                     request_acceptor=deepcopy(player_role))
        payload = {"player_input": player_input, "npc_name": npc, "actor_context": actor_context,
                    "allowed_speakers": self.allowed_speakers(),
                    "dialogue_state": self.dialogue_state(npc, "action"),
                   "response_mode": "npc_dialogue" if npc else "scene_dialogue",
                    "interaction_context": self.interaction_context(npc),
                    "action_kind": ("recontact" if isinstance(choice_id, str) and choice_id.startswith("talk:")
                                    else definition.get("interaction") or definition.get("operation")),
                    "participant_roles": participant_roles,
                    "movement_scene": movement_scene,
                   "public_narratives": deepcopy(narratives), "engine_result": deepcopy(self.last_result),
                    "item_handovers": deepcopy(handovers),
                    "executed_action_ids": deepcopy((self.last_result or {}).get("executed_action_ids", [])),
                    "action_subject": {"kind": "player", "name": self.engine.hero.name},
                    "engine_delta": deepcopy((self.last_result or {}).get("engine_delta")),
                   "player_snapshot": player_snapshot(self.engine), "scene_context": self.scene_context(),
                   "dialogue_affordances": self.dialogue_affordances(),
                   "progression_options": self.progression_options(),
                    # 현재 화자의 실제 발화만 넘기며 카드 열람 기록을 대사 이력으로 바꾸지 않습니다.
                    "recent_conversation": deepcopy(self.histories.get(npc, [])),
                    "place_events": self.lately() if isinstance(choice_id, str) and choice_id.startswith("talk:") else []}
        # 실제 판정·조사·전달이 끝난 턴은 인사를 들었는지와 별개로 결과 턴입니다.
        # 첫 대사 이력이 없다는 이유로 확정된 침묵을 새 인사로 덮지 않습니다.
        if definition and definition.get("interaction") != "talk":
            payload["dialogue_state"]["phase"] = "action_result"
        payload.update(self._conversation_context_fields(npc))
        payload["story_progression"] = self.progression_context()
        payload["reference_required"] = bool(payload["story_progression"]["reference_required"])
        payload["confirmed_offer"] = self._confirmed_offer(npc)
        payload["revealed_card_ids"] = deepcopy((self.last_result or {}).get("revealed_card_ids", []))
        # 화면에 아직 공개하지 않은 이름을 모델의 장면 묘사로 먼저 노출하지 않습니다.
        # 원본 RAG, 감사 기록, 영수증, 엔진 상태와 식별자는 그대로 유지합니다.
        for row in payload["public_narratives"]:
            if isinstance(row.get("text"), str):
                row["text"] = self._presentation_text(row["text"])
        event_copy = payload["engine_result"] or {}
        event_copy["public_events"] = [self._presentation_text(text)
                                       for text in event_copy.get("public_events", [])]
        for row in event_copy.get("public_event_records", []):
            if isinstance(row.get("text"), str):
                row["text"] = self._presentation_text(row["text"])
        result = None
        called = False
        started = time.perf_counter()
        try:
            # 이미 공개된 확정 관찰은 동일한 답변 검사기로 표시할 수 있는지 먼저
            # 확인합니다. NPC의 새 대사·노래처럼 생성할 내용이 있으면 None입니다.
            # 이 조회는 엔진 실행·검색·모델 호출·UI 스트림을 일으키지 않습니다.
            prepare = self.api.get("prepare_confirmed_interaction") if self.api else None
            result = prepare(deepcopy(payload)) if callable(prepare) else None
            if result is None:
                get_handoff = self.api.get("get_handoff") if self.api else None
                if not callable(get_handoff):
                    raise RuntimeError("행동 반응에도 팀 입력 JSON 연결이 필요합니다.")
                payload["input_handoff"] = deepcopy(get_handoff(player_input, self.rag_state(),
                    npc_name=npc, history=payload["recent_conversation"]))
                payload["input_handoff"] = project_scenario_handoff(payload["input_handoff"], self.engine)
                generate = self.api.get("generate_action_result") if self.api else None
                if not callable(generate):
                    raise RuntimeError("행동 결과 출력 모델이 준비되지 않았습니다.")
                called = True
                self.action_generation_calls += 1
                result = generate(deepcopy(payload))
            if not isinstance(result, dict) or not isinstance(result.get("text"), str) or not result["text"].strip():
                raise ValueError("행동 결과의 표시할 문장이 비었습니다.")
            blocks = self._append_model_response(result, npc)
            if (npc == "세라" and payload["dialogue_state"]["phase"] == "first_contact"
                    and str(result.get("response_origin", "")).startswith("prepared_opening")
                    and any(row.get("speaker_id") == current.get("id") for row in blocks)):
                # 원본에 묶인 첫 인사는 이미 실제 수색 부탁을 말한 경우입니다.
                definition = next((row for row in self._request_candidates(npc) if row["id"] == "sq_accept_help"), None)
                if definition:
                    self.engine.s.vars.setdefault("request_disclosures", {}).setdefault(definition["id"], self._request_record(definition))
            history = self.histories.setdefault(npc, [])
            if not history or history[-1].get("role") != "user" or history[-1].get("content") != player_input:
                history.append({"role": "user", "content": player_input, "input_kind": "action",
                                "speaker_id": self.engine.hero.id, "speaker": self.engine.hero.name, **self.here()})
            history.append({"role": "assistant", "content": "\n\n".join(row["text"] for row in blocks),
                            "conversation_milestone": result.get("conversation_milestone", False),
                            "blocks": deepcopy(blocks), "speaker_id": blocks[0]["speaker_id"] if len(blocks) == 1 else None,
                            "speaker": blocks[0]["speaker"] if len(blocks) == 1 else "", **self.here()})
            self.last_generation_seconds = float(result.get("generation_seconds", 0))
            self.debug["행동 결과 생성"] = {"전달 자료": payload, "출력 결과": deepcopy(result),
                "완료된 본문 모델 요청": len(result.get("stage_metrics", [])),
                "누적 행동 출력 요청": self.action_generation_calls,
                "전체 시간(초)": round(time.perf_counter() - started, 3)}
            self.last_status = (f"행동을 반영했습니다. 이야기 생성 {self.last_generation_seconds:.2f}초."
                                if called else "확정된 관찰 결과를 표시했습니다.")
            self._record_turn_diagnostics("action", player_input, payload, result, started, blocks=blocks,
                                          history=payload.get("recent_conversation"))
            return {"generated": called, "error": None, "narrative_count": len(narratives)}
        except Exception as error:
            if self.api and isinstance(error, self.api.get("OutputStreamCancelled", ())):
                self._record_turn_diagnostics("action", player_input, payload, result, started, error=error,
                                              history=payload.get("recent_conversation"))
                raise
            self.debug["행동 결과 생성"] = {"전달 자료": payload, "출력 결과": deepcopy(result),
                "생성 오류": repr(error), "guard_report": deepcopy(getattr(error, "guard_report", None)),
                "raw_response": getattr(error, "raw_response", None),
                "완료된 본문 모델 요청": len(getattr(error, "stage_metrics", [])),
                "누적 행동 출력 요청": self.action_generation_calls,
                "전체 시간(초)": round(time.perf_counter() - started, 3)}
            # 표현 실패로 이미 끝난 판정·구매를 반복하지 않습니다. 이번 사건의
            # say와 실제 공개된 카드 부분만 보존하며 GM 비밀·미공개 부분은 쓰지 않습니다.
            action_label = self.content.choices.get(choice_id, {}).get("label") or player_input.strip("*")
            facts = ["행동 반영: " + action_label, "현재 장소: " + self._room_label(self.engine.s.room)]
            event_id = (self.last_result or {}).get("event_id")
            already_displayed = next((row for row in self.messages if row.get("event_id") == event_id
                and row.get("response_origin") == "confirmed_action_summary"), None)
            if already_displayed:
                return {"generated": False, "error": repr(error), "narrative_count": len(narratives)}
            displayed_cards = {}
            for row in narratives:
                if row.get("kind") in {"say", "end"}:
                    public = row.get("text")
                elif row.get("kind") == "card":
                    card = self.content.cards.get(row.get("source_card_id"), {})
                    public = row.get("public_text") if (card.get("kind") != "secret"
                        and card.get("player_text")
                        and self.engine.hero.id in self.engine.s.shown.get(card.get("id"), [])) else None
                else:
                    public = None
                if isinstance(public, str) and public.strip():
                    text = self._presentation_text(present_world_observation(self.engine, public,
                        source_kind="card" if row.get("kind") == "card" else "action",
                        source_id=row.get("source_card_id") or choice_id)).strip()
                    if text and text not in facts:
                        facts.append(text)
                    if text and row.get("kind") == "card":
                        displayed_cards[row["source_card_id"]] = text
            delta = (self.last_result or {}).get("engine_delta") or {}
            if delta.get("gold_cp_change"):
                facts.append("현재 소지금: " + fmt_money(self.engine.s.gold_cp))
            if delta.get("hp_change"):
                facts.append(f"현재 HP: {self.engine.hero.hp}/{self.engine.hero.max_hp}")
            self.messages.append({"role": "assistant", "speaker": "", "kind": "narration",
                "content": "\n\n".join(facts), "response_origin": "confirmed_action_summary", "event_id": event_id})
            # 같은 카드의 전달 대기를 남겨 다음 대화에서 중복 표시하지 않습니다.
            displayed = []
            for obligation in self.disclosure_obligations:
                card_text = displayed_cards.get(obligation.get("source_card_id"))
                if (obligation.get("status") == "pending" and card_text
                        and obligation["id"].startswith(str(event_id) + ":disclosure:")):
                    displayed.append({"id": obligation["id"], "source_card_id": obligation["source_card_id"],
                                      "text": card_text})
            self._acknowledge_displayed_disclosures({"displayed_disclosures": displayed}, [], len(self.messages) - 1)
            fallback_result = {**(result if isinstance(result, dict) else {}), "text": "\n\n".join(facts),
                               "response_origin": "confirmed_action_summary"}
            self._record_turn_diagnostics("action", player_input, payload, fallback_result, started, error=error,
                blocks=[{"kind": "narration", "speaker_id": None, "text": "\n\n".join(facts)}],
                history=payload.get("recent_conversation"))
            self.last_status = "행동 결과를 요약해 표시했습니다. 자세한 이야기 생성은 실패했지만 다음 선택을 할 수 있습니다."
            return {"generated": False, "error": repr(error), "narrative_count": len(narratives)}

    def rag_state(self):
        s, h = self.engine.s, self.engine.hero
        variables = deepcopy(s.vars)
        variables.pop(ROOM_ENTRY_OBSERVATIONS_KEY, None)
        return {"scene": s.scene, "cls": h.cls, "flags": sorted(s.flags), "visited": sorted(s.visited),
                # 팀 시나리오 v5는 room으로 현재 방을 필터링합니다. 화면의 가상 대장간·
                # 여관 ID가 아닌 원본 엔진 방 ID를 전달하고 기존 current_room도 유지합니다.
                "room": s.room, "current_room": s.room, "inventory": dict(s.inventory), "gold_cp": s.gold_cp,
                "money": fmt_money(s.gold_cp), "vars": variables,
                "hero": {"name": h.name, "hp": h.hp, "max_hp": h.max_hp, "ac": self.engine.armor_class(h),
                         "level": h.level, "conditions": list(h.conditions), "abilities": dict(h.abilities),
                         "proficiency_bonus": h.proficiency_bonus, "resources": deepcopy(h.resources),
                         "hit_dice": {"remaining": h.hd_left, "max": h.hd_max, "die": h.hit_die}},
                "rule_search_mode": self.rule_mode,
                "combat": {"encounter": s.combat["enc"], "round": s.combat["round"],
                           "turn": deepcopy(s.combat.get("turn", {}))} if s.combat else None}

    def talk_to(self, name):
        self.cancel_recommendations()
        if not name:
            self.npc = ""
            self.scene_focus_explicit = True
            self.last_status = "장면을 대상으로 이야기합니다."
            self.refresh_suggestions()
            return
        cards = self.npc_cards()
        name = next((actual for actual, card in cards.items()
                     if name in {card["id"], self._person_label(card)} and card["room"] == self.engine.s.room), name)
        if (name not in cards or not self._person_present(cards[name]) or not self._story_person_allowed(cards[name])
                or not self.engine.eligible(cards[name]["id"]) or not self.engine.npc_can_talk(cards[name]["id"])):
            raise ValueError("현재 장소에서 만날 수 없는 인물입니다.")
        if self.engine.developer:
            self.engine.s.vars["developer_used"] = True
            self.audit.append({"kind": "developer", "text": "개발자 모드에서 인물을 만났습니다.",
                               "data": {"card_id": cards[name]["id"]}})
        self.npc = name
        self.scene_focus_explicit = False
        self._notice_person(name)
        # 합류 카드로 이미 만난 인물은 초기 마을 프로필을 다시 공개하지 않습니다.
        events = ([] if cards[name]["id"] in chapter_arrived_npcs(self.engine)
                  else self.engine._show(cards[name]["id"]))
        self._record(events, choice_id="talk:" + cards[name]["id"],
                     player_input=name + "에게 말을 건다")
        self.last_status = f"대화 상대: {name}. 기존 대화 이력을 유지합니다."
        self.refresh_suggestions()

    def shown(self):
        """화면에 보일 선택지입니다. 일반 플레이는 단서로 열린 조사 행동만, 개발자 모드는 전부 보입니다."""
        views = self.choices()
        if not self.engine.developer:
            # 인물과 묶인 행동(대화 카드의 action_ids, interaction 표시)은 그 인물 조건으로 이미 걸러집니다.
            talkers = {identifier for card in self.content.cards.values()
                       for identifier in (card.get("dialogue") or {}).get("action_ids", [])}
            opened = set(self.engine.s.vars.get("revealed_actions", []))
            # 우물가 하강 방법(descend:)은 원래 행동 ws_descend가 보일 때만 보인다
            key = lambda view: "ws_descend" if view.id.startswith("descend:") else view.id
            # 사람을 상대하는 행동(질문·부탁 등)은 대화 목록에 있어도 그 사람과 말을 튼 뒤에 열린다 (_notice_person)
            person = lambda view: bool(self._people(self.content.choices[key(view)]))
            views = [view for view in views if key(view) not in self.content.choices
                     or self.content.choices[key(view)].get("interaction") or key(view) in opened
                     or ((key(view) in talkers or self.carried(self.content.choices[key(view)].get("requires")))
                         and not person(view))]
            # 'OO를 찾아간다'(이동+말 걸기)는 같은 장소로 가는 이동이 보이면 겹치므로 뺀다
            moves = {view.id[5:] for view in views if view.id.startswith("move:")}
            views = [view for view in views if not (view.id.startswith("meet:")
                     and self.content.cards.get(view.id[5:], {}).get("room") in moves)]
        if not (self.pending or self.engine.s.pending or self.engine.s.combat or self.engine.s.ended):
            views.append(ChoiceView("look:surroundings", "주변을 둘러본다", [], ""))
        return views

    def here(self):
        """대화 기록에 붙일 지금 장소·장면입니다. '대화를 이어간다'가 이 장소의 직전 이야기만 고르는 데 씁니다."""
        return {"room": self.engine.s.room, "scene": self.engine.s.scene}

    def lately(self, limit=4):
        """이 장소에 도착한 뒤 화면에 나온 서술·대사 중 최근 몇 개입니다. 도착 기록이 다른 장소면 비웁니다."""
        arrival = self.engine.s.vars.get("arrival") or {}
        if arrival.get("room") != self.engine.s.room:
            return []
        rows = []
        for row in self.messages[arrival.get("index", len(self.messages)):]:
            text = row.get("content") if row.get("role") == "assistant" else None
            if isinstance(text, str) and text.strip():
                rows.append({"speaker": row.get("speaker") or "GM", "text": self._presentation_text(text)[:300],
                             "kind": row.get("kind") or "narration",
                             "response_origin": row.get("response_origin") or "displayed_message",
                             "semantic_verified": False})
        return rows[-limit:]

    def asked(self, choice_id):
        """이번 클릭이나 이번 입력이 이 행동을 고른 경우에만 그 문장을 상대에게 한 말로 씁니다.
        오류로 끝난 이전 입력이 마지막에 남아 있어도 대화에 끼워 넣지 않습니다."""
        last = self.messages[-1] if self.messages and self.messages[-1].get("role") == "user" else {}
        text = last.get("content", "")
        if last.get("action_id") == choice_id or (text and text == getattr(self, "_routed", None)):
            return text
        return ""

    def carried(self, rule):
        """행동 조건에 지금 가진 물건이 들어 있는지 봅니다. 손에 든 물건 자체를 단서로 칩니다."""
        if isinstance(rule, dict):
            if isinstance(rule.get("item"), str) and self.engine.s.has_item(rule["item"]):
                return True
            return any(self.carried(value) for key, value in rule.items() if key != "not")
        if isinstance(rule, list):
            return any(self.carried(value) for value in rule)
        return False

    def reveal(self, identifiers):
        """단서로 알게 된 조사 행동을 열린 기록에 더합니다. 저장 파일에도 함께 남습니다."""
        record = self.engine.s.vars.setdefault("revealed_actions", [])
        for identifier in identifiers:
            if identifier in self.content.choices and identifier not in record:
                record.append(identifier)

    def _people(self, row):
        """행동이 걸린 인물 이름들: 인물 카드의 대화 행동 목록, 조건의 {"shown": 인물 카드}, target_npc. 없으면 빈 집합 = 물건·장소 조사."""
        found = {name for name, card in self.npc_cards().items()
                 if row["id"] in (card.get("dialogue") or {}).get("action_ids", [])}
        stack = [row.get("requires")]
        while stack:
            cond = stack.pop()
            if isinstance(cond, list):
                stack.extend(cond)
            elif isinstance(cond, dict):
                shown = cond.get("shown")
                card = self.content.cards.get(shown, {}) if shown else {}
                if card.get("kind") == "npc" and npc_name(card):
                    found.add(npc_name(card))
                stack.extend(value for key, value in cond.items() if key != "not")
        target = row.get("target_npc")
        if target:
            found.add(target)
        return found

    def _noticed(self, row):
        """조사 행동을 저절로 알아챘는지. 눈치 기술(감지·통찰·조사) 판정이면 일행 최고 수동 점수가 DC 이상일 때만."""
        check = row.get("check")
        if not check:
            return True
        options = check.get("options") or [check]
        if not all(option.get("skill") in NOTICE_SKILLS for option in options):
            return True                              # 설득·운동처럼 일부러 하는 행동은 가리지 않는다
        members = [member for member in self.engine.s.party if not member.down] or [self.engine.hero]
        best = max(self.engine.check_mod(member, self.engine.best_option(member, check))[0] for member in members)
        return 10 + best >= check["dc"]

    def _notice_person(self, name):
        """그 인물과 이야기하면, 이 장소에서 그 사람을 상대하는 행동 중 눈치로 알아챈 것을 엽니다."""
        self.reveal(row["id"] for row in self.content.choices_in_room(self.engine.s.room)
                    if name in self._people(row) and self._noticed(row))

    def surroundings(self, message):
        """현재 장소를 둘러보고, 이 장소의 물건·장소 조사 행동 중 눈치로 알아챈 것을 엽니다.
        사람을 살피는 행동은 그 사람과 이야기할 때 열립니다 (_notice_person)."""
        self.reveal(row["id"] for row in self.content.choices_in_room(self.engine.s.room)
                    if not self._people(row) and self._noticed(row))
        context = self.scene_context()
        texts = [context["observation"], self.scene_opportunities()]
        reference = "\n\n".join(value for value in texts if isinstance(value, str) and value.strip())
        if reference:
            # 관찰 자료도 같은 행동 결과 출력 경로에서 이번 차례에 한 번만 표현합니다.
            self._record([Event("scene_cue", reference)], player_input=message)
        else:
            self.last_status = "현재 장소에서 새로 표현할 공개 관찰 자료가 없습니다."
        self.refresh_suggestions()

    def choices(self):
        views = [row for row in self.engine.available_choices() if self._story_choice_allowed(row.id)]
        if self.engine.s.combat or self.engine.s.pending or self.engine.s.ended:
            return views
        ids = {view.id for view in views}
        for definition in self._request_candidates():
            if definition["id"] not in self.engine.s.vars.get("request_disclosures", {}) and definition["id"] not in self.engine.s.done:
                identifier = "offer:" + definition["id"]
                views.append(ChoiceView(identifier, "부탁의 내용을 듣는다", [], ""))
                ids.add(identifier)
        if self.engine.s.room == "village_market":
            for place, info in MARKET_SPACES.items():
                if place != self.current_place()["id"] and self._place_allowed(place):
                    views.append(ChoiceView("travel:" + place, info["name"] + "으로 이동한다", [], ""))
        # 최초 만남의 일회성 선택지가 끝나도 같은 장소의 인물에게 다시 말을 걸 수 있습니다.
        arrived = chapter_arrived_npcs(self.engine)
        # 지금 대화 상대는 빼고 만든다 (누르면 인사부터 다시 함. 대화는 채팅으로 이어 가면 된다)
        for name, card in self.npc_cards().items():
            approach = self._approach(card)
            if (name != self.npc and self._person_present(card) and (card["id"] in self.engine.s.shown or card["id"] in arrived)
                    and self.engine.eligible(card["id"]) and self.engine.npc_can_talk(card["id"])
                    and approach not in ids):
                exchanged = any(row.get("role") == "assistant" and row.get("conversation_milestone") is True
                                for row in self.histories.get(name, []))
                label = josa(name, "와") + " 대화를 이어간다" if exchanged else name + "에게 말을 건다"
                views.append(ChoiceView("talk:" + card["id"], label, [self.engine.hero.id], self.engine.hero.id))
        _, paths = self._public_paths()
        # 다음으로 안내된 인물은 원본 장면 행동과 동일한 실제 이동·만남으로 연결합니다.
        progress = self.progression_context()
        target = self.npc_cards().get(progress["next_npc"], {})
        next_meet = "meet:" + target.get("id", "")
        if (target and target["room"] in paths and target["id"] in self._known_npcs()
                and self._story_person_allowed(target) and self.engine.npc_can_talk(target["id"])
                and not self._person_present(target) and next_meet not in ids):
            views.append(ChoiceView(next_meet, josa(npc_name(target), "을") + " 찾아간다", [], ""))
            ids.add(next_meet)
        for row in self.content.rooms[self.engine.s.room].get("suggestions", []):
            identifier = row.get("action_id", "")
            card = self.content.cards.get(identifier[5:], {}) if identifier.startswith("meet:") else {}
            if (npc_name(card) and card["id"] in self._known_npcs()
                    and card["room"] in paths and self.engine.cond(row.get("requires"))
                    and self.engine.npc_can_talk(card["id"]) and identifier not in ids):
                views.append(ChoiceView(identifier, row.get("label", josa(npc_name(card), "을") + " 찾아간다"), [], ""))
                ids.add(identifier)
        if not self.engine.developer:
            public = []
            for view in views:
                definition = self.content.choices.get(view.id, {})
                target = definition.get("target_npc")
                card = self.npc_cards().get(target, {})
                if (card and card["id"] not in self._known_npcs()
                        and view.id != self._approach(card)):
                    continue
                approach = next((card for card in self.npc_cards().values()
                    if view.id == self._approach(card) and (card["id"] not in self._known_npcs()
                        or card["id"] not in self.engine.s.shown and self._stranger(card) != self._person_label(card))), None)
                label = (self._stranger(approach) + "에게 말을 건다" if approach else
                         "이동: " + self._room_label(view.id[5:]) if view.id.startswith("move:") else self._public_text(view.label, executable_label=True))
                if label is not None:
                    copied = deepcopy(view)
                    copied.label = label
                    public.append(copied)
            views = public
        result = [deepcopy(view) for view in views if self._story_choice_allowed(view.id)]
        for view in result:
            view.label = world_action_label(view.id, view.label)
        return self._descent_choices(result)

    def _descend(self, method_id):
        """선택지로 고른 하강 방법을 실행합니다: 우물 안으로 들어간 뒤 그 방법의 원본 행동(밧줄 고정·맨손 하강)을 이어서.

        판정이 있는 방법은 확인 글 없이 굴림 대기로 두고, 웹 서버가 누른 즉시 굴립니다 (일반 판정 선택지와 같음)."""
        method = next((row for row in build_descent_plan(self).get("methods", []) if row["id"] == method_id), None)
        if not method or not method["satisfied"]:
            raise ValueError("선택한 방법의 현재 조건을 충족하지 않습니다. 준비물과 방법을 다시 확인하세요.")
        self.action_plan = None
        self._committing_action_plan = True
        try:
            for action in method["action_ids"]:
                if action not in {row.id for row in self.choices()} or self.engine.s.pending or self.engine.s.combat:
                    raise ValueError("상황이 바뀌어 실행을 멈췄습니다. 현재 장소와 조건을 확인하세요.")
                self.propose(action, direct=True)
                if self.pending or self.engine.s.pending:
                    break
        finally:
            self._committing_action_plan = False

    def _descent_choices(self, views):
        """우물가의 '내려갈 방법을 정한다' 하나를, 지금 바로 할 수 있는 하강 방법 선택지로 바꿉니다.

        밧줄+쐐기(또는 등반 장비)가 있으면 안전한 밧줄 하강이 먼저, 맨손 하강은 판정·추락 위험을 함께 보여 줍니다.
        방법·조건·판정은 build_descent_plan(원본 장면 2 행동)을 그대로 씁니다."""
        if self.engine.s.room != "well_side" or not any(view.id == "ws_descend" for view in views):
            return views
        if getattr(self, "_committing_action_plan", False):      # 고른 방법을 실행하는 중에는 원래 행동(ws_descend)이 필요
            return views
        ready = [row for row in build_descent_plan(self).get("methods", []) if row["satisfied"]]
        if not ready:
            return views
        ready.sort(key=lambda row: row["risk"] != "none")          # 안전한 방법 먼저
        hero = self.engine.hero
        rows = []
        for view in views:
            if view.id != "ws_descend":
                rows.append(view)
                continue
            for method in ready:
                check = method.get("check")
                text, label = "", method["label"]
                if check:
                    mod, name = self.engine.check_mod(hero, self.engine.best_option(hero, check))
                    text = f"{name} DC {check['dc']}, {hero.name} {mod:+d}"
                    label += " (실패하면 추락)"
                rows.append(ChoiceView("descend:" + method["id"], label, [], "", text))
        return rows

    def _needs_roll(self, choice_id):
        ch = self.content.choices.get(choice_id, {})
        return bool(ch.get("check")) or choice_id.startswith(("cmb:attack:", "cmb:cast:", "cmb:holy:", "cmb:escape", "cmb:unarmed:", "cmb:subdue:"))

    def propose(self, choice_id, direct=False):
        if choice_id == "look:surroundings" and not self._travel_blocked():
            self.surroundings("주변을 둘러본다")
            return
        available = {c.id: c for c in self.choices()}
        if choice_id not in available:
            raise ValueError("현재 실행할 수 없는 행동입니다.")
        item = self.content.items.get(choice_id[4:]) if choice_id.startswith("buy:") else None
        if item and self.engine.s.gold_cp < item["price_cp"]:
            # 돈 부족 표시로 남긴 상품은 확인·시간 경과 없이 이유만 알립니다.
            raise ValueError(f"돈이 모자라 {item['name']}을(를) 살 수 없습니다. "
                             f"(가격 {fmt_money(item['price_cp'])}, 가진 돈 {fmt_money(self.engine.s.gold_cp)})")
        # 숨은 행동도 플레이어가 직접 하면 그때부터 열린 것으로 봅니다.
        self.reveal([choice_id])
        if self.engine.s.room == "well_side" and not getattr(self, "_committing_action_plan", False):
            entries = [row for row in self.content.choices_in_room("well_side") if row.get("operation") == "enter"]
            destinations = {effect["enter"] for row in entries for effect in row.get("effects", []) if "enter" in effect}
            if choice_id in {row["id"] for row in entries} or choice_id in {"move:" + room for room in destinations}:
                self.plan_action("우물 아래로 내려갈 방법을 확인한다")
                return
        if choice_id.startswith("descend:"):                      # 우물가에서 고른 하강 방법을 바로 실행
            self._descend(choice_id[len("descend:"):])
            return
        if choice_id.startswith("offer:"):
            self.present_request(choice_id[6:])
            return
        if choice_id.startswith("travel:"):
            self.travel_to(choice_id[7:])
            return
        if self.engine.developer:
            self.engine.s.vars["developer_used"] = True
            self.audit.append({"kind": "developer", "text": "개발자 모드에서 행동을 실행했습니다.",
                               "data": {"action_id": choice_id}})
        if choice_id.startswith("meet:"):
            self.visit_npc(choice_id[5:])
            return
        self.pending = {"type": "choice", "choice": choice_id, "label": available[choice_id].label,
                        "revision": self.revision, "roll": self._needs_roll(choice_id),
                        "actor_id": available[choice_id].recommended or self.engine.hero.id,
                        "check_text": available[choice_id].check_text,
                        "request": self.asked(choice_id)}
        methods = self.pending_check_options()
        if methods:
            self.pending["method_index"] = next(row["index"] for row in methods if row["recommended"])
        if direct and not self.pending["roll"]:
            self.resolve_pending()
        else:
            text = available[choice_id].check_text or "선택한 행동을 실행합니다."
            self.messages.append({"role": "assistant", "content": f"**행동 확인** · {available[choice_id].label}\n{text}\n아래 버튼으로 실행하거나 ‘실행’이라고 입력하세요."})
            self.last_status = "행동을 확인한 뒤 실행할 수 있습니다."
            self._capture_developer_checkpoint("판정 대기 · " + available[choice_id].label)

    def pending_check_options(self):
        """현재 가능한 판정의 원본 수단과 자기 수정치만 보여 줍니다."""
        pending = self.pending
        if not pending or pending.get("type") != "choice":
            return []
        if pending.get("revision") != self.revision:
            raise ValueError("게임 상태가 바뀌었습니다. 판정을 다시 선택하세요.")
        available = {row.id: row for row in self.choices()}
        view = available.get(pending["choice"])
        if view is None:
            raise ValueError("현재 실행할 수 없는 판정입니다.")
        check = self.content.choices.get(pending["choice"], {}).get("check")
        if not check:
            return []
        actor_id = pending.get("actor_id", self.engine.hero.id)
        if actor_id not in view.actors:
            raise ValueError("이 캐릭터는 현재 판정에 참여할 수 없습니다.")
        rows = self.engine.check_options(self.engine.s.member(actor_id), check)
        best = max(rows, key=lambda row: row["modifier"])["index"]
        selected = pending.get("method_index", best)
        self.engine.selected_check(self.engine.s.member(actor_id), check, selected)
        return [{key: row[key] for key in ("index", "label", "modifier", "dc", "formula")}
                | {"recommended": row["index"] == best, "selected": row["index"] == selected}
                for row in rows]

    def select_check_method(self, index, *, choice_id=None, revision=None):
        """굴림 전 선택만 바꾸며 게임 상태·방법 번호를 실행 직전 다시 확인합니다."""
        rows = self.pending_check_options()
        if (not rows or type(index) is not int or index not in {row["index"] for row in rows}
                or choice_id is not None and choice_id != self.pending["choice"]
                or revision is not None and revision != self.revision):
            raise ValueError("현재 판정에 없는 방법이거나 이전 화면의 선택입니다.")
        self.pending["method_index"] = index
        self.last_status = "판정 방법을 골랐습니다. 굴리면 이 방법으로 한 번 판정합니다."

    def _action_receipt(self, before, events):
        """구매 장부는 기존대로 기록하고, 고유 물품 전달은 이번 출력용으로 검증합니다."""
        purchase = record_action(self.transaction_ledger, before, self.engine, events)
        if purchase is not None:
            return purchase
        action_id = before["action_id"]
        definition = self.content.choices.get(action_id, {})
        declared = definition.get("item_handover") or {}
        card = self.content.cards.get(declared.get("source_card_id"), {})
        item_id = declared.get("item_id")
        source_npc = definition.get("target_npc")
        index = before["log_length"]
        if (definition.get("interaction") != "handover" or not isinstance(item_id, str)
                or not source_npc or npc_name(card) != source_npc
                or before["active_npc"] != source_npc or not before["available"]
                or card.get("room") != before["room_id"] or self.engine.s.room != before["room_id"]
                or len(self.engine.s.log) != index + 1 or self.engine.s.log[index].get("choice") != action_id
                or not isinstance(declared.get("explanation"), str) or not declared["explanation"].strip()):
            return None
        gives = [effect for effect in definition.get("effects", []) if effect.get("give") == item_id]
        quantity = gives[0].get("n", 1) if len(gives) == 1 else None
        if (type(quantity) is not int or quantity < 1 or definition.get("once") is not True
                or action_id not in self.engine.s.done
                or self.engine.s.inventory.get(item_id, 0) - before["inventory"].get(item_id, 0) != quantity
                or not any(event.kind == "item" and event.data.get("item") == item_id for event in events)):
            return None
        transfer = {"item_id": item_id, "item_name": self.content.items.get(item_id, {}).get("name", item_id),
            "quantity": quantity, "player_quantity": self.engine.s.inventory.get(item_id, 0),
            "transfer_completed": True, "npc_current_quantity": None, "npc_custody_status": "not_tracked",
            "from": npc_party(source_npc, card["id"]), "to": player_party(self.engine)}
        shown = {effect.get("show") for effect in definition.get("effects", []) if "show" in effect}
        clue_ids = [event.data["id"] for event in events if event.kind == "card"
                    and event.data.get("id") in shown
                    and self.content.cards.get(event.data.get("id"), {}).get("kind") == "clue"]
        handover = {**deepcopy(declared), "action_id": action_id, "source_npc": source_npc,
                    "item_name": transfer["item_name"], "quantity": transfer["quantity"],
                    "from": deepcopy(transfer["from"]), "to": deepcopy(transfer["to"]),
                    "knowledge_card_ids": clue_ids, "confirmed": True}
        return {"kind": "handover", "entry_id": f"handover:{index}", "source_log_index": index,
                "action_id": action_id, "confirmed": True, "knowledge_npcs": [source_npc],
                "transfers": [deepcopy(transfer)], "payments": [], "item_handover": handover}

    def _automatic_handovers(self, parent_id):
        """장면이 선언한 같은 상대의 무판정 물품 전달만 기존 엔진 선택으로 이어갑니다."""
        parent = self.content.choices.get(parent_id, {})
        if parent.get("interaction") != "accept" or parent.get("target_npc") != self.npc:
            return [], [], []
        events, receipts, executed = [], [], []
        for identifier in parent.get("auto_followups", [])[:4]:
            child = self.content.choices.get(identifier, {})
            effects = child.get("effects", [])
            if (identifier in executed or identifier not in {row.id for row in self.engine.available_choices()}
                    or child.get("interaction") != "handover" or child.get("target_npc") != self.npc
                    or child.get("room") != self.engine.s.room or "check" in child
                    or not child.get("item_handover") or self.engine.s.pending or self.engine.s.combat
                    or any(len(effect) != 1 or not set(effect) <= {"flag", "give", "show", "say"}
                           for effect in effects)):
                continue
            before = before_action(self.engine, self.npc, identifier, TRANSACTION_BINDINGS)
            child_events = self.engine.choose(identifier)
            receipt = self._action_receipt(before, child_events)
            events.extend(child_events)
            executed.append(identifier)
            if receipt is not None:
                receipts.append(receipt)
        return events, receipts, executed

    def can_force_pending_roll(self):
        """개발자 버튼은 실제 플레이어 판정·명중 굴림이 있는 행동에만 보입니다."""
        pending = self.pending
        if (not self.engine.developer or not pending or not pending.get("roll")
                or pending.get("revision") != self.revision):
            return False
        if pending.get("type") == "free_check":
            return pending.get("ability") in ABILITY_KO
        if pending.get("type") != "choice":
            return False
        identifier = pending.get("choice", "")
        if identifier not in {row.id for row in self.choices()}:
            return False
        if self.content.choices.get(identifier, {}).get("check"):
            try:
                return any(row["selected"] for row in self.pending_check_options())
            except ValueError:
                return False
        if identifier.startswith(("cmb:attack:", "cmb:unarmed:", "cmb:subdue:", "cmb:escape")):
            return True
        if identifier.startswith("cmb:cast:"):
            spell = self.content.rules.get("spells", {}).get(identifier.split(":")[2], {})
            return spell.get("kind") == "attack"
        return False

    def resolve_pending_developer(self, success):
        """일반 실행 경로의 다음 대상 굴림 결과만 명시적으로 바꾸고 즉시 해제합니다."""
        self.engine.require_developer()
        if type(success) is not bool or not self.can_force_pending_roll():
            raise ValueError("현재 선택한 판정·공격 굴림에서만 성공·실패를 시험할 수 있습니다.")
        pending = self.pending
        original_success = self.engine.next_success
        self.engine.next_success = False
        self.engine.pending_roll_override = {"success": success,
            "actor_id": pending.get("actor_id", self.engine.hero.id)}
        self.audit.append({"kind": "developer", "text": "현재 굴림의 테스트 결과를 지정했습니다.",
            "data": {"forced_success": success, "choice_id": pending.get("choice"),
                     "revision": self.revision}})
        try:
            return self.resolve_pending()
        finally:
            self.engine.pending_roll_override = None
            self.engine.next_success = original_success

    def resolve_pending(self):
        if not self.pending:
            raise ValueError("대기 중인 행동이나 주사위 판정이 없습니다.")
        pending = self.pending
        if pending["revision"] != self.revision:
            raise ValueError("게임 상태가 바뀌었습니다. 현재 행동을 다시 선택하세요.")
        if pending.get("type") == "choice":
            methods = self.pending_check_options()
            if methods and not any(row["selected"] for row in methods):
                raise ValueError("판정 방법을 먼저 선택하세요.")
        resolution = None
        if pending.get("choice") in {"inspire:yes", "inspire:no"}:
            resolution = inspiration_choice_source(self.engine)
            if resolution is None:
                raise ValueError("다시 굴릴 원래 판정의 실행 기록을 확인할 수 없습니다.")
        action_before = public_snapshot(self)
        self._capture_developer_checkpoint("실행 전 · " + pending.get("label", "현재 행동"))
        self.pending = None
        before_values = {"room": self.engine.s.room, "gold_cp": self.engine.s.gold_cp,
                         "inventory": dict(self.engine.s.inventory), "hp": self.engine.hero.hp}
        transaction_records, executed_action_ids = [], []
        if pending["type"] == "choice":
            definition = self.content.choices.get(pending["choice"], {})
            target = definition.get("target_npc")
            if target and definition.get("interaction") in {"accept", "handover"}:
                card = self.npc_cards().get(target, {})
                if (not card or not self._person_present(card)
                        or card["id"] not in self.engine.s.shown
                        or not self.engine.eligible(card["id"]) or not self.engine.npc_can_talk(card["id"])):
                    raise ValueError("현재 장소에서 부탁이나 물품을 주고받을 상대를 확인할 수 없습니다.")
                # 명시한 상대에게 하는 행동은 이전 대화창 선택과 관계없이 그 상대에 연결합니다.
                self.npc, self.scene_focus_explicit = target, False
            action_snapshot = before_action(self.engine, self.npc, pending["choice"], TRANSACTION_BINDINGS)
            if pending["choice"].startswith("talk:"):
                card = self.content.cards.get(pending["choice"][5:], {})
                if not npc_name(card):
                    raise ValueError("대화할 인물을 확인할 수 없습니다.")
                name = npc_name(card)
                self.talk_to(name)
                if pending.get("request"):
                    self.histories.setdefault(name, []).append({"role": "user", "content": pending["request"], **self.here()})
                exchanged = any(row.get("role") == "assistant" and row.get("conversation_milestone") is True
                                for row in self.histories.get(name, []))
                events = [Event("interaction", josa(name, "와") + " 대화를 이어간다." if exchanged else name + "에게 이야기를 시작한다.")]
            else:
                events = self.engine.choose(pending["choice"], actor_id=pending.get("actor_id"),
                                            method_index=pending.get("method_index"))
                if resolution is not None:
                    completed = inspiration_choice_source(self.engine, len(self.engine.s.log) - 1)
                    if completed is None or completed["choice_id"] != resolution["choice_id"]:
                        raise ValueError("영감 판정의 실제 결과 기록을 확인할 수 없습니다.")
                    resolution = completed
                for name, card in self.npc_cards().items():
                    if self._approach(card) == pending["choice"]:
                        self.npc = name
            # 부모 기록을 자식 실행 전에 확인하여 각 log 위치와 실제 수량 차이를 보존합니다.
            receipt = self._action_receipt(action_snapshot, events)
            if receipt is not None:
                transaction_records.append(receipt)
            executed_action_ids.append(pending["choice"])
            follow_events, follow_receipts, follow_ids = self._automatic_handovers(pending["choice"])
            events.extend(follow_events)
            transaction_records.extend(follow_receipts)
            executed_action_ids.extend(follow_ids)
            for event in events:
                card = self.content.cards.get(event.data.get("id"), {}) if event.kind == "card" else {}
                if npc_name(card) and pending.get("request"):
                    self.histories.setdefault(npc_name(card), []).append({"role": "user", "content": pending["request"], **self.here()})
        else:
            _, event = self.engine.roll_check(self.engine.hero, {"ability": pending["ability"], "dc": 15})
            events = [event, Event("status", "자유 판정 결과를 기록했습니다. 시나리오 보상·이동·단서는 해당 행동으로 확인합니다.")]
        inventory = self.engine.s.inventory
        changes = [{"item_id": item_id, "item_name": self.content.items.get(item_id, {}).get("name", item_id),
                    "quantity_change": inventory.get(item_id, 0) - before_values["inventory"].get(item_id, 0)}
                   for item_id in sorted(set(inventory) | set(before_values["inventory"]))
                   if inventory.get(item_id, 0) != before_values["inventory"].get(item_id, 0)]
        delta = {"executed_action_id": pending.get("choice"), "room_before": before_values["room"],
                 "state_before": action_before,
                 "executed_action_ids": executed_action_ids,
                 "method_index": pending.get("method_index"),
                 "room_after": self.engine.s.room, "gold_cp_change": self.engine.s.gold_cp - before_values["gold_cp"],
                 "inventory_changes": changes, "hp_change": self.engine.hero.hp - before_values["hp"],
                 "engine_pending": bool(self.engine.s.pending)}
        if resolution is not None:
            delta["resolved_action_id"] = resolution["choice_id"]
        outcome = self._record(events, transaction_records,
                               choice_id=resolution["choice_id"] if resolution else pending.get("choice"),
                               player_input=pending.get("request") or pending.get("label", "행동을 실행한다"),
                               engine_delta=delta)
        if not outcome.get("error") and not outcome.get("generated"):
            self.last_status = "행동 결과를 게임 상태에 반영했습니다."
        # 인물에게 다가가 인사를 주고받으면, 다음 내 차례부터 그 사람을 상대하는 행동이 열린다 (예: 메라의 노래 듣기)
        greeted = next((name for name, card in self.npc_cards().items()
                        if self._approach(card) == pending.get("choice")), None)
        if greeted and not outcome.get("error"):
            self._notice_person(greeted)
        if pending.get("choice", "").startswith("npc:attack:") and self.engine.s.combat:
            unarmed = next((choice.id for choice in self.choices() if choice.id.startswith("cmb:unarmed:")), None)
            if unarmed:
                self.propose(unarmed, direct=False)
        self.refresh_suggestions()
        if any(event.kind == "move" for event in events):
            self._auto_meet_target()

    def free_check(self, ability):
        self.engine.require_developer()
        if ability not in ABILITY_KO:
            raise ValueError("알 수 없는 능력치입니다.")
        if self.engine.s.combat:
            raise ValueError("전투 중에는 현재 전투 행동을 선택하세요.")
        self.pending = {"type": "free_check", "ability": ability, "revision": self.revision,
                        "label": f"{ABILITY_KO[ability]} 자유 판정", "roll": True,
                        "check_text": "테스트용 보통 난이도 DC 15 · 캐릭터 능력 수정치 적용"}
        self.messages.append({"role": "assistant", "content": f"{ABILITY_KO[ability]} 판정이 준비됐습니다. DC 15입니다. 🎲 굴린다를 누르세요."})
        self.last_status = "자유 판정은 결과만 기록하며 시나리오 사건을 대신 확정하지 않습니다."

    def utility_dice(self, expr):
        self.engine.require_developer()
        match = DICE_EXPR.fullmatch(expr)
        if not match or not 1 <= int(match[1] or 1) <= 20 or not 2 <= int(match[2]) <= 100:
            raise ValueError("주사위는 1~20개, 2~100면 범위로 입력하세요. 예: 1d20, 2d6+3")
        total, rolls = self.engine.dice.roll(expr)
        self._record([Event("check", f"🎲 {expr}: {rolls} → 합계 {total}", {"expression": expr, "rolls": rolls, "total": total})])
        self.last_status = "일반 주사위 결과입니다. 별도의 행동 성공·실패 판정은 아닙니다."

    def set_developer(self, enabled):
        self.cancel_recommendations()
        self.engine.developer = bool(enabled)
        if not enabled:
            self.engine.next_success = False
            self.engine.pending_roll_override = None
        self.refresh_suggestions()
        self.last_status = "개발자 모드를 켰습니다." if enabled else "개발자 모드를 껐습니다. 성공 보장을 해제했습니다."

    def developer_jump(self, room, npc=""):
        self.engine.require_developer()
        if self.engine.s.combat:
            raise ValueError("전투를 끝낸 뒤 이동하세요. 즉시 승리 버튼을 사용할 수 있습니다.")
        self.cancel_recommendations()
        self.pending = self.engine.s.pending = None
        self.engine.pending_roll_override = None
        if room == "village_market" and npc in self.npc_cards():
            self.engine.s.vars["presentation_place"] = self._person_place(self.npc_cards()[npc])
        self.engine.s.vars["developer_used"] = True
        self._record([Event("developer", "개발자 바로 이동을 사용했습니다.")] + self.engine._enter(room))
        if npc:
            self.talk_to(npc)
        self.refresh_suggestions()
        self.last_status = "개발자 이동 완료. 테스트 조작을 기록했습니다."

    def developer_encounter(self, encounter):
        self.engine.require_developer()
        if self.engine.s.combat:
            raise ValueError("이미 전투 중입니다.")
        if not self.engine.hero.can_act():
            raise ValueError("먼저 HP·자원 회복을 누르세요.")
        if encounter not in self.content.encounters:
            raise ValueError("알 수 없는 조우입니다.")
        self.engine.s.vars["developer_used"] = True
        self.cancel_recommendations()
        self.pending = self.engine.s.pending = None
        self.engine.pending_roll_override = None
        self._record([Event("developer", "개발자 시험 전투를 시작합니다.")] + self.engine.start_combat(encounter))
        self.refresh_suggestions()
        self.last_status = "시험 전투입니다. 정상 플레이의 조우 조건을 건너뛰었습니다."

    def developer_monsters(self):
        """개발자 패널 시험 전투에서 고를 수 있는 몬스터 (NPC 충돌용 몬스터는 뺌)."""
        return [{"id": key, "name": row["name"], "hp": row["hp"], "ac": row["ac"], "cr": row.get("cr")}
                for key, row in self.content.monsters.items() if not key.startswith("npc_")]

    def developer_battle(self, monster, count):
        """몬스터 종류·마릿수로 시험 조우를 만들어 지금 장소에서 바로 전투를 시작합니다.

        조우 정의는 데이터 파일이 아니라 이 게임의 Content 복사본(메모리)에만 등록합니다.
        다른 접속자의 게임에는 보이지 않습니다.
        """
        self.engine.require_developer()
        if monster not in self.content.monsters or monster.startswith("npc_"):
            raise ValueError("알 수 없는 몬스터입니다.")
        if type(count) is not int or not 1 <= count <= 8:
            raise ValueError("마릿수는 1~8 사이로 고르세요.")
        room = self.engine.s.room
        key = f"dev:{monster}:{count}:{room}"
        if key not in self.content.encounters:
            name = self.content.monsters[monster]["name"]
            self.content.encounters[key] = {"name": f"시험 전투 · {name} {count}마리", "room": room,
                "scene": self.content.rooms.get(room, {}).get("scene", 1), "level": 1,
                "monsters": [{"monster": monster, "count": count}], "options": []}
        self.developer_encounter(key)

    def _ending_choices(self):
        """엔딩 카드(kind "ending")를 근거로 하는 선택지. 데이터에서 자동으로 찾는다 (손으로 고른 목록 없음)."""
        cards = self.content.cards
        return [row for row in self.content.choices.values()
                if any(cards.get(cid, {}).get("kind") == "ending" for cid in (row.get("source") or {}).get("cards", []))]

    @staticmethod
    def _condition_leaves(condition, out):
        """조건식에서 '있어야 하는' 항목(flag·var·item)만 모은다. not 안의 항목은 엔딩을 막는 쪽이라 뺀다."""
        if not condition:
            return out
        for group in ("all", "any"):
            for row in condition.get(group, []):
                PlaySession._condition_leaves(row, out)
        kind = next(iter(condition))
        if kind in ("flag", "var", "item"):
            out.append((kind, condition[kind]))
        return out

    @staticmethod
    def _sets_condition(effects, kind, name):
        """효과 목록(안쪽 if 포함)이 이 조건을 세우는지."""
        for row in effects or []:
            if not isinstance(row, dict):
                continue
            if kind in ("flag", "var") and row.get(kind) == name:
                return True
            if kind == "item" and row.get("give") == name:
                return True
            for inner in ("then", "else", "effects"):
                if isinstance(row.get(inner), list) and PlaySession._sets_condition(row[inner], kind, name):
                    return True
        return False

    def _ending_conditions(self):
        """엔딩 선택지의 조건마다: 그 조건을 세우는 행동 이름과 그 행동이 보여 주는 단서 카드."""
        cards, rows, seen = self.content.cards, [], set()
        for ending in self._ending_choices():
            for kind, name in self._condition_leaves(ending.get("requires"), []):
                if (kind, name) in seen:
                    continue
                seen.add((kind, name))
                setters = [row for row in self.content.choices.values()
                           if any(self._sets_condition(row.get(field), kind, name) for field in ("effects", "success", "failure"))]
                clues = []
                for row in setters:
                    for cid in (row.get("source") or {}).get("cards", []):
                        if cards.get(cid, {}).get("kind") in ("clue", "secret", "rumor") and cid not in clues:
                            clues.append(cid)
                rows.append({"key": f"{kind}:{name}", "kind": kind, "name": name,
                             "actions": [row["label"] for row in setters], "cards": clues})
        return rows

    def _card_title(self, cid):
        """카드 첫 줄 (패널 표시용)."""
        card = self.content.cards.get(cid, {})
        text = card.get("player_text") or card.get("gm_only_text") or card.get("text") or cid
        return text.split("\n")[0][:50]

    def developer_endings(self):
        """개발자 패널: 엔딩마다 지금 가능한지·빠진 조건, 조건마다 갖췄는지·단서 카드."""
        self.engine.require_developer()
        conditions = []
        for row in self._ending_conditions():
            conditions.append({**row, "have": self.engine.cond({row["kind"]: row["name"]}),
                               "cards": [{"id": cid, "title": self._card_title(cid)} for cid in row["cards"]]})
        endings = []
        for row in self._ending_choices():
            missing = [f"{kind}:{name}" for kind, name in self._condition_leaves(row.get("requires"), [])
                       if not self.engine.cond({kind: name})]
            endings.append({"id": row["id"], "label": row["label"], "room": row["room"],
                            "room_name": self.content.room_name(row["room"]),
                            "ok": self.engine.cond(row.get("requires")), "done": row["id"] in self.engine.s.done,
                            "missing": missing})
        return {"endings": endings, "conditions": conditions}

    def developer_grant(self, key):
        """엔딩 조건 하나를 바로 갖춘다: 상태(flag·var·item)를 세우고, 이어진 단서 카드를 공개한다."""
        self.engine.require_developer()
        row = next((item for item in self._ending_conditions() if item["key"] == key), None)
        if row is None:
            raise ValueError("엔딩 조건 목록에 없는 항목입니다.")
        kind, name = row["kind"], row["name"]
        effects = [{"flag": name}] if kind == "flag" else [{"give": name}] if kind == "item" else [{"var": name, "value": True}]
        # 이 플래그로 열리는 카드(req_flag)도 공개한다. 화면의 '결말 단서' 표시와 같은 기준이라 단서 탭에 금색으로 보인다
        unlocked = [cid for cid, card in self.content.cards.items()
                    if kind == "flag" and card.get("req_flag") == name and card.get("kind") in ("clue", "rumor", "npc")]
        cards = list(dict.fromkeys(row["cards"] + unlocked))
        # 카드는 그 방을 가 봤어야 열린다 (eligible). 실제 플레이에서도 그 방에서 얻는 단서라, 개발자 획득은 방문으로 적어 둔다
        for cid in cards:
            room = self.content.cards.get(cid, {}).get("room")
            if room and room not in self.engine.s.visited:
                self.engine.s.visited.add(room)
        effects += [{"show": cid} for cid in cards]
        self.cancel_recommendations()
        self.engine.s.vars["developer_used"] = True
        # 카드 사건을 _record에 넘기면 출력 모델이 서술을 쓴다(실제 모델이면 수십 초, 그동안 서버가 잠김).
        # 개발자 획득은 서술이 필요 없으므로 상태·카드만 적용하고 기록창에는 한 줄만 남긴다 (모델 호출 없음)
        events = self.engine._apply(effects, self.engine.hero)
        shown = [self._card_title(event.data.get("id")) for event in events if event.kind == "card" and event.data.get("id")]
        text = f"개발자 단서 획득: {name}" + (" · 공개: " + " / ".join(shown) if shown else "")
        self._record([Event("developer", text)])
        self.refresh_suggestions()
        self.last_status = "엔딩 조건을 갖췄습니다: " + name

    def _chapter_crossings(self):
        """장면 N-1에서 N으로 넘어가는 길: {N: (도착 방, 넘을 때의 조건 목록)}. 출구 조건과 이동 선택지 조건을 데이터에서 읽는다."""
        rooms, out = self.content.rooms, {}

        def entered(effects, found):
            for row in effects or []:
                if not isinstance(row, dict):
                    continue
                if "enter" in row:
                    found.append(row["enter"])
                if "use" in row:
                    entered(self.content.effect_sets.get(row["use"]), found)
                for inner in ("then", "else"):
                    entered(row.get(inner), found)
            return found

        for rid, room in rooms.items():
            gates = room.get("exit_requires") or {}
            for to in room.get("exits", []):
                if to in rooms and rooms[to]["scene"] == room["scene"] + 1:
                    out.setdefault(rooms[to]["scene"], (to, gates.get(to)))
        for row in self.content.choices.values():
            scene = rooms.get(row["room"], {}).get("scene")
            for to in entered(row.get("effects"), []) + entered(row.get("success"), []):
                if scene and to in rooms and rooms[to]["scene"] == scene + 1:
                    out.setdefault(rooms[to]["scene"], (to, row.get("requires")))
        return {scene: (room, self._condition_leaves(condition, [])) for scene, (room, condition) in out.items()}

    def developer_chapters(self):
        """개발자 패널: 장면마다 시작 방과, 그 장면까지 가는 길에 채울 조건."""
        self.engine.require_developer()
        crossings, rows, needed = self._chapter_crossings(), [], []
        for scene in self.content.scenes:
            number = scene["scene"]
            room = scene.get("start_room") or crossings.get(number, (None, []))[0]
            needed = needed + [f"{kind}:{name}" for kind, name in crossings.get(number, (None, []))[1]]
            if room in self.content.rooms:
                rows.append({"scene": number, "title": scene.get("title", ""), "room": room,
                             "room_name": self.content.room_name(room), "needs": list(dict.fromkeys(needed)),
                             "current": number == self.engine.s.scene})
        return rows

    def developer_chapter(self, number):
        """장면 하나로 바로 간다: 1장부터 그 장면까지 넘는 길의 조건(flag·var·item)을 채우고 시작 방으로 이동."""
        self.engine.require_developer()
        row = next((item for item in self.developer_chapters() if item["scene"] == number), None)
        if row is None:
            raise ValueError("갈 수 없는 장면입니다.")
        if self.engine.s.combat:
            raise ValueError("전투를 끝낸 뒤 이동하세요. 즉시 승리 버튼을 사용할 수 있습니다.")
        effects = []
        for key in row["needs"]:
            kind, name = key.split(":", 1)
            effects.append({"flag": name} if kind == "flag" else {"give": name} if kind == "item" else {"var": name, "value": True})
        if effects:
            self.engine.s.vars["developer_used"] = True
            self._record([Event("developer", f"개발자 장면 이동 준비: {', '.join(row['needs'])}")] + self.engine._apply(effects, self.engine.hero))
        self.developer_jump(row["room"])

    def _resolve_navigation_request(self, message, locations):
        """이동 대상·방향을 먼저 좁혀 엉뚱한 합법 행동으로 대체되는 일을 막습니다.

        미공개 이름은 사용자가 직접 입력한 대상과의 일치 여부만 확인합니다.
        막혔을 때 숨은 장소 목록을 공개하거나 개발자 모드로 조건을 우회하지 않습니다.
        """
        request = _navigation_request(message)
        if request is None:
            return None
        target, direction = request["target"], request["direction"]

        def stop(reason, definition=None, candidates=()):
            blocked = {"id": (definition or {}).get("id", "navigation"), "blocked_reason": reason}
            next_id = (definition or {}).get("next_action_id")
            available = {row.id: row for row in self.choices()}
            if next_id in available:
                blocked.update(next_action_id=next_id, next_action_label=available[next_id].label)
            return {"action_id": "CLARIFY", "intent": "action", "blocked_action": blocked,
                    "target": target, "direction": direction, "candidates": list(candidates)}

        if self._travel_blocked():
            return stop("현재 전투·판정·확인 대기를 먼저 마쳐 주세요. 위치는 바꾸지 않았습니다.")
        if request.get("origin"):
            current = self.current_place()
            origin = re.sub(r"[\W_]+", "", request["origin"]).casefold()
            current_names = {"현재방", "현재장소", "이곳", "여기", "지금있는곳", "지금장소", "지금방"}
            current_names.update(re.sub(r"[\W_]+", "", re.sub(r"\([^)]*\)", "", name)).casefold()
                for name in [current["name"], self.content.room_name(self.engine.s.room), *self._place_aliases(current["id"])])
            if origin not in current_names:
                return stop("입력한 출발지가 현재 장소와 다릅니다. 현재 지도에서 이동할 목적지를 확인해 주세요.")
        available = {row.id for row in self.choices()}
        known_people = {person["card_id"] for place in locations for person in place["npcs"] if person["can_meet"]}
        role_targets = [card for name, card in self.npc_cards().items() if card["id"] in known_people
                        and any(re.sub(r"\s+", "", target) == re.sub(r"\s+", "", alias)
                                for alias in [name, *public_roles(card)])]
        if direction == "meet" or direction == "travel" and role_targets:
            targets = [card for name, card in self.npc_cards().items()
                       if target == name or target.endswith(" " + name)]
            targets = list({card["id"]: card for card in [*targets, *role_targets]}.values())
            if len(targets) == 1:
                card = targets[0]
                legal = any(person["card_id"] == card["id"] and person["can_meet"]
                            for room in locations for person in room["npcs"])
                if legal:
                    local = "talk:" + card["id"]
                    identifier = local if self._person_present(card) and local in available else "meet:" + card["id"]
                    return {"action_id": identifier, "intent": "action", "target": target, "direction": direction}
            return stop("지금 그 인물을 찾아가 대화할 수 없습니다. " + self.progression_context()["summary"])
        if direction != "travel":
            # '아래로 내려간다'는 방 이름과 비슷한 아무 이동이 아니라 현재의 하강 행동입니다.
            marker = {"down": "내려", "up": "올라|기어오", "enter": "들어", "exit": "나간|나갑|나가"}[direction]
            base = re.sub(r"(?:의)?\s*(?:아래|밑|위|안쪽|안|내부)\s*$", "", target).strip()
            matches = []
            for definition in self.content.choices.values():
                if not re.search(marker, definition.get("label", "")):
                    continue
                score = max(_navigation_target_score(base, definition.get("target", "")),
                            _navigation_target_score(base, definition.get("label", ""))) if base else 1
                if score and (base or definition.get("room") == self.engine.s.room):
                    matches.append((definition, score))
            local = [(row, score) for row, score in matches if row.get("room") == self.engine.s.room]
            pool = local or matches
            if pool:
                best = max(score for _, score in pool)
                pool = [row for row, score in pool if score == best]
                legal = [row for row in pool if row["id"] in available]
                if len(legal) == 1:
                    return {"action_id": legal[0]["id"], "intent": "action", "target": target,
                            "direction": direction, "candidates": [row["id"] for row in pool]}
                if len(pool) == 1:
                    definition = pool[0]
                    if definition.get("room") != self.engine.s.room:
                        reason = "그 행동은 현재 장소에서 할 수 없습니다. " + self.progression_context()["summary"]
                    elif not self._story_choice_allowed(definition["id"]):
                        reason = self.progression_context()["summary"]
                    else:
                        reason = definition.get("blocked_reason") or "현재 조건에서 실행할 수 없는 행동입니다. 장비·실행 조건을 확인해 주세요."
                    return stop(reason, definition)
                return stop("방향은 확인했지만 방법이 여러 가지입니다. 현재 가능한 행동에서 방법을 골라 주세요.",
                            candidates=[row["id"] for row in pool])
            # 들어가기·나가기는 같은 이름의 공개 방으로 이동하는 표현일 수도 있습니다.
            if direction not in {"enter", "exit"}:
                return stop("현재 장소에서 그 방향으로 실행할 행동을 확인할 수 없습니다. 가능한 행동에서 대상을 골라 주세요.")

        # 내부 이름도 비교하되 반환·안내는 공개된 지도 후보에 한정합니다.
        names = {rid: self.content.room_name(rid) for rid in self.content.rooms if rid != "village_market"}
        names.update({rid: row["name"] for rid, row in MARKET_SPACES.items()})
        # 전체 지명(3) > 등록된 동일 장소 별칭(2) > 이름 일부(1).
        # 현재 장소도 동일하게 비교하므로 우물가에서 '우물'을 입력해도 광장으로
        # 되돌리지 않습니다. 잠긴 높은 점수의 목적지를 낮은 점수로 대체하지 않습니다.
        scored = [(rid, max(_navigation_target_score(target, name),
            2 if any(_navigation_target_score(target, alias) == 3 for alias in self._place_aliases(rid)) else 0))
            for rid, name in names.items()]
        scored = [(rid, score) for rid, score in scored if score]
        if not scored:
            return stop("이동할 목적지를 확인할 수 없습니다. 지도에서 목적지를 골라 주세요.")
        best = max(score for _, score in scored)
        targets = [rid for rid, score in scored if score == best]
        public = {row["id"]: row for row in locations}
        legal = [rid for rid in targets if rid in public and public[rid]["reachable"]]
        if len(targets) == 1 and len(legal) == 1:
            room = public[legal[0]]
            if room["current"]:
                return stop("이미 그 장소에 있습니다. 현재 가능한 행동이나 대화 대상을 골라 주세요.")
            return {"action_id": "travel:" + legal[0], "intent": "action", "target": target,
                    "direction": direction, "candidates": targets}
        onward = [rid for rid in legal if not public[rid]["current"]]
        if not onward:
            return stop("지금은 그 목적지로 이동할 수 없습니다. " + self.progression_context()["summary"])
        labels = [public[rid]["name"] for rid in legal]
        return stop("목적지가 여러 곳과 겹칩니다. 지도에서 정확한 장소를 골라 주세요."
                    + ("\n\n공개된 후보: " + " · ".join(labels) if labels else ""), candidates=legal)

    def _explicit_public_navigation(self, message, locations):
        """명확한 만남·이동 선언의 공개 이름을 현재 지도 ID로 연결합니다.

        이름과 ID는 공개 지도에서만 가져옵니다. 질문·복합 행동·모호한 대상은
        이 경로가 결정하지 않으며 기존 의도 해석과 엔진 조건 검사를 유지합니다.
        """
        if self._travel_blocked() or _question_form(message):
            return None
        text = message.strip()
        if text.startswith("**") and text.endswith("**"):
            text = text[2:-2].strip()
        text = text.rstrip(".!。！").strip()
        lead = r"(?:(?:나는|내가|저는|제가|우리는|우리가|일행은|일행이|그럼|그러면|이제|먼저|일단|다시|직접)\s+)*"
        go = _TRAVEL_GO
        travel = r"(?:" + go + r"|이동한다|이동합니다|이동하겠다|이동하겠습니다|이동할게요|향한다|향합니다|향하겠습니다)"
        meet = r"(?:만난다|만납니다|만나요|만나겠다|만나겠습니다|만나볼게요|이야기한다|이야기합니다|대화한다|대화합니다|말을\s*건다|말을\s*겁니다)"
        meeting = r"(?:" + meet + r"|(?:만나러|찾으러|이야기하러|대화하러|말을\s*걸러)\s*" + travel + r"|찾아\s*" + go + r"|" + travel + r")"
        matches = []
        for room in locations:
            if not room["reachable"]:
                continue
            for person in room["npcs"]:
                if not person["can_meet"] or person["name"] == self.npc:
                    continue
                role = ""
                titles = {role, role.split()[-1] if role else ""} - {""}
                title = (r"(?:(?:" + "|".join(re.escape(value) for value in sorted(titles)) + r")\s+)?") if titles else ""
                pattern = (lead + title + re.escape(person["name"]) + r"(?:님)?\s*(?:을|를|에게|한테|께|와|과)?\s*" + meeting)
                if re.fullmatch(pattern, text):
                    matches.append("meet:" + person["card_id"])
            if not room["current"]:
                pattern = lead + re.escape(room["name"]) + r"\s*(?:으로|로|에|까지|쪽으로)?\s*" + travel
                if re.fullmatch(pattern, text):
                    matches.append("travel:" + room["id"])
        matches = list(dict.fromkeys(matches))
        return {"action_id": matches[0], "intent": "action", "offer_id": "", "blocked_action_id": ""} if len(matches) == 1 else None

    def _addressed_person(self, message):
        """다른 인물을 화제로 삼는 말과, 그 인물에게 직접 말 거는 선언을 구별합니다."""
        text = message.strip().strip("*").strip()
        if re.search(r"(?:만나러|찾아|이야기하러|대화하러|말을\s*걸러).*"
                     r"(?:간다|갑니다|가요|가겠|갈게|가본|가봅|가볼|이동|향한|향합)", text):
            return None  # 찾아가는 선언은 발견된 경로를 실제로 이동한 뒤 만납니다.
        for name, card in self.npc_cards().items():
            target = re.escape(name) + r"(?:\s*(?:님|씨))?"
            if imperative_action_request(message) and re.search(target + r"\s*(?:에게|한테|께)\s*", text):
                return name, card
            # 조사 뒤의 목적어도 허용합니다. '할빅에 대해'라는 화제와 직접 수신자는 구분합니다.
            address = (target + r"\s*(?:에게|한테|께|와|과)\s*(?:[^.!?。！？\n]{0,120}?)"
                       r"(?:말을\s*(?:건|걸|겁)|대화(?:한|하겠|할)|이야기(?:한|하겠|할)|질문(?:한|하겠|할)|물어(?:본|보겠|볼)|묻(?:는|겠|습니다))")
            vocative = r"^" + target + r"\s*[,，!！:]"
            if re.search(address, text) or re.search(vocative, text):
                return name, card
        return None

    def _can_address(self, card):
        """모델 호출 전에 현재 장소·공개·생존·대화 조건을 함께 확인합니다."""
        return bool(self._person_present(card) and self._story_person_allowed(card)
                    and self.engine.eligible(card["id"]) and self.engine.npc_can_talk(card["id"]))

    def _changes_location(self, identifier):
        """일반 이동 ID와 분기 효과의 방 변경까지 같은 실행 경계로 취급합니다."""
        if identifier.startswith(("move:", "travel:", "meet:")):
            return True

        def contains_enter(value):
            if isinstance(value, dict):
                return isinstance(value.get("enter"), str) or any(contains_enter(child) for child in value.values())
            return isinstance(value, list) and any(contains_enter(child) for child in value)

        return contains_enter(self.content.choices.get(identifier, {}))

    def named(self, message, identifier, locations):
        """모델이 고른 이동·만남 ID가 입력에서 마지막으로 말한 목적지와 같은지 확인합니다."""
        names = {}
        for room in locations:
            # 현재·막힌 장소도 이름은 세어, 마지막에 말한 곳이 그곳이면 이동하지 않습니다.
            key = "travel:" + room["id"] if room["reachable"] and not room["current"] else "place:" + room["id"]
            names[key] = [room["name"], *self._place_aliases(room["id"])]
            for person in room["npcs"]:
                if person["can_meet"]:
                    names["meet:" + person["card_id"]] = [person["name"]]
        if identifier not in names:
            return False
        text = re.sub(r"\s+", "", message)
        spans = []
        for key, labels in names.items():
            for label in labels:
                word = re.sub(r"\s+", "", label)
                for found in re.finditer(re.escape(word), text):
                    spans.append((found.start(), found.end(), key))
        # '우물 광장' 안의 '우물'처럼 더 긴 이름 속 짧은 이름은 따로 세지 않습니다.
        spans = [span for span in spans if not any(
            other[0] <= span[0] and span[1] <= other[1] and other[1] - other[0] > span[1] - span[0]
            for other in spans)]
        if not spans:
            return False
        last = max(spans, key=lambda span: span[1])
        return last[2] == identifier

    def route_message(self, message, input_kind=None):
        """자료·행동 목록 없이 말의 종류를 고르고, 행동일 때만 실제 ID를 연결합니다."""
        started = time.perf_counter()
        current_stage("routing", detail="입력 종류와 실행 경로 확인", player_input=message,
                      input_kind=input_kind, npc_name=self.npc)
        self.turn_needs_information = self.turn_needs_state = False
        reason = nonexecution_reason(message)
        shopping = shopping_intent(self, message)
        commit_style = plan_commit_style(message, self.action_plan_view())
        request_imperative = imperative_action_request(message)
        action_input = input_kind == "action" or request_imperative
        common = {"state_topics": [], "model_calls": 0, "classification_calls": 0, "mapper_calls": 0,
                  "classification_seconds": 0.0, "mapper_seconds": 0.0, "seconds": 0.0}
        if shopping and shopping["kind"] in {"catalogue", "purchase", "clarify"}:
            route = {"catalogue": "CATALOGUE", "purchase": "PURCHASE", "clarify": "CLARIFY"}[shopping["kind"]]
            self.turn_intent = "ask" if route == "CATALOGUE" else "action"
            return route, {**common, "route": route, "kind": "action" if route == "PURCHASE" else "knowledge",
                "intent": self.turn_intent, "shopping": shopping, "nonexecution_reason": reason,
                "blocked_action": {"id": "purchase", "blocked_reason": shopping["reason"]} if shopping.get("reason") else None}
        descent = descent_intent(message)
        if descent:
            metadata = {**common, "descent_intent": descent,
                        "nonexecution_reason": None if descent["kind"] == "execute" else descent["reason"]}
            if descent["kind"] == "information":
                self.turn_intent, self.turn_needs_information = "ask", True
                return "PREPARATION_INFO", {**metadata, "route": "PREPARATION_INFO", "kind": "knowledge",
                    "intent": "ask", "needs_information": True, "fact_scope": "requirements"}
            if descent["kind"] == "decline":
                self.turn_intent = "decline"
                return "CLARIFY", {**metadata, "route": "CLARIFY", "kind": "action", "intent": "decline",
                    "blocked_action": {"id": "descent", "blocked_reason": descent["reason"]}}
            if descent["kind"] in {"plan", "clarify"}:
                self.turn_intent = "plan"
                return "PLAN", {**metadata, "route": "PLAN", "kind": "plan", "intent": "plan"}
            if descent["kind"] == "execute":
                method = descend(self, message) if descent["style"] == "safe" else None
                self.turn_intent = "action"
                return "COMMIT_PLAN", {**metadata, "route": "COMMIT_PLAN", "kind": "action", "intent": "action",
                    "plan_style": "named" if method else descent["style"], "method_id": method}
        if commit_style:
            return "COMMIT_PLAN", {**common, "route": "COMMIT_PLAN", "kind": "action", "intent": "action", "plan_style": commit_style}
        if descent_request(message) and reason not in {"decline", "quoted_command"}:
            method = None if reason else descend(self, message)
            if method:
                # 장비를 말하고 내려가겠다고 하면, 그 장비로 준비된 방법을 바로 실행합니다.
                return "COMMIT_PLAN", {**common, "route": "COMMIT_PLAN", "kind": "action", "intent": "action",
                                       "plan_style": "named", "method_id": method}
            if reason:
                self.turn_intent, self.turn_needs_information = "ask", True
                return "PREPARATION_INFO", {**common, "route": "PREPARATION_INFO", "kind": "knowledge",
                    "intent": "ask", "needs_information": True, "fact_scope": "requirements", "nonexecution_reason": reason}
            return "PLAN", {**common, "route": "PLAN", "kind": "plan", "intent": "plan", "nonexecution_reason": reason}
        if reason:
            self.turn_intent = "decline" if reason == "decline" else "ask"
            self.turn_needs_information = reason not in {"decline", "quoted_command"}
            scope = "services" if re.search(r"가격|얼마|비용|숙박비|재고|판매", message) else "world"
            return "TALK", {**common, "route": "TALK", "kind": "knowledge", "intent": self.turn_intent,
                "needs_information": self.turn_needs_information, "fact_scope": scope, "nonexecution_reason": reason}
        if explicit_acceptance(message):
            offers = [row for row in self._request_candidates() if row["id"] not in self.engine.s.done]
            if len(offers) == 1:
                identifier = offers[0]["id"]
                route = identifier if identifier in self.engine.s.vars.get("request_disclosures", {}) else "offer:" + identifier
                self.turn_intent = "accept" if route == identifier else "listen"
                return route, {**common, "route": route, "kind": "accept", "intent": self.turn_intent,
                               "commit_authority": "explicit_player_declaration"}
        if input_kind == "speech" and not request_imperative:
            self.turn_intent, self.turn_needs_information = "say", _information_question(message)
            return "TALK", {"route": "TALK", "kind": "speech", "intent": "say", "state_topics": [],
                            "needs_information": self.turn_needs_information,
                            "model_calls": 0, "classification_calls": 0, "mapper_calls": 0,
                            "classification_seconds": 0.0, "mapper_seconds": 0.0, "seconds": 0.0}
        locations = self.map_locations()
        # 화면에 있는 행동을 그대로 선택한 입력은 현재 선택지의 ID와 직접 연결합니다.
        # 자유 입력의 새로운 목적지 결정 권한을 모델에게 넘기는 경로와 구분합니다.
        normal = lambda value: re.sub(r"[\W_]+", "", value).casefold()
        exact = [row.id for row in self.choices() if normal(row.label) == normal(message)] if not _question_form(message) else []
        explicit = ({"action_id": exact[0]} if len(exact) == 1 else None)
        explicit = (explicit or self._explicit_public_navigation(message, locations)
                    or self._resolve_navigation_request(message, locations))
        if explicit:
            self.turn_intent = "action"
            return explicit["action_id"], {"route": explicit["action_id"], "kind": "action", "intent": "action",
                "state_topics": [], "model_calls": 0, "classification_calls": 0, "mapper_calls": 0,
                "classification_seconds": 0.0, "mapper_seconds": 0.0, "seconds": 0.0,
                "blocked_action": explicit.get("blocked_action"),
                "navigation_resolution": {"source": "target_and_operation", "action_id": explicit["action_id"],
                    **{key: explicit[key] for key in ("target", "direction", "candidates") if key in explicit}}}
        recent = [{"role": row["role"], "content": row["content"]}
                  for row in native_conversation_history(self.histories.get(self.npc, []))[-2:]]
        system = (
            '플레이어의 현재 발언을 분류한다. JSON으로 반환한다: '
            '{"kind":"social|listen|accept|decline|farewell|knowledge|state|action|look|rule|clarify","needs_information":false,"fact_scope":"world|state|services|requirements|conversation","state_topics":[],"hostile":false}. '
            'social=일상 대화, decline=거절, farewell=작별, knowledge=설정·사건 질문, '
            'listen=현재 상대의 이야기나 부탁 설명을 들어보겠다는 응답, accept=현재 상대가 부탁한 일을 맡겠다는 약속, '
            'state=실제 상태 확인, action=행동 실행, '
            'look=주변 관찰, rule=규칙 질문, clarify=대상 확인. '
            'needs_information은 말투나 의도와 별개로 설정·사건·이유·조건의 사실이 필요한지다. 설명을 요청하면 listen이어도 true다. '
            'fact_scope는 답에 필요한 사실의 종류다: services=현재 가게·시설의 제공 서비스/판매/가격, '
            'requirements=행동에 필요한 장비·자원·능력치의 선행조건, state=자기 소지품/수치, '
            'world=인물·사건·장소·의뢰 내용·조사 대상·위험 설명, conversation=사실 확인 없는 잡담. '
            'state_topics는 직접 확인하는 엔진 상태 범위다: money, items, hp, rest, resources. 해당 없으면 빈 배열이다. '
            'hostile은 플레이어가 현재 NPC에게 실제로 폭력을 가하는 행동(때리기·공격·무기 휘두르기 등)이면 true, 말로만 위협하거나 다른 대상이면 false다.\n'
            + '현재 NPC: ' + self.npc + '\n이전 대화: ' + json.dumps(recent, ensure_ascii=False))
        if not self.api:
            return "TALK", {"route": "TALK", "no_model": True, "model_calls": 0,
                            "classification_calls": 0, "mapper_calls": 0, "mapper_seconds": 0.0, "state_topics": []}
        preparation_seconds = time.perf_counter() - started
        classification_started = time.perf_counter()
        raw = ("" if action_input else self.api["generate_answer"](
            [{"role": "system", "content": system}, {"role": "user", "content": message}],
            max_new_tokens=96, sample=False).strip())
        classification_seconds = time.perf_counter() - classification_started

        def read_object(value):
            try:
                result = json.loads(value.removeprefix("```json").removeprefix("```").removesuffix("```").strip())
                return result if isinstance(result, dict) else {}
            except ValueError:
                return {}

        classified = {"kind": "action", "state_topics": []} if action_input else read_object(raw)
        kind = classified.get("kind")
        known_state_topics = ("money", "items", "hp", "rest", "resources")
        raw_topics = classified.get("state_topics")
        if isinstance(raw_topics, list) and all(isinstance(topic, str) and topic in known_state_topics for topic in raw_topics):
            state_topics = list(dict.fromkeys(raw_topics))
        else:
            state_topics = []
        routes = {"social": ("TALK", "inform", False, False), "decline": ("TALK", "decline", False, False),
            "listen": ("TALK", "listen", False, False),
            "accept": ("TALK", "accept", False, False),
            "farewell": ("TALK", "farewell", False, False), "knowledge": ("TALK", "ask", True, False),
            "state": ("TALK", "ask", True, True), "action": ("CLARIFY", "action", True, True),
            "look": ("LOOK", "action", False, False), "rule": ("RULE", "ask", True, False),
            "clarify": ("CLARIFY", "action", False, False)}
        classification_valid = isinstance(kind, str) and kind in routes
        kind = kind if classification_valid else "clarify"
        classified_kind, question_form = kind, _question_form(message)
        information_override = kind in {"social", "clarify"} and _information_question(message)
        if information_override:
            kind = "knowledge"
        if question_form and kind in {"action", "look"} and input_kind != "action":
            kind = "knowledge"
        selected, intent, info, state = routes[kind]
        # '듣겠다'와 '사실 설명이 필요하다'는 동시에 성립할 수 있습니다.
        info = info or classified.get("needs_information") is True or _information_question(message)
        mapper_raw, mapper_seconds, mapper_calls = "", 0.0, 0
        navigation_resolution = None
        blocked_action = None
        confirm = False
        if kind in {"listen", "accept"}:
            if kind == "accept" and not explicit_acceptance(message):
                undisclosed = [row["id"] for row in self._request_candidates()
                               if row["id"] not in self.engine.s.vars.get("request_disclosures", {})]
                if undisclosed:
                    # 부탁을 아직 안 들었으면 수락 대신 듣기로 보냅니다. 듣기는 상태를 바꾸지 않습니다.
                    kind = "listen"
                else:
                    # 정해진 수락 문장이 아니면 행동 연결 모델로 현재 의뢰와 한 번 더 대조합니다.
                    kind, selected, intent, confirm = "action", "CLARIFY", "action", True
        if kind in {"listen", "accept"}:
            offers = [row.id for row in self.choices() if self.content.choices.get(row.id, {}).get("intent") == "accept"
                      and self.content.choices[row.id].get("target_npc") == self.npc]
            undisclosed = [row["id"] for row in self._request_candidates()
                           if row["id"] not in self.engine.s.vars.get("request_disclosures", {})]
            if len(undisclosed) == 1:
                selected, intent = "offer:" + undisclosed[0], "listen"
            elif kind == "accept" and len(offers) == 1:
                selected = offers[0]
            else:
                # 설명을 아직 듣지 않은 수락은 대화를 이어 가며 보상·물품을 미리 지급하지 않습니다.
                selected = "TALK"
        if kind in {"action", "look"}:
            choices = self.choices()
            if self.npc:
                current = self.npc_cards()[self.npc]
                repeated = {self._approach(current), "talk:" + current["id"]}
                choices = [choice for choice in choices if choice.id not in repeated]
            locations = self.map_locations()
            meetings = [{"id": "meet:" + person["card_id"], "label": josa(person["name"], "을") + " 찾아가 이야기한다",
                         "destination": room["name"], "check": ""}
                        for room in locations for person in room["npcs"]
                        if person["can_meet"] and person["name"] != self.npc]
            travels = [{"id": "travel:" + room["id"], "label": room["name"] + "까지 이동한다",
                        "destination": room["name"], "target": room["name"], "operation": "travel", "check": ""}
                       for room in locations if room["reachable"] and not room["current"]]
            explicit_action = message.startswith("**") and message.endswith("**") and bool(message[2:-2].strip())
            action_rows = []
            for choice in choices:
                definition = self.content.choices.get(choice.id, {})
                action_rows.append({"id": choice.id, "label": choice.label, "check": choice.check_text,
                    **{key: public for key in ("interaction", "intent", "target_npc", "purpose", "target", "operation")
                       if key in definition and (public := self._public_text(definition[key])) is not None}})
            offers = [row for row in action_rows if row.get("intent") == "accept" and row.get("target_npc") == self.npc]
            blocked = []
            available_ids = {row["id"] for row in action_rows}
            _, public_paths = self._public_paths()
            for definition in self.content.choices.values():
                room_id = definition["room"]
                if (definition["id"] in available_ids or not definition.get("target")
                        or not definition.get("operation") or room_id not in public_paths):
                    continue
                if room_id == self.engine.s.room and not definition.get("blocked_reason"):
                    continue
                public = {key: self._public_text(definition[key]) for key in
                    ("id", "label", "purpose", "target", "operation", "blocked_reason") if key in definition}
                if any(value is None for value in public.values()):
                    continue
                blocked.append(public)
                if room_id != self.engine.s.room:
                    blocked[-1]["blocked_reason"] = "이 행동은 " + self._room_label(room_id) + "에서 할 수 있습니다. 먼저 그 장소로 이동해야 합니다."
                    next_id = "move:" + public_paths[room_id][0]
                else:
                    next_id = definition.get("next_action_id")
                if next_id in available_ids:
                    blocked[-1].update(next_action_id=next_id,
                        next_action_label=next(row["label"] for row in action_rows if row["id"] == next_id))
            surrounding = {"id": "look:surroundings", "label": "현재 장소의 주변 전체를 둘러본다",
                           "target": self.content.room_name(self.engine.s.room), "operation": "observe_surroundings"}
            data = {"npc": self.npc, "recent_dialogue": recent, "explicit_action": explicit_action,
                "available_actions": action_rows + meetings + travels + [surrounding], "current_offers": offers,
                "blocked_actions": blocked}
            mapper_system = (
                '현재 플레이어의 의도를 실제 가능한 행동 목록에 연결한다. JSON으로 반환한다: '
                '{"action_id":"현재 목록의 정확한 ID 또는 빈 문자열","intent":"action|accept|ask|hypothetical|joke|decline",'
                '"offer_id":"수락한 current_offers의 ID 또는 빈 문자열","blocked_action_id":"원하는 blocked_actions의 ID 또는 빈 문자열",'
                '"travel":true|false}. travel은 플레이어가 그 장소로 가거나 그 인물을 만나러 가겠다는 말일 때만 true다. '
                '대상 이름이 들어 있어도 그 대상에게 다른 행동(공격·선물·관찰 등)을 하는 말이면 false이고, 이동·만남 ID를 고르지 않는다. '
                'intent는 실행(action), 의뢰 수락(accept), 질문(ask), 가정(hypothetical), 농담(joke), 거절(decline)을 구분한다. '
                '대상·목적이 맞는 현재 목록의 ID를 선택하고, 수락한 의뢰는 offer_id, 조건이 막힌 행동은 blocked_action_id에 연결한다. '
                '일치하는 행동이나 의뢰가 없으면 해당 ID는 빈 문자열이다.\n현재 자료:\n'
                + json.dumps(data, ensure_ascii=False))
            mapped = self._explicit_public_navigation(message, locations) if kind == "action" else None
            if mapped is not None:
                navigation_resolution = {"source": "public_entity", "action_id": mapped["action_id"]}
            else:
                mapper_started = time.perf_counter()
                mapper_raw = self.api["generate_answer"]([{"role": "system", "content": mapper_system},
                    {"role": "user", "content": message}], max_new_tokens=160, sample=False).strip()
                mapper_seconds, mapper_calls = time.perf_counter() - mapper_started, 1
                mapped = read_object(mapper_raw)
            identifier, intent = mapped.get("action_id"), mapped.get("intent")
            allowed = ({choice.id for choice in choices} | {meeting["id"] for meeting in meetings}
                       | {travel["id"] for travel in travels} | {surrounding["id"]})
            selected = identifier if isinstance(identifier, str) and identifier in allowed else "CLARIFY"
            confirmed = confirm and intent == "accept" and identifier in {row["id"] for row in offers}
            if (isinstance(identifier, str) and not confirmed and (identifier.startswith("buy:")
                    or self.content.choices.get(identifier, {}).get("interaction") == "accept")):
                selected = "TALK" if self.npc else "CLARIFY"
                intent = "ask"
                blocked_action = {"id": identifier, "blocked_reason": "구매·의뢰 수락은 상품/수량 또는 수락 의사를 명확히 말한 뒤 실행합니다. 지금은 실행하지 않았습니다."}
            if (mapper_calls and isinstance(identifier, str) and self._changes_location(identifier)
                    and mapped.get("travel") is False):
                # 이름만 같고 가려는 말이 아니면(예: 그 인물을 공격) 이동하지 않고 즉흥 행동으로 넘깁니다.
                identifier, selected = "", "CLARIFY"
                blocked = [row for row in blocked if row["id"] != mapped.get("action_id")]
            if (mapper_calls and isinstance(identifier, str) and self._changes_location(identifier)
                    and not self.named(message, identifier, locations)):
                # 합법 ID라는 사실만으로는 요청한 목적지라는 보장이 없습니다.
                # 대상·방향 또는 현재 화면의 정확한 행동을 확인하지 못한 이동은
                # 모델이 다른 장소/방법으로 대체 실행하지 못하게 다시 선택받습니다.
                selected = "CLARIFY"
                blocked_action = {"id": identifier,
                    "blocked_reason": "이동할 대상과 방법을 확정하지 못했습니다. 지도나 현재 가능한 행동에서 정확히 골라 주세요. 위치는 바꾸지 않았습니다."}
                navigation_resolution = {"source": "unconfirmed_model_navigation", "rejected_action_id": identifier}
            # 찾아가서 묻겠다는 선언의 내포 질문은 이동 의도를 취소하지 않습니다.
            if request_imperative and not question_form and selected not in {"CLARIFY", "TALK"} and intent == "ask":
                intent = "action"
            if (kind == "action" and not question_form and intent == "ask"
                    and selected.startswith(("meet:", "travel:", "move:"))):
                intent = "action"
            if intent in {"action", "accept"} and blocked_action is None:
                matched_offer = [row["id"] for row in offers if row["id"] == mapped.get("offer_id")]
                if matched_offer or selected == "CLARIFY" and intent == "accept" and len(offers) == 1:
                    selected = matched_offer[0] if matched_offer else offers[0]["id"]
                    intent = "accept"
                if selected in {"CLARIFY", "look:surroundings"} and blocked_action is None:
                    blocked_action = next((row for row in blocked if row["id"] == mapped.get("blocked_action_id")), None)
                    if blocked_action is None:
                        blocked_action = next((row for row in blocked if row["id"] == identifier), None)
                    if blocked_action is not None:
                        selected = "CLARIFY"
            if not isinstance(intent, str) or intent not in {"action", "accept", "ask", "hypothetical", "joke", "decline"}:
                selected, intent = "CLARIFY", "action"
            elif intent not in {"action", "accept"}:
                # 질문이 아닌 행동 선언(예: 때린다)은 대화로 돌리지 않고 즉흥 행동으로 넘깁니다.
                acting = explicit_action or (kind == "action" and not question_form and intent != "ask")
                selected = ("CLARIFY" if acting and selected == "CLARIFY"
                            else "TALK" if self.npc and input_kind != "action" else "CLARIFY")
            if confirm and selected not in {row["id"] for row in offers}:
                kind, selected, intent, blocked_action = "social", "TALK", "inform", None
            if intent == "joke":
                info = state = False
            if selected == "look:surroundings":
                selected = "LOOK"
        uncertain = selected == "CLARIFY" and bool(self.npc) and kind not in {"action", "look"}
        if request_imperative and selected == "CLARIFY" and blocked_action is None and self.npc:
            selected, intent, info = "TALK", "ask", True
        if uncertain:
            # 분류만 불확실한 질문은 현재 인물과 확인합니다. 이 경로는 행동을 실행하지 않습니다.
            selected, intent = "TALK", "clarify"
            if classification_valid:
                info = state = True
        state = state or bool(state_topics)
        if (self.content.choices.get(selected, {}).get("interaction") == "accept"
                and not explicit_acceptance(message) and not confirm):
            blocked_action = {"id": selected, "blocked_reason": "수락 의사를 명확히 밝히지 않아 의뢰를 수락하지 않았습니다."}
            selected, intent = "CLARIFY", "ask"
        self.turn_intent, self.turn_needs_information, self.turn_needs_state = intent, info, state
        return selected, {"route": selected, "kind": kind, "raw_route": raw, "raw_mapper": mapper_raw,
            "classified_kind": classified_kind, "question_form": question_form,
            "information_request_override": information_override,
            "intent": intent, "needs_information": info, "needs_state": state, "state_topics": state_topics,
            "needs_services": classified.get("fact_scope") == "services" or classified.get("needs_services") is True,
            "fact_scope": classified.get("fact_scope") if classified.get("fact_scope") in
                {"world", "state", "services", "requirements", "conversation"} else "world",
            "blocked_action": blocked_action,
            "navigation_resolution": navigation_resolution,
            "request_imperative": request_imperative,
            "hostile": bool(self.npc) and classified.get("hostile") is True,
            "input_uncertain": uncertain,
            "model_calls": int(not action_input) + mapper_calls,
            "classification_calls": int(not action_input), "mapper_calls": mapper_calls,
            "preparation_seconds": round(preparation_seconds, 3),
            "classification_seconds": round(classification_seconds, 3), "mapper_seconds": round(mapper_seconds, 3),
            "seconds": round(time.perf_counter() - started, 3)}

    def send_speech(self, message):
        return self.send(message, input_kind="speech")

    def send_action(self, message):
        return self.send(message, input_kind="action")

    def send(self, message, input_kind=None):
        """현재 입력의 분류 기록이 다음 버튼 실행에 섞이지 않게 호출 동안만 연결합니다."""
        try:
            return self._send_body(message, input_kind)
        finally:
            self._active_route_diagnostics = None

    def _send_body(self, message, input_kind=None):
        if input_kind not in (None, "speech", "action"):
            raise ValueError("입력 종류는 말하기 또는 행동이어야 합니다.")
        if not isinstance(message, str):
            raise TypeError("입력은 문자열이어야 합니다.")
        message = message.strip()
        if not message or len(message) > 1200:
            raise ValueError("1~1200자로 말이나 행동을 입력하세요.")
        self._current_input_before = public_snapshot(self)
        current_stage("routing", detail="플레이어 입력 접수", player_input=message,
                      input_kind=input_kind, npc_name=self.npc)
        self.cancel_recommendations()
        turn_started = time.perf_counter()
        self._consume_suggestions()
        self.turn_intent = None
        self.turn_needs_information = self.turn_needs_state = False
        if message.startswith("**") and message.endswith("**") and message[2:-2].strip():
            input_kind = "action"
        self.last_input_kind = input_kind or "speech"
        self.messages.append({"role": "user", "content": message, "input_kind": self.last_input_kind,
                              "speaker_id": self.engine.hero.id, "speaker": self.engine.hero.name})
        if self.pending and input_kind != "speech" and message in {"굴린다", "굴려", "주사위 굴려", "실행", "확인", "네", "응"}:
            self.resolve_pending()
            return
        self.pending = None
        if message.startswith("/굴림 "):
            self.utility_dice(message[4:].strip())
            return
        if message.startswith("/행동 "):
            self.propose(message[4:].strip(), direct=True)
            return
        addressed = self._addressed_person(message)
        if addressed and not self._can_address(addressed[1]):
            text = "지금 이곳에서는 그 상대와 대화할 수 없습니다. 발견한 장소와 이동 경로를 확인해 주세요."
            if self._refusing(addressed[1]):
                text = self._refusal_text(addressed[1])
            self.messages.append({"role": "assistant", "content": text, "speaker": "", "kind": "narration"})
            self.last_status = "현재 장소의 대화 가능 여부를 확인했습니다."
            route_debug = {"kind": "locality_guard", "intent": "address", "model_calls": 0,
                           "target_card_id": addressed[1]["id"], "current_room": self.engine.s.room}
            self.debug = {"의도 해석": route_debug}
            self._record_turn_diagnostics("dialogue", message, {"npc_name": ""},
                {"text": text, "model_generated": False}, turn_started, route_debug=route_debug)
            self.refresh_suggestions()
            return
        if self.npc and not self._can_address(self.npc_cards().get(self.npc, {})):
            self.npc = ""  # 이전 장소의 대화 상대를 현재 화자로 이어 붙이지 않습니다.
        if addressed and addressed[0] != self.npc:
            self.talk_to(addressed[1]["id"])
        if message.startswith("/규칙 "):
            route, route_debug = "RULE", {"route": "RULE", "command": True}
        else:
            route, route_debug = self.route_message(message, input_kind=input_kind)
        route_debug.update(_turn_started=turn_started, _player_input=message,
                           input_before=deepcopy(self._current_input_before))
        current_stage("routing", detail="입력 경로 확인 완료", route=route,
                      elapsed_seconds=time.perf_counter() - turn_started,
                      routing_metadata={key: deepcopy(value) for key, value in route_debug.items()
                          if key in {"kind", "intent", "needs_information", "classification_calls", "mapper_calls",
                                     "classification_seconds", "mapper_seconds", "model_calls", "seconds"}})
        self._active_route_diagnostics = route_debug
        if route == "PREPARATION_INFO":
            self.plan_action(message, preview=True)
            return
        if route == "PLAN":
            if route_debug.get("descent_intent", {}).get("kind") == "clarify":
                self._controller_message(route_debug["descent_intent"]["reason"], origin="descent_not_executed")
            self.plan_action(message)
            return
        if route == "COMMIT_PLAN":
            try:
                self.execute_named_plan(message, route_debug["plan_style"], route_debug.get("method_id"))
            except ValueError as plan_error:
                self._controller_message(str(plan_error), origin="plan_not_committed", payload={"action_plan": self.action_plan_view()})
            return
        if route == "CATALOGUE":
            self.open_catalogue((route_debug.get("shopping") or {}).get("item_ids"))
            return
        if route == "PURCHASE":
            purchase = route_debug.get("shopping") or {}
            try:
                self.purchase_quantity(purchase["item_id"], purchase["quantity"])
            except ValueError as purchase_error:
                self._controller_message(str(purchase_error), origin="purchase_not_executed", payload={"requested_purchase": purchase})
            return
        if route_debug.get("blocked_action"):
            blocked = route_debug["blocked_action"]
            text = blocked["blocked_reason"]
            if blocked.get("next_action_id") in {choice.id for choice in self.choices()}:
                text += "\n\n다음 가능한 행동: " + blocked["next_action_label"]
                next_steps = [{"label": blocked["next_action_label"], "text": blocked["next_action_label"],
                               "action_id": blocked["next_action_id"], "source": "prerequisite"}]
            else:
                next_steps = []
            self.messages.append({"role": "assistant", "content": text})
            self.debug = {"의도 해석": route_debug}
            self.last_status = "선행 조건을 안내했습니다. 행동은 실행하지 않았습니다."
            # 미실행 턴에 직전 행동의 last_result를 다시 붙이지 않습니다.
            # 진단에서도 이번 요청의 위치·실행 ID가 실제 상태와 같아야 합니다.
            room = self.engine.s.room
            controller_event = {"event_id": None, "executed_action_ids": [],
                "state_after": self.rag_state(), "engine_delta": {
                    "executed_action_ids": [], "room_before": room, "room_after": room}}
            self._record_turn_diagnostics("action", message, {"npc_name": "", "controller_event": controller_event},
                {"text": text, "model_generated": False}, turn_started, route_debug=route_debug)
            self.refresh_suggestions(next_steps)
            if next_steps:
                # 이번에 요청한 행동의 선행 단계는 일반 장면 추천보다 우선합니다.
                self.suggestions = [self._suggestion_option(option) for option in next_steps]
            return
        if route.startswith("travel:"):
            self.debug = {"의도 해석": route_debug}
            self.travel_to(route[7:])
            return
        if route.startswith("meet:"):
            self.debug = {"의도 해석": route_debug}
            self.visit_npc(route[5:])
            return
        if route not in {"TALK", "LOOK", "RULE", "CLARIFY"}:
            self.debug = {"의도 해석": route_debug}
            # 목적지가 명확한 이동·대화 시작은 바로 진행합니다. 거래·판정은 확인을 유지합니다.
            harmless = route.startswith(("move:", "talk:", "npc:attack:")) or self.content.choices.get(route, {}).get("interaction") == "talk"
            definition = self.content.choices.get(route, {})
            acceptance = (route_debug.get("intent") == "accept" and definition.get("intent") == "accept"
                          and definition.get("target_npc") == self.npc)
            self._routed = message
            try:
                self.propose(route, direct=harmless or acceptance or input_kind == "action")
            finally:
                self._routed = None
            self.refresh_suggestions()
            return
        if route == "CLARIFY":
            context = self.scene_context()
            options = [person["label"] + "에게 말을 걸기" for person in context["people"]]
            options += [item["destination"] + " 쪽으로 가기" for item in context["exits"]]
            text = ("현재 가능한 행동과 연결되지 않아 실행하지 않았습니다. 지도나 가능한 행동에서 대상을 골라 주세요."
                    if route_debug.get("kind") in {"action", "look"} else
                    "어느 쪽으로 움직일까요?" if context["exits"] else "어떤 대상을 살피거나 말을 걸까요?")
            # 이미 실패한 같은 판정은 대상 불명 입력과 구별해 이유를 설명합니다.
            request_text = re.sub(r"[\W_]+", "", message).casefold()
            attempted = next((row for row in self.content.choices.values()
                if row["room"] == self.engine.s.room
                and re.sub(r"[\W_]+", "", row["label"]).casefold() == request_text), None)
            failed = bool(attempted and (attempted["id"], self.engine.hero.id) in self.engine.s.failed)
            if failed:
                text = "이미 실패한 판정입니다. 같은 조건에서 다시 굴릴 수 없습니다. 다른 방법을 선택해 주세요."
            elif (route_debug.get("kind") == "action" and not route_debug.get("navigation_resolution")
                    and not route_debug.get("blocked_action")):
                # 이동이 아닌 즉흥 행동은 거절하지 않고 상태를 바꾸지 않는 이야기로 풉니다.
                self.improvise(message, route_debug, turn_started)
                return
            if options:
                text += "\n\n" + " · ".join(options)
            self.messages.append({"role": "assistant", "content": text})
            self.debug = {"의도 해석": route_debug, "현재 장소": context}
            self.last_status = "대상을 확인합니다. 위치·물건·시간은 바꾸지 않았습니다."
            self.refresh_suggestions()
            return
        if route == "LOOK":
            self.debug = {"의도 해석": route_debug, "표시": "현재 장소의 공개 관찰 자료"}
            self.surroundings(message)
            return
        if route == "TALK" and not self.npc and not self.scene_focus_explicit:
            people = self.visible_people()
            refusing = [card for card in self.npc_cards().values() if self._refusing(card)]
            if refusing and not people:
                self._controller_message(self._refusal_text(refusing[0]), origin="npc_refusing",
                                         payload={"card_id": refusing[0]["id"]})
                self.refresh_suggestions()
                return
            if len(people) == 1:
                # 한 사람이 눈앞에 있으면 대화 선택 상자를 요구하지 않고 실제 만남부터 기록합니다.
                self.talk_to(people[0]["name"])
                route_debug["automatic_contact"] = people[0]["name"]
            elif len(people) > 1:
                self.messages.append({"role": "assistant", "content": "누구에게 말을 걸까요?\n\n" + " · ".join(person["label"] for person in people)})
                self.last_status = "현재 보이는 사람 중 대화할 상대를 확인합니다."
                self.debug = {"의도 해석": route_debug, "현재 장소": self.scene_context()}
                return
        route_debug["_turn_started"] = turn_started
        self._generate_dialogue(message, route, route_debug)

    def improvise(self, message, route_debug, started):
        """선택지에 없는 행동을 이야기로만 서술하고, 플레이어가 한 일로 기억에 남깁니다.
        소지품·돈·HP·위치·의뢰 기록은 바꾸지 않으며 NPC는 죽지 않습니다."""
        if "rest" in route_debug.get("state_topics", []):
            # 휴식은 엔진 규칙이 있는 행동이라 이야기로 넘기지 않고 지금 쉴 수 있는지 알립니다.
            self.resting(route_debug)
            return
        # 행동 선언이므로 상태 조회 화면(소지품·HP 표)으로 답하지 않습니다.
        route_debug["fact_scope"] = "world"
        record = self.engine.s.vars.setdefault("story_actions", [])
        record.append({"text": message, "room": self.content.room_name(self.engine.s.room),
                       "npc": self.npc or "", "scene": self.engine.s.scene})
        del record[:-12]
        route_debug.update(improvised=True, _turn_started=started)
        self._improvising = message
        self._attacks = self._count_attack() if route_debug.get("hostile") else 0
        try:
            self._generate_dialogue(message, "TALK", route_debug)
        finally:
            self._improvising = None
        if self._attacks >= 2:
            self._expel()
        self._attacks = 0

    def _count_attack(self):
        """현재 NPC에 대한 공격 횟수를 엔진의 인물 기록(vars['npcs'])에 쌓고 돌려줍니다."""
        card = self.npc_cards().get(self.npc)
        if not card:
            return 0
        record = self.engine.s.vars.setdefault("npcs", {}).setdefault(card["id"], {})
        record["attacks"] = record.get("attacks", 0) + 1
        record["attitude"] = "hostile"
        return record["attacks"]

    def _refusing(self, card):
        """이 장소에 있지만 내쫓은 뒤 아직 대화를 거부하는 인물인지 확인합니다."""
        record = self.engine.s.vars.get("npcs", {}).get(card["id"], {})
        return bool(self._person_present(card) and record.get("refusing"))

    def _refusal_text(self, card):
        """대화를 거부하는 인물에게 말을 걸었을 때 보여 줄 GM 서술입니다."""
        return josa(npc_name(card), "은") + " 당신을 외면한 채 대꾸하지 않는다. 다른 곳에 다녀온 뒤 다시 찾아가 보자."

    def _expel(self):
        """거듭 공격당한 NPC가 플레이어를 내쫓습니다. 들어온 곳으로 내보내고, 두 번 이동할 때까지 대화를 거부합니다.
        의뢰·선금·소지품은 그대로 둡니다."""
        card = self.npc_cards().get(self.npc)
        if not card:
            return
        record = self.engine.s.vars.setdefault("npcs", {}).setdefault(card["id"], {})
        moves = [choice.id for choice in self.choices() if choice.id.startswith("move:")]
        back = "move:" + str((self.engine.s.vars.get("arrival") or {}).get("from"))
        target = back if back in moves else (moves[0] if moves else None)
        # 모델 대사가 경고를 되풀이해도 내쫓김은 엔진이 실제로 실행하므로 GM 서술로 분명히 보여 줍니다.
        self.messages.append({"role": "assistant", "speaker": "", "kind": "narration",
                              "content": josa(npc_name(card), "이") + " 더는 참지 않고 당신을 밖으로 내몬다.",
                              "response_origin": "npc_expel"})
        self.npc = ""
        if target:
            self.propose(target, direct=True)
        # 이동한 뒤에 걸어야 방금의 내쫓김 이동이 거부 횟수에서 빠지지 않습니다.
        record["refusing"] = 2
        record["attacks"] = 1   # 다시 대화가 열려도 한 번 더 공격하면 바로 내쫓습니다.

    def resting(self, route_debug):
        """쉬겠다는 입력에 지금 가능한 휴식 선택지나 쉴 수 없는 이유를 엔진 기준으로 답합니다."""
        engine = self.engine
        rows = []
        for choice in self.choices():
            effects = self.content.choices.get(choice.id, {}).get("effects", [])
            if choice.id.startswith("rest:") or any("long_rest" in effect for effect in effects):
                rows.append(choice.label)
        here = self.content.rooms[engine.s.room].get("rest")
        if engine.s.combat:
            text = "전투 중에는 쉴 수 없습니다."
        elif rows:
            text = "지금 할 수 있는 휴식: " + " · ".join(rows) + "\n\n선택지에서 골라 주세요."
        elif here:
            text = "여기서는 쉴 수 있지만, 지금은 회복할 HP나 자원이 없어 쉴 필요가 없습니다."
        else:
            places = [self.content.room_name(room) for room in self.content.rooms
                      if self.content.rooms[room].get("rest") and room in engine.s.visited]
            text = "여기서는 쉴 수 없습니다."
            if places:
                text += " 들렀던 곳 중 쉴 수 있는 곳: " + " · ".join(places)
        self.messages.append({"role": "assistant", "content": text})
        self.debug = {"의도 해석": route_debug, "휴식 판단": text}
        self.last_status = "휴식 가능 여부를 확인했습니다. 시간·HP는 바꾸지 않았습니다."
        self.refresh_suggestions()

    def retryable_dialogue_turn_id(self):
        """실패 뒤 같은 대화·장소에 머물러 있을 때만 재시도 대상을 반환합니다."""
        failed = self._failed_dialogue
        if (not failed or self.pending or not self.turn_records
                or self.turn_records[-1]["turn_id"] != failed["turn_id"]
                or self.turn_records[-1].get("status") != "error"
                or failed["revision"] != self.revision or failed["room"] != self.engine.s.room
                or failed["npc"] != self.npc
                or failed["user_count"] != sum(row.get("role") == "user" for row in self.messages)):
            return None
        history = self.histories.get(failed["speaker"], [])
        if (not history or history[-1].get("role") != "user"
                or history[-1].get("content") != failed["message"]
                or history[-1].get("generation_status") != "failed"):
            return None
        return failed["turn_id"]

    def retry_failed_dialogue(self, expected_turn_id):
        """사용자 질문을 다시 추가하거나 엔진 행동을 재실행하지 않고 답변만 재시도합니다."""
        if type(expected_turn_id) is not int or self.retryable_dialogue_turn_id() != expected_turn_id:
            raise ValueError("현재 대화에서 실패한 답변만 다시 받을 수 있습니다.")
        failed = deepcopy(self._failed_dialogue)
        self.cancel_recommendations()
        self.last_input_kind = failed["input_kind"]
        route_debug = failed["route_debug"]
        route_debug.update(_turn_started=time.perf_counter(), _player_input=failed["message"],
            retry_of_turn_id=expected_turn_id, seconds=0.0, classification_seconds=0.0,
            mapper_seconds=0.0, model_calls=0, classification_calls=0, mapper_calls=0)
        once_key = failed.get("suggestion_once_key")
        previous_improvising = getattr(self, "_improvising", None)
        if route_debug.get("improvised"):
            self._improvising = failed["message"]
        try:
            result = self._generate_dialogue(failed["message"], failed["route"], route_debug)
        except Exception:
            if once_key and self._failed_dialogue is not None:
                self._failed_dialogue["suggestion_once_key"] = once_key
            raise
        finally:
            self._improvising = previous_improvising
        if once_key:
            groups = self.engine.s.vars.setdefault("used_suggestion_groups", [])
            if once_key not in groups:
                groups.append(once_key)
        return result

    def _generate_dialogue(self, message, route, route_debug):
        """질문은 생성 전에 보존하고, 성공한 답변만 대화 이력에 추가합니다."""
        started = time.perf_counter()
        speaker = "" if route == "RULE" else self.npc
        if speaker in self.npc_cards():
            self._notice_person(speaker)   # 대화하면 그 사람을 살피는 행동이 열린다
        history = self.histories.setdefault(speaker, [])
        retry = route_debug.get("retry_of_turn_id") is not None
        reuse = (retry and history and history[-1].get("role") == "user"
            and history[-1].get("content") == message and history[-1].get("generation_status") == "failed")
        if reuse:
            user_record = history[-1]
        else:
            user_record = {"role": "user", "content": message, "input_kind": self.last_input_kind or "speech",
                "speaker_id": self.engine.hero.id, "speaker": self.engine.hero.name, "dialogue_turn": True, **self.here()}
            history.append(user_record)
        user_record["generation_status"] = "pending"
        # 현재 질문은 payload.player_input으로 한 번 전달하고, 이력에는 그 이전 발언만 둡니다.
        captured = {"user_record": user_record, "history_before": deepcopy(history[:-1])}
        try:
            self._generate_dialogue_body(message, route, route_debug, captured)
        except Exception as error:
            user_record["generation_status"] = "completed" if captured.get("blocks") else "failed"
            self._record_turn_diagnostics("dialogue", message, captured.get("payload"),
                captured.get("result"), started, route_debug=route_debug,
                blocks=captured.get("blocks"), error=error, history=captured["history_before"])
            self._failed_dialogue = ({"turn_id": self.turn_records[-1]["turn_id"], "message": message,
                "speaker": speaker, "npc": self.npc, "room": self.engine.s.room, "revision": self.revision,
                "input_kind": self.last_input_kind or "speech", "route": route, "route_debug": deepcopy(route_debug),
                "user_count": sum(row.get("role") == "user" for row in self.messages)}
                if user_record["generation_status"] == "failed" else None)
            raise
        user_record["generation_status"] = "completed"
        self._failed_dialogue = None
        self._record_turn_diagnostics("dialogue", message, captured.get("payload"),
            captured.get("result"), started, route_debug=route_debug, blocks=captured.get("blocks"),
            history=captured["history_before"])
        if self._pending_recommendation is not None:
            self._pending_recommendation["diagnostic_turn_id"] = self.turn_records[-1]["turn_id"]

    def _generate_dialogue_body(self, message, route, route_debug, captured):
        if not self.api:
            raise RuntimeError("대화 모델이 연결되지 않았습니다.")
        started = time.perf_counter()
        speaker = "" if route == "RULE" else self.npc
        if speaker and not self._can_address(self.npc_cards().get(speaker, {})):
            raise ValueError("현재 장소에서 대화할 수 없는 상대입니다.")
        history = self.histories.setdefault(speaker, [])
        model_history = captured["history_before"]
        recommendation_history = deepcopy(model_history)
        payload = deepcopy(covered_handoff(self.api["get_handoff"], message, self.rag_state(),
            npc_name=speaker, history=model_history,
            enabled=route == "TALK" and route_debug.get("fact_scope", "world") == "world"))
        payload = project_scenario_handoff(payload, self.engine)
        if payload.get("query_coverage"):
            self.turn_needs_information = True
            route_debug["needs_information"] = True
        captured["payload"] = payload
        payload.update(response_contract="game_turn", recommendations_in_router=True, state_snapshot_complete=True,
            suggestion_count=1, turn_intent=self.turn_intent, needs_state=self.turn_needs_state,
            needs_information=bool(self.turn_needs_information))
        payload["needs_services"] = route_debug.get("needs_services") is True
        payload["fact_scope"] = route_debug.get("fact_scope", "world")
        payload["available_actions"] = [{"id": choice.id, "label": choice.label, "check": choice.check_text}
            for choice in self.choices() if not choice.id.startswith("npc:attack:")]
        payload["scene_context"] = self.scene_context()
        payload["place_events"] = self.lately()
        payload["progression_options"] = self.progression_options()
        payload["story_progression"] = self.progression_context()
        payload["reference_required"] = bool(self.turn_needs_information
            or payload["story_progression"]["reference_required"])
        payload["confirmed_offer"] = self._confirmed_offer(speaker)
        payload["player_snapshot"] = player_snapshot(self.engine)
        payload["model_state"] = model_state(self.engine, payload["player_snapshot"])
        payload["actor_context"] = ({"name": speaker, "card_id": self.npc_cards()[speaker]["id"]}
                                    if speaker in self.npc_cards() else {})
        payload["allowed_speakers"] = self.allowed_speakers()
        payload.update(self._conversation_context_fields(speaker))
        payload["dialogue_state"] = self.dialogue_state(speaker)
        payload["available_checks"] = [{"id": row.id, "label": row.label, "check": row.check_text}
            for row in self.choices() if self.content.choices.get(row.id, {}).get("check")]
        payload["response_mode"] = "rule_explanation" if route == "RULE" else "npc_dialogue" if speaker else "scene_dialogue"
        payload["interaction_context"] = self.interaction_context(speaker)
        payload["dialogue_affordances"] = self.dialogue_affordances()
        payload["input_uncertain"] = bool(route_debug.get("input_uncertain"))
        payload["state_topics"] = list(route_debug.get("state_topics", []))
        payload["reply_format"] = "natural_text"
        # 검색 순위를 유지하고 본문은 엔진이 확인한 공개 보기로 전달합니다.
        memory_hits = 0
        context_seconds = time.perf_counter() - started
        scope = payload.get("fact_scope")
        if scope in {"services", "requirements", "state"}:
            # 가능 여부·가격·수량·실행 조건은 엔진의 조회 결과입니다. 모델의
            # 그럴듯한 약속으로 바뀌지 않게 기존 시스템 정보 표시 경로를 사용합니다.
            result = {"text": self.confirmed_information(scope), "response_format": "engine_state",
                "response_origin": "confirmed_current_information", "model_generated": False,
                "generation_seconds": 0.0, "input_tokens": 0, "output_tokens": 0,
                "engine_state_topics": [scope], "stage_metrics": [], "payload": payload}
        else:
            result = self.api["generate_from_handoff"](payload, history=model_history, npc_name=speaker,
                                                      engine_result=self.last_result)
        captured["result"] = result
        current_stage("validation", detail="생성 결과와 확정 상태 표시 확인",
                      response_origin=result.get("response_origin"))
        engine_only = result.get("response_format") == "engine_state"
        state_display = ""
        explicit_state = (route_debug.get("kind") == "state" and self.turn_needs_state
            and bool(payload["state_topics"]) and all(isinstance(topic, str)
                and topic in {"money", "items", "hp", "rest", "resources"}
                for topic in payload["state_topics"]))
        if explicit_state and not engine_only and callable(self.api.get("format_confirmed_state")):
            state_display = self.api["format_confirmed_state"](payload, engine_result=self.last_result, npc_name=speaker)
        self.last_generation_seconds = result["generation_seconds"]
        slow, ending = self.last_generation_seconds > 6, self.turn_intent in {"decline", "farewell"}
        has_undisclosed = any(row["id"] not in self.engine.s.vars.get("request_disclosures", {})
                             for row in self._request_candidates(speaker))
        can_recommend = (speaker and not engine_only and not self.turn_needs_state and not ending and not has_undisclosed
                         and callable(self.api.get("generate_followup_question")))
        followup = {"called": False, "seconds": 0.0, "wall_seconds": 0.0,
                    "reason": "deferred" if can_recommend else "state_uses_engine_choices" if engine_only or self.turn_needs_state else "ending" if ending else "not_npc" if not speaker else "api_unavailable"}
        recommendations = []
        result["suggestions"] = [row["text"] for row in recommendations if not row.get("action_id")]
        turn = sum(row.get("role") == "user" for row in history)
        if not engine_only:
            blocks = self._append_model_response(result, speaker)
            captured["blocks"] = blocks
            history.append({"role": "assistant", "content": "\n\n".join(row["text"] for row in blocks),
                            "conversation_milestone": result.get("conversation_milestone", False),
                            "blocks": deepcopy(blocks), "suggestions": result["suggestions"], "memory_turn": turn,
                            "speaker_id": blocks[0]["speaker_id"] if len(blocks) == 1 else None,
                            "speaker": blocks[0]["speaker"] if len(blocks) == 1 else "", **self.here()})
        if state_display:
            # 확정 상태는 게임 시스템의 표시이며 NPC가 했던 발언으로 저장하지 않습니다.
            self.messages.append({"role": "assistant", "content": state_display, "speaker": ""})
        if engine_only:
            self.messages.append({"role": "assistant", "content": result["text"],
                                  "kind": "narration", "speaker_id": None, "speaker": ""})
        captured["user_record"]["generation_status"] = "completed"
        save_history = self.api.get("save_dialogue_history")
        if callable(save_history):
            save_history(self.memory_session, speaker, history)
        route_debug = dict(route_debug)
        route_seconds = route_debug.get("seconds", 0)
        turn_started = route_debug.pop("_turn_started", started - route_seconds)
        elapsed, total = time.perf_counter() - started, time.perf_counter() - turn_started
        timings = {"input_seconds": route_seconds, "context_seconds": round(context_seconds, 3),
            "scope_classification_seconds": route_debug.get("classification_seconds", 0),
            "action_mapper_seconds": route_debug.get("mapper_seconds", 0),
            "body_generation_seconds": result["generation_seconds"], "followup_seconds": followup.get("seconds", 0),
            "followup_wall_seconds": round(followup["wall_seconds"], 3), "dialogue_seconds": round(elapsed, 3),
            "total_seconds": round(total, 3)}
        calls = {"generate_answer": route_debug.get("model_calls", 0),
                 "get_handoff": (payload.get("query_coverage") or {}).get("call_count", 1),
                 "scope_classification": route_debug.get("classification_calls", 0),
                 "action_mapper": route_debug.get("mapper_calls", 0),
                 "add_memory_context": 0, "generate_from_handoff": int(not engine_only),
                 "body_model_generation": len(result.get("stage_metrics", [])), "generate_followup_question": int(followup["called"])}
        self.debug = {"의도 해석": route_debug, "입력·검색": payload,
            "생성": json.loads(self.api["generation_for_display"](result)), "후속 질문": followup,
            "처리 시간": timings, "호출 수": calls, "사건": self.last_result, "추천": recommendations}
        if state_display:
            self.debug["현재 상태 표시"] = state_display
        self.debug["생성"]["표시된 본문 종류"] = "엔진 상태" if engine_only else "NPC 대사"
        self.debug["생성"]["모델 초안 대체 범위"] = result.get("engine_state_topics", [])
        self.refresh_suggestions(recommendations, player_message=message)
        self.last_status = (f"전체 {total:.2f}초 / 입력 분류 {route_debug.get('classification_seconds', 0):.2f}초 / "
            f"행동 연결 {route_debug.get('mapper_seconds', 0):.2f}초 / 검색·자료 {context_seconds:.2f}초 / "
            f"답변 생성 {result['generation_seconds']:.2f}초 / 후속 질문 {followup.get('seconds', 0):.2f}초 / 기억 {memory_hits}개")
        self.revision += 1
        if can_recommend:
            self._recommendation_cancel = CancellationEvent()
            self._active_recommendation_job_id = token_urlsafe(12)
            count = 1 if slow else 2
            job_payload = deepcopy(result["payload"])
            job_payload["suggestion_count"] = count
            self._pending_recommendation = {
                "job_id": self._active_recommendation_job_id,
                "game_id": self._game_id, "history_epoch": self._history_epoch,
                "epoch": self._recommendation_epoch, "revision": self.revision,
                "speaker": speaker, "room": self.engine.s.room,
                "player_message": message, "payload": job_payload, "reply": result["text"],
                "history": recommendation_history, "memory_turn": turn, "count": count,
                "queued_at": time.perf_counter(), "cancel_event": self._recommendation_cancel}

    def save_data(self):
        """실행 코드 없이 JSON 값만 저장합니다. 주사위 RNG도 보존합니다."""
        return {"schema": "trpg_game_save_1", "state": _jsonable(asdict(self.engine.s)),
                "rng": _jsonable(self.engine.dice.rng.getstate()), "npc": self.npc,
                "scene_focus_explicit": self.scene_focus_explicit,
                "histories": deepcopy(self.histories), "messages": deepcopy(self.messages),
                "audit": self.audit[-200:], "revision": self.revision,
                "pending_choice": deepcopy(self.pending) if self.pending and self.pending.get("type") == "choice" else None,
                "turn_records": deepcopy(self.turn_records), "diagnostics_meta": deepcopy(self.diagnostics_meta),
                "disclosure_obligations": deepcopy(self.disclosure_obligations),
                "transaction_ledger": deepcopy(self.transaction_ledger)}

    def restore_data(self, data):
        if not isinstance(data, dict) or data.get("schema") != "trpg_game_save_1":
            raise ValueError("지원하지 않는 저장 파일입니다.")
        # 값을 모두 확인한 뒤에만 현재 게임을 바꿉니다. int 변환을 나중에 하면
        # 손상된 revision을 거절하면서 위치·대화만 이미 적용되는 문제가 생깁니다.
        revision = data.get("revision", 0)
        if type(revision) is not int or revision < 0:
            raise ValueError("저장된 변경 번호가 올바르지 않습니다.")
        obligations = deepcopy(data.get("disclosure_obligations", []))
        if not isinstance(obligations, list) or len(obligations) > 2000:
            raise ValueError("공개 내용의 전달 기록이 올바르지 않습니다.")
        seen_disclosures = set()
        for row in obligations:
            card = self.content.cards.get(row.get("source_card_id"), {}) if isinstance(row, dict) else {}
            if (not card or card.get("kind") in {"secret", "npc", "desc"} or not card.get("player_text")
                    or not isinstance(row.get("id"), str) or row["id"] in seen_disclosures
                    or row.get("status") not in {"pending", "displayed"}
                    or row.get("original_public_text") != card.get("player_text")
                    or not isinstance(row.get("public_text"), str)):
                raise ValueError("공개 내용의 원문·상태 기록이 일치하지 않습니다.")
            seen_disclosures.add(row["id"])
        saved_npc, saved_audit = data.get("npc", ""), data.get("audit", [])
        if not isinstance(saved_npc, str) or not isinstance(saved_audit, list):
            raise ValueError("대화 상대·활동 기록이 올바르지 않습니다.")
        scene_focus = data.get("scene_focus_explicit", False)
        if type(scene_focus) is not bool:
            raise ValueError("대화 대상 저장 형식이 올바르지 않습니다.")
        if not isinstance(data.get("state"), dict):
            raise ValueError("저장된 게임 상태가 올바르지 않습니다.")
        # 이전 장면3 상태는 사본에서만 이관합니다. 원본 저장 자료와 현재 게임은
        # 모든 검증이 끝나기 전까지 바꾸지 않습니다.
        raw = migrate_scene3_state(data["state"])
        if raw.get("room") not in self.content.rooms or raw.get("gold_cp", -1) < 0:
            raise ValueError("장소·금액이 올바르지 않습니다.")
        if not isinstance(raw.get("vars", {}), dict):
            raise ValueError("진행 기록이 올바르지 않습니다.")
        campaign_dialogues = raw.get("vars", {}).get("campaign_dialogues", [])
        if (not isinstance(campaign_dialogues, list)
                or any(not isinstance(value, str) or value not in CONVERSATION_MILESTONES
                       for value in campaign_dialogues)):
            raise ValueError("초반 대화 진행 기록이 올바르지 않습니다.")
        introductions = raw.get("vars", {}).get("campaign_introductions", {})
        if not isinstance(introductions, dict):
            raise ValueError("소개 완료 기록이 올바르지 않습니다.")
        for target_id, receipt in introductions.items():
            if (target_id not in INTRODUCTION_SOURCES or not isinstance(receipt, dict)
                    or receipt.get("target_npc_id") != target_id
                    or not (receipt.get("source_npc_id") == INTRODUCTION_SOURCES[target_id]
                        or receipt.get("source_kind") == "engine_observation"
                        and target_id in OBSERVATION_INTRODUCTIONS.get(receipt.get("source_action_id"), ())
                        and receipt.get("source_action_id") in raw.get("done", [])
                        and receipt.get("source_room_id") == self.content.choices.get(receipt.get("source_action_id"), {}).get("room")
                        and receipt.get("source_room_id") in raw.get("visited", [])
                        and receipt.get("performer_id") in [row.get("id") for row in raw.get("party", []) if isinstance(row, dict)])
                    or receipt.get("room_id") not in {*self.content.rooms, *MARKET_SPACES}
                    or type(receipt.get("message_index")) is not int
                    or receipt["message_index"] < 0):
                raise ValueError("소개 완료 항목이 올바르지 않습니다.")
        conversations = raw.get("vars", {}).get("campaign_dialogues", [])
        if (not isinstance(conversations, list) or any(not isinstance(value, str)
                or value not in CONVERSATION_MILESTONES for value in conversations)):
            raise ValueError("초반 대화 진행 기록이 올바르지 않습니다.")
        discovery = raw.get("vars", {}).get("discovery") if isinstance(raw.get("vars"), dict) else None
        if discovery is not None and (not isinstance(discovery, dict)
                or any(not isinstance(discovery.get(key, []), list) or any(
                    not isinstance(value, str) or value not in allowed for value in discovery.get(key, []))
                    for key, allowed in (("rooms", self.content.rooms),
                        ("npcs", {card["id"] for card in self.npc_cards().values()})))
                or not isinstance(discovery.get("paths", {}), dict)
                or any(room not in self.content.rooms or not isinstance(label, str) or len(label) > 200
                       for room, label in discovery.get("paths", {}).items())):
            raise ValueError("발견 기록이 올바르지 않습니다.")
        if not isinstance(raw.get("party"), list) or len(raw["party"]) != 1:
            raise ValueError("저장 파일에는 플레이어 캐릭터 한 명이 필요합니다.")
        char = raw["party"][0]
        if char.get("id") not in {c[0] for c in self.content.characters()}:
            raise ValueError("알 수 없는 캐릭터입니다.")
        if char.get("cls") not in {"fighter", "rogue", "cleric", "wizard"}:
            raise ValueError("알 수 없는 직업입니다.")
        if not isinstance(char.get("abilities"), dict) or set(char["abilities"]) != set(ABILITY_KO):
            raise ValueError("능력치가 올바르지 않습니다.")
        if not 0 <= char.get("hp", -1) <= char.get("hp_max", 0) or char.get("hp_max", 0) > 10000:
            raise ValueError("HP가 올바르지 않습니다.")
        inventory = raw.get("inventory", {})
        if not isinstance(inventory, dict) or any(k not in self.content.items or type(v) is not int or not 0 <= v <= 9999 for k, v in inventory.items()):
            raise ValueError("소지품이 올바르지 않습니다.")
        progress = raw.get("vars", {})
        # 장착 정보는 소유량과 일치해야 합니다. 착용과 동조는 별개이며, 실제
        # 효과는 엔진이 소유·장착·동조 조건을 모두 확인한 뒤 계산합니다.
        preview = getattr(self.content, "campaign_chapter_source", None) == "scenario_rag_preview"
        if type(char.get("shield")) is not bool:
            raise ValueError("방패의 장착 상태가 올바르지 않습니다.")
        weapons = char.get("weapons", [])
        if (not isinstance(weapons, list) or any(not isinstance(wid, str)
                or wid not in self.content.rules["weapons"] for wid in weapons)
                or len(set(weapons)) != len(weapons)
                or "mace_plus1" in weapons and (not preview or inventory.get("mace_plus1", 0) < 1)):
            raise ValueError("실제 소유·정의와 무기의 준비 기록이 일치하지 않습니다.")
        penalties = char.get("weapon_penalty", {})
        if not isinstance(penalties, dict) or ("mace_plus1" in penalties
                and (type(penalties["mace_plus1"]) is not int or penalties["mace_plus1"] != 0)):
            raise ValueError("마법 철퇴의 부식 기록이 올바르지 않습니다.")
        loadout = progress.get("magic_loadout", {})
        if not isinstance(loadout, dict) or set(loadout) - {"shield", "cloak"}:
            raise ValueError("마법 물품의 장착 슬롯이 올바르지 않습니다.")
        for slot, allowed_items in (("shield", {"shield_plus1"}),
                                    ("cloak", {"cloak_elvenkind", "cloak_protection"})):
            item = loadout.get(slot)
            if item is not None and (not isinstance(item, str) or item not in allowed_items
                    or not preview or inventory.get(item, 0) < 1
                    or slot == "shield" and char["shield"] is not True):
                raise ValueError("마법 물품의 소유량과 장착 슬롯이 일치하지 않습니다.")
        level = char.get("level")
        table = self.content.rules["class_levels"].get(char["cls"], {})
        if type(level) is not int or str(level) not in table:
            raise ValueError("저장된 직업·레벨의 자원 표를 확인할 수 없습니다.")
        resources = char.get("resources", {})
        maximum_slots = table[str(level)].get("slots", [])
        slots = resources.get("slots", []) if isinstance(resources, dict) else None
        if (not isinstance(slots, list) or len(slots) != len(maximum_slots)
                or any(type(n) is not int or not 0 <= n <= limit
                       for n, limit in zip(slots, maximum_slots))):
            raise ValueError("주문 슬롯은 해당 직업·레벨의 실제 최대치 안에 있어야 합니다.")
        attuned = progress.get("attuned_items", [])
        if (not isinstance(attuned, list) or len(attuned) > 3
                or any(not isinstance(item, str) for item in attuned)
                or len(set(attuned)) != len(attuned)
                or any(not self.content.items.get(item, {}).get("attunement_required")
                       or inventory.get(item, 0) < 1 for item in attuned)):
            raise ValueError("마법 물품의 동조 기록이 올바르지 않습니다.")
        if "pearl_power" in attuned and (not preview or not isinstance(char.get("spellcasting"), str)
                or char["spellcasting"] not in ABILITY_KO
                or not (char.get("cantrips") or char.get("spells"))):
            raise ValueError("마력의 진주는 실제 주문 사용자만 동조할 수 있습니다.")
        if not preview and any(item in attuned for item in ("cloak_elvenkind", "cloak_protection")):
            raise ValueError("후속 장면의 동조 기록은 같은 장면 공급자에서 복원해야 합니다.")
        if type(raw.get("minutes")) is not int or raw["minutes"] < 0:
            raise ValueError("게임의 경과 시간이 올바르지 않습니다.")
        for key in ("periapt_health_recharge_at", "pearl_power_recharge_at", "next_dawn_minute"):
            if key in progress and (type(progress[key]) is not int or progress[key] < 0):
                raise ValueError("마법 물품의 재충전 시간이 올바르지 않습니다.")
        if "world_dawn_offset_minutes" in progress and type(progress["world_dawn_offset_minutes"]) is not int:
            raise ValueError("세계 시계의 새벽 기준이 올바르지 않습니다.")
        clock = progress.get("world_clock", {})
        if not isinstance(clock, dict):
            raise ValueError("세계 시계가 올바르지 않습니다.")
        for hour in ([progress["world_hour"]] if "world_hour" in progress else []) + ([clock["hour"]] if "hour" in clock else []):
            if type(hour) not in (int, float) or not math.isfinite(hour) or not 0 <= hour < 24:
                raise ValueError("세계 시계의 시간이 올바르지 않습니다.")
        if "minute" in clock and (type(clock["minute"]) is not int or not 0 <= clock["minute"] < 60):
            raise ValueError("세계 시계의 분이 올바르지 않습니다.")
        allowed = {f.name for f in fields(GameState)}
        if set(raw)-allowed:
            raise ValueError("알 수 없는 저장 상태 필드가 있습니다.")
        raw["party"] = [Character(**char)]
        for key in ["flags", "visited", "done", "once_done"]:
            raw[key] = set(raw.get(key, []))
        raw["failed"] = {tuple(x) for x in raw.get("failed", [])}
        state = GameState(**raw)
        candidate = GameEngine(content=deepcopy(self.content), char_id=char["id"])
        candidate.s = state
        candidate._validate_chapter_doll_state()
        candidate._public_observation_messages = data.get("messages", [])
        observed_entries, observed_report = public_room_entry_observations(candidate, current_room_only=False,
                                                                         include_choice_says=True)
        if observed_report["invalid_records"]:
            raise ValueError("저장된 장소 관찰 원장이 올바르지 않습니다.")
        saved_messages = data.get("messages", [])
        for observation in observed_entries:
            index = observation["message_index"]
            message = saved_messages[index] if isinstance(saved_messages, list) and index < len(saved_messages) else None
            if (not isinstance(message, dict) or message.get("role") != "assistant"
                    or not isinstance(message.get("content"), str)
                    or hashlib.sha256(message["content"].encode("utf-8")).hexdigest() != observation["display_sha256"]
                    or observation["public_text"] not in message["content"]):
                raise ValueError("저장된 장소 관찰의 실제 표시 기록을 확인할 수 없습니다.")
        if not isinstance(state.deferred, dict):
            raise ValueError("지연 공개 기록이 올바르지 않습니다.")
        for obligation in obligations:
            card_id = obligation["source_card_id"]
            if candidate.hero.id not in state.shown.get(card_id, []):
                raise ValueError("알지 못하는 카드의 전달 기록이 있습니다.")
            if obligation["status"] == "pending":
                # 구버전 원장은 조건부 부분까지 player_text 전체를 보관했다.
                # 아직 deferred에 남은 부분은 조건이 바뀌어도 실제 공개 전까지 뺀다.
                public, _ = candidate._view_text(card_id)
                for deferred in state.deferred.values():
                    if (isinstance(deferred, dict) and deferred.get("card") == card_id
                            and isinstance(deferred.get("part"), str)):
                        public = public.replace(deferred["part"], "")
                safe = present_world_observation(candidate, public.strip(), source_kind="card", source_id=card_id)
                body = re.sub(r"^\[[^\]\n]+\](?:\s*\([^)]*\))?\s*", "", obligation["public_text"]).strip()
                if not body or body not in safe:
                    obligation["public_text"] = safe
        migration_events = []
        if state.vars.pop("scene3_level_upgrade_pending", False) is True:
            migration_events = candidate._level_up(candidate.hero, 2)
        if state.pending and state.pending.get("type") == "inspire":
            check = self.content.choices.get(state.pending.get("choice"), {}).get("check")
            actor = next((member for member in state.party if member.id == state.pending.get("actor")), None)
            if not check or actor is None:
                raise ValueError("저장된 재굴림 대상을 확인할 수 없습니다.")
            candidate.selected_check(actor, check, state.pending.get("method_index"))
        # 저장 파일을 일부만 적용하지 않도록 먼저 구조와 RNG를 검사합니다.
        dice = Dice()
        dice.rng.setstate(_tuples(data["rng"]))
        candidate.dice = dice
        histories = data.get("histories", {})
        if not isinstance(histories, dict) or any(not isinstance(v, list) for v in histories.values()):
            raise ValueError("대화 이력이 올바르지 않습니다.")
        for records in [*histories.values(), data.get("messages", [])]:
            if not isinstance(records, list) or any(not isinstance(m, dict) or m.get("role") not in {"user", "assistant"}
                or not isinstance(m.get("content"), str) or len(m["content"]) > 20000 for m in records):
                raise ValueError("대화 메시지가 올바르지 않습니다.")
        transaction_ledger = restore_ledger(data.get("transaction_ledger"), state.log)
        # 예전 저장 파일에는 진단 필드가 없습니다. 새 기록은 개수 제한 없이 복원합니다.
        turn_records = deepcopy(data.get("turn_records", []))
        diagnostics_meta = deepcopy(data.get("diagnostics_meta", self.diagnostics_meta))
        if not isinstance(turn_records, list) or not isinstance(diagnostics_meta, dict):
            raise ValueError("턴별 진단 기록이 올바르지 않습니다.")
        previous_id = 0
        for record in turn_records:
            if (not isinstance(record, dict) or type(record.get("turn_id")) is not int
                    or record["turn_id"] <= previous_id or record.get("kind") not in {"action", "dialogue"}
                    or record.get("status") not in {"completed", "error"}
                    or any(not isinstance(record.get(key), dict) for key in
                           ("input", "timing", "tokens", "output", "engine"))
                    or not isinstance(record.get("input", {}).get("text"), str)
                    or not isinstance(record.get("sources_public"), list)):
                raise ValueError("턴별 진단 항목이 올바르지 않습니다.")
            previous_id = record["turn_id"]
        try:
            json.dumps({"records": turn_records, "meta": diagnostics_meta}, allow_nan=False)
        except (TypeError, ValueError, RecursionError) as error:
            raise ValueError("진단 기록은 유효한 JSON 값이어야 합니다.") from error
        # 굴리기 전의 선택과 방법도 후보 엔진에서 검사합니다. 현재 엔진은 건드리지 않습니다.
        pending = deepcopy(data.get("pending_choice"))
        pending_migrated = False
        if pending is not None:
            if not isinstance(pending, dict) or pending.get("type") != "choice":
                raise ValueError("저장된 행동 확인 형식이 올바르지 않습니다.")
            if migrate_scene3_choice_id(pending.get("choice")) != pending.get("choice"):
                # 아직 굴리지 않은 구버전 제안은 달라진 행동의 실행 동의가 아닙니다.
                # 이미 굴린 영감 대기는 state.pending의 원래 판정을 그대로 보존합니다.
                pending, pending_migrated = None, True
        if pending is not None:
            choice = self.content.choices.get(pending.get("choice"), {})
            views = {row.id: row for row in candidate.available_choices()}
            view = views.get(pending.get("choice"))
            actor_id = pending.get("actor_id", state.party[0].id)
            if view is None or state.pending:
                raise ValueError("저장된 판정을 현재 상태에서 실행할 수 없습니다.")
            # 무판정 이동 확인은 actors가 비어 있습니다. 실제 판정일 때만
            # 판정 참여자 목록을 검사하고, 모든 경우에는 파티의 실제 인물을 요구합니다.
            try:
                actor = state.member(actor_id)
            except (KeyError, ValueError, StopIteration, TypeError) as error:
                raise ValueError("저장된 행동의 수행자를 확인할 수 없습니다.") from error
            if actor is None or (view.actors and actor_id not in view.actors):
                raise ValueError("저장된 행동의 수행자가 현재 조건에 맞지 않습니다.")
            if choice.get("check"):
                if actor_id not in view.actors:
                    raise ValueError("저장된 판정에 참여할 수 없는 수행자입니다.")
                candidate.selected_check(actor, choice["check"], pending.get("method_index"))
            pending["revision"] = revision + 1
        # 새 대화 메모리를 준비하지 못한 경우에는 현재 게임과 되돌리기 이력을
        # 그대로 유지합니다. 외부 메모리 교체를 게임 상태 적용 뒤에 시도하지 않습니다.
        prepared_memory_session = None
        previous_memory_session = self.memory_session
        if self.api:
            prepared_memory_session = self.api["create_memory_session"]()
            try:
                save_history = self.api.get("save_dialogue_history")
                if callable(save_history):
                    for speaker, history in histories.items():
                        save_history(prepared_memory_session, speaker, deepcopy(history))
            except Exception:
                try:
                    self.api["close_memory_session"](prepared_memory_session)
                except Exception:
                    pass
                raise
        self.cancel_recommendations()
        # 유효성 검사를 모두 통과한 불러오기만 새 이력으로 전환합니다.
        # 이전 캐릭터의 기록과 오래된 UI의 체크포인트 ID를 재사용하지 않습니다.
        self._game_id = token_urlsafe(12)
        self._history_epoch += 1
        self._developer_snapshots = []
        self._developer_snapshot_serial = 0
        self.engine.s, self.engine.dice = state, dice
        self.engine._campaign_sync_people()
        self.engine.checkpoint = deepcopy(state)
        self.engine.checkpoint_label = "불러온 게임"
        self.transaction_ledger = transaction_ledger
        self.engine.next_success = False
        self.engine.pending_roll_override = None
        self.engine.developer = False
        self.pending = pending
        self._failed_dialogue = None
        self.histories = deepcopy(histories)
        self.memory_session = prepared_memory_session
        self.debug = {}
        if self.api and previous_memory_session and previous_memory_session != prepared_memory_session:
            try:
                self.api["close_memory_session"](previous_memory_session)
            except Exception as error:
                # 현재 불러오기는 이미 성공했습니다. 이전 메모리 정리 실패가
                # 현재 저장을 일부만 적용한 실패로 보이게 하지는 않습니다.
                self.debug["이전 대화 메모리 정리"] = {"completed": False, "error_code": type(error).__name__}
        self.messages = deepcopy(data.get("messages", []))
        self.engine._public_observation_messages = self.messages
        self.disclosure_obligations = obligations
        self.disclosure_state = {row["id"]: {"status": row["status"],
            "source_card_id": row["source_card_id"], "message_index": row.get("display_message_index"),
            "semantic_verified": False} for row in obligations}
        self.action_plan = None  # 저장된 제안은 새 실행 동의가 아닙니다. 현재 조건으로 다시 조회합니다.
        self._current_input_before = None
        self.turn_records, self.diagnostics_meta = turn_records, diagnostics_meta
        self.audit = deepcopy(saved_audit[-200:])
        self.revision = revision + 1
        self.npc = saved_npc
        self.scene_focus_explicit = scene_focus and not self.npc
        if self.npc not in self.npc_cards() or self.npc_cards()[self.npc]["room"] != state.room:
            self.npc = ""
        restored_events = [Event("status", "저장한 게임을 불러왔습니다. 개발자 성공 보장은 해제했습니다.")]
        restored_events.extend(migration_events)
        if pending_migrated:
            restored_events.append(Event("status", "이전 장면3의 행동 제안은 현재 선택지에서 다시 선택할 수 있습니다."))
        self._record(restored_events)
        if self.pending:
            self.pending["revision"] = self.revision
        self.refresh_suggestions()
        self.last_status = "저장 파일 불러오기 완료."
        self._capture_developer_checkpoint("불러온 게임")


class PlaySessions:
    """목록 접근과 플레이어별 게임 변경을 서로 다른 잠금으로 보호합니다.

    lock은 짧은 등록·조회에만 사용합니다. 대화 생성이나 상태 변경을 실행하는
    호출자는 session_lock(token)을 사용하므로 다른 플레이어의 조회를 막지 않습니다.
    """

    def __init__(self, api=None, content=None):
        self.api = api
        # 화면과 각 게임이 같은 확장 정의를 읽고, 게임별 자료는 따로 복사합니다.
        self.content = extend_campaign(content or Content())
        self.games = OrderedDict()
        self.lock = RLock()
        self._session_locks = {}
        self._pins = {}

    def start(self, character, previous=None, seed=None):
        # 인물 준비·메모리 세션 생성은 목록 잠금 밖에서 진행합니다.
        game = PlaySession(self.content, self.api, character, seed)
        # 새 게임을 준비하지 못해도 진행 중인 이전 게임은 유지합니다.
        self.close(previous)
        retired = None
        full = False
        with self.lock:
            if len(self.games) >= 32:
                # 진행 중인 플레이어를 강제로 닫지 않습니다. 비어 있는 가장 오래된
                # 세션만 회수하며, 32개가 모두 처리 중이면 새 접속에 명확히 알립니다.
                for candidate in list(self.games):
                    if self._pins.get(candidate, 0):
                        continue
                    guard = self._session_locks[candidate]
                    if guard.acquire(blocking=False):
                        retired = (self.games.pop(candidate), guard)
                        self._session_locks.pop(candidate, None)
                        self._pins.pop(candidate, None)
                        break
                if retired is None:
                    full = True
            if not full:
                token = token_urlsafe(24)
                self.games[token] = game
                self._session_locks[token] = RLock()
                self._pins[token] = 0
        if full:
            game.close()
            raise ValueError("현재 처리 중인 여정이 많습니다. 잠시 후 다시 시작하세요.")
        if retired is not None:
            try:
                retired[0].close()
            finally:
                retired[1].release()
        return token

    def session_lock(self, token):
        """한 게임의 읽기·변경에 사용할 재진입 잠금을 반환합니다."""
        with self.lock:
            if token not in self.games:
                raise ValueError("캐릭터를 선택하고 게임을 시작하세요.")
            return self._session_locks[token]

    def pin(self, token):
        """스트림의 화면 전송 사이에도 접속 회수 대상이 되지 않게 합니다."""
        with self.lock:
            if token not in self.games:
                raise ValueError("캐릭터를 선택하고 게임을 시작하세요.")
            self._pins[token] += 1

    def unpin(self, token):
        with self.lock:
            if token in self._pins:
                self._pins[token] = max(0, self._pins[token] - 1)

    def get(self, token):
        with self.lock:
            if token not in self.games:
                raise ValueError("캐릭터를 선택하고 게임을 시작하세요.")
            self.games.move_to_end(token)
            return self.games[token]

    def close(self, token):
        with self.lock:
            guard = self._session_locks.get(token)
        if guard is None:
            return
        with guard:
            with self.lock:
                game = self.games.pop(token, None)
                self._session_locks.pop(token, None)
                self._pins.pop(token, None)
            if game:
                game.close()
