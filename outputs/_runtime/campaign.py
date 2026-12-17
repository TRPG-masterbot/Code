# 출력 — 배준호 · 마지막 수정: 2026-12-11 18:05 (한국시간)
"""의뢰·소개·탐사·보고에 따른 캠페인 진행 상태를 관리합니다."""


# ── campaign_flow ──
"""공개된 소개와 선택 방문을 구분합니다. 원본 카드·엔진 효과는 바꾸지 않습니다."""

FLOW_STAGES = ("sera_request", "sera_doll", "halvik_visit", "halvik_request",
               "optional_preparation", "well_exploration", "exploration")
NPC_STAGE = {"scn-q1-npc-sera": "sera_request", "scn-s1-npc-halvik": "halvik_visit",
             "scn-m-npc-smith": "optional_preparation", "scn-m-npc-innkeeper": "optional_preparation",
             "scn-s1-npc-mera": "optional_preparation"}
ROOM_STAGE = {"village_square": "sera_request", "halvik_house": "halvik_visit",
              "halvik_study": "halvik_visit", "village_market": "optional_preparation",
              "well_side": "optional_preparation", "shaft_upper": "well_exploration"}
CONVERSATION_MILESTONES = {"scn-m-npc-smith", "scn-m-npc-innkeeper", "scn-s1-npc-mera"}
EARLY_AMBIENT_ACTIONS = {"sq_rumors"}

# 소개의 출처만 정합니다. 세 시설 사이에 선행 방문·구매·숙박 조건은 없습니다.
INTRODUCTION_SOURCES = {"scn-s1-npc-halvik": "scn-q1-npc-sera",
    "scn-m-npc-smith": "scn-s1-npc-halvik", "scn-m-npc-innkeeper": "scn-s1-npc-halvik",
    "scn-s1-npc-mera": "scn-s1-npc-halvik"}
ROOM_INTRODUCTIONS = {"halvik_house": ("scn-s1-npc-halvik",), "halvik_study": ("scn-s1-npc-halvik",),
    "village_market": ("scn-m-npc-smith", "scn-m-npc-innkeeper"),
    "well_side": ("scn-s1-npc-mera",), "shaft_upper": ("scn-s1-npc-mera",)}
INTRODUCTION_CONTENT = {
    "scn-s1-npc-halvik": "실종자들의 행방뿐 아니라 이 마을에 무슨 일이 있었는지 더 알고 싶다면 촌장 할빅과 이야기해 보세요.",
    "scn-m-npc-smith": "탐사 장비와 수리가 필요하면 대장장이 그란에게 알아볼 수 있습니다. 장비 구매는 선택입니다.",
    "scn-m-npc-innkeeper": "쉬어 가거나 숙박이 필요하면 여관 주인 오단에게 알아볼 수 있습니다. 숙박은 선택입니다.",
    "scn-s1-npc-mera": "옛 우물에 관한 이야기가 궁금하면 우물가의 메라에게 물어볼 수 있습니다. 대화는 선택입니다.",
}
INTRODUCTION_SPEECH = {
    "scn-s1-npc-halvik": "가족의 행방뿐 아니라 마을에 무슨 일이 있었는지 더 궁금하시다면, 촌장 할빅을 찾아가 보세요.",
    "scn-m-npc-smith": "장비가 필요하면 대장장이 그란에게 물어보시오.",
    "scn-m-npc-innkeeper": "잠자리는 여관 주인 오단에게 알아보면 될 거요.",
    "scn-s1-npc-mera": "옛 우물 이야기는 우물가의 메라에게 들어보시오.",
}
# 눈앞의 우물을 실제 조사한 결과로 준비 장소를 알아내는 별도 공개 경로입니다.
# NPC의 소개나 의뢰 수락을 만들어 내지는 않습니다.
OBSERVATION_INTRODUCTIONS = {"ws_open_well": ("scn-m-npc-smith",)}


def reached(stage, minimum):
    # 이전 저장·연결 코드의 단계 이름은 선택 준비 단계와 같은 위치로 읽습니다.
    aliases = {"smith_visit": "optional_preparation", "inn_visit": "optional_preparation", "mera_visit": "optional_preparation"}
    stage, minimum = aliases.get(stage, stage), aliases.get(minimum, minimum)
    return FLOW_STAGES.index(stage) >= FLOW_STAGES.index(minimum)


def pending_stage(state, conversations):
    """수락·전달·실제로 공개한 사정 설명만 읽고 시설 방문 순서는 강제하지 않습니다."""
    if state.scene > 1:
        return "exploration"
    if not ("sq_accept_help" in state.done or state.vars.get("sera_help_accepted")):
        return "sera_request"
    if not ("sq_take_doll" in state.done or "got_rina_doll" in state.flags):
        return "sera_doll"
    if state.room == "well_side":
        return "well_exploration"
    if any(isinstance(record, dict) and record.get("source_kind") == "engine_observation"
           and record.get("origin") == "controller_disclosure"
           for record in state.vars.get("campaign_introductions", {}).values()):
        return "optional_preparation"
    if "scn-s1-npc-halvik" not in state.shown:
        return "halvik_visit"
    if not (state.vars.get("halvik_briefing_completed")
            or "hh_accept" in state.vars.get("request_disclosures", {})
            or "hh_accept" in state.done or state.vars.get("quest_accepted")):
        return "halvik_request"
    return "well_exploration" if state.room == "well_side" else "optional_preparation"


# ── campaign_extension ──
# 출력 — 배준호 · 마지막 수정: 2026-12-09 20:17 (한국시간)
"""공개 시나리오 카드의 후속 장면을 별도 출력 어댑터로 연결합니다.

팀의 game/* 파일과 전달받은 Content는 수정하지 않습니다. extend_campaign이
복사한 정의에 이동·조사·귀환·결말을 추가하고, CampaignProgressionMixin은
원본 엔진의 판정·피해·전투·시간 처리를 호출해 특수 진행만 연결합니다.
근거: drowned-bell_scenario.pdf 15~34쪽 / game/data/cards.json.
"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

from game.combat import _mode
from game.dice import spread
from game.engine import PERIAPT_WOUND
from game.events import ChoiceView, Event, josa
from game.model import ABILITY_KO


EXTENSION_VERSION = "campaign-scene3-solo-20261209"
SCENE3_STATE_VERSION = 1
SCENE3_ROOMS = frozenset({"cloister_entry", "cloister_mid", "cloister_bodies", "monk_cells",
                           "infirmary", "infirmary_inner", "quarry_passage", "scriptorium_door"})
SCENE3_ACTION_ALIASES = {
    "ext_infirmary_find": "cm_door_find", "ext_infirmary_force": "cm_bash",
    "ext_infirmary_pick": "cm_pick", "ext_infirmary_key": "cm_key",
    "ext_bodies_medicine": "cb_examine", "ext_garen_tools": "cb_garen",
    "ext_body_wounds": "cb_wounds", "ext_body_tools": "cb_tools",
    "ext_infirmary_loot": "ii_shelves", "ext_infirmary_rest": "if_rest",
    "ext_quarry_find": "ii_wall", "ext_quarry_records": "qp_look",
    "ext_quarry_collapse": "qp_collapse", "ext_cells_relics": "mc_look",
    "ext_cells_keeper": "mc_zombie", "ext_scriptorium_force": "sd_push",
    "ext_scriptorium_pick": "sd_lift",
}
SCENE3_MAGIC = ("gloves_swimming_climbing", "luckstone", "periapt_health")
CHAPTER_MAGIC_ATTUNED = ("pearl_power", "cloak_elvenkind", "cloak_protection")


def migrate_scene3_choice_id(identifier):
    """실행 전 행동 제안의 ID만 옮긴다. 판정 대기는 원래 정의를 유지한다."""
    return SCENE3_ACTION_ALIASES.get(identifier, identifier) if isinstance(identifier, str) else identifier


def _scene3_links(state):
    """확인된 동의 상태만 연결한다. 방문만으로 미확인 신원을 추측하지 않는다."""
    raw = state if isinstance(state, dict) else vars(state)
    progress = raw.get("vars", {})
    if not isinstance(progress, dict):
        return
    if not isinstance(raw.get("flags", []), (list, tuple, set)):
        return
    flags = set(raw.get("flags", []))
    for old, new in (("scriptorium_open", "scriptorium_door_open"),
                     ("infirmary_path_safe", "pit_safe"), ("infirmary_door_seen", "moss_door_found"),
                     ("monk_zombies_resolved", "zombies_resolved"), ("bodies_examined", "bodies_not_drowned")):
        if progress.get(old) or progress.get(new):
            progress[old] = progress[new] = True
    if progress.get("quarry_door_found") or "found_quarry_passage" in flags:
        progress["quarry_door_found"] = True
        flags.add("found_quarry_passage")
    if progress.get("bodies_identified") or "identified_missing" in flags:
        progress.update(bodies_identified=True, family_whereabouts_confirmed=True)
        flags.add("identified_missing")
    if progress.get("ooze_avoided"):
        progress["ooze_resolved"] = True
    inventory = raw.get("inventory", {})
    if isinstance(inventory, dict) and inventory.get("infirmary_key", 0):
        progress["has_infirmary_key"] = True
    raw["flags"] = flags if isinstance(raw.get("flags"), set) else sorted(flags)
    done = raw.get("done", [])
    if isinstance(done, (list, tuple, set)) and all(isinstance(value, str) for value in done):
        updated = set(done)
        updated.update(SCENE3_ACTION_ALIASES[value] for value in done if value in SCENE3_ACTION_ALIASES)
        raw["done"] = updated if isinstance(done, set) else sorted(updated)


def migrate_scene3_state(state):
    """구버전 장면3 저장 사본을 이관한다. dict/GameState 입력의 타입을 유지한다.

    기존 pending inspire의 선택지와 전투 on_end는 그대로 보존한다. 숨김 별칭
    정의가 원래 판정·후속 효과를 처리한 뒤 _scene3_links가 새 상태와 연결한다.
    레벨 수치는 여기서 계산하지 않으며 출력 엔진이 pending 표시를 처리한다.
    """
    result = deepcopy(state)
    raw = result if isinstance(result, dict) else vars(result)
    progress = raw.get("vars", {})
    if not isinstance(progress, dict):
        return result
    for key in ("flags", "visited", "done", "once_done"):
        values = raw.get(key, [])
        if not isinstance(values, (list, tuple, set)) or any(not isinstance(value, str) for value in values):
            return result
    visited = raw.get("visited", [])
    done = raw.get("done", [])
    if not (type(raw.get("scene")) is int and raw["scene"] >= 3
            or raw.get("room") in SCENE3_ROOMS
            or isinstance(visited, (list, tuple, set)) and SCENE3_ROOMS.intersection(visited)
            or isinstance(done, (list, tuple, set)) and any(x in SCENE3_ACTION_ALIASES for x in done)):
        return result
    legacy = progress.get("scene3_state_version") != SCENE3_STATE_VERSION
    if (not isinstance(raw.get("flags", []), (list, tuple, set))
            or not isinstance(raw.get("inventory", {}), dict)
            or any(type(value) is not int or value < 0 for value in raw.get("inventory", {}).values())):
        return result
    old_monk_resolved = bool(progress.get("monk_zombies_resolved"))
    _scene3_links(result)
    if not legacy:
        return result
    if (type(raw.get("scene")) is int and raw["scene"] > 3
            or isinstance(visited, (list, tuple, set)) and (SCENE3_ROOMS - {"cloister_entry"}).intersection(visited)):
        # 구버전에서 이미 통과한 회랑을 새 입구 관문으로 다시 막지 않는다.
        progress["crabs_resolved"] = True
    flags = set(raw.get("flags", []))
    inventory = raw.get("inventory", {})
    if isinstance(inventory, dict):
        # 명시된 0개와 기존 출력의 지급 기록을 보존한다. 팀 초안에서 flag만
        # 기록한 물건의 누락 키에 한해 복원하며, 소모품은 추정하지 않는다.
        delivered = {"tinkers_tools": "ext_garen_tools", "wax_earplugs": "ext_infirmary_loot"}
        for flag, item, quantity in (("took_garen_tools", "tinkers_tools", 1),
                ("got_wax_plugs", "wax_earplugs", 4), ("got_gloves", "gloves_swimming_climbing", 1),
                ("got_luckstone", "luckstone", 1), ("got_periapt_health", "periapt_health", 1)):
            if flag in flags and item not in inventory and delivered.get(item) not in done:
                inventory[item] = quantity
        for variable, item in (("has_infirmary_key", "infirmary_key"), ("got_clapper", "monk_clapper")):
            if (progress.get(variable) and item not in inventory
                    and not (item == "infirmary_key" and old_monk_resolved)):
                inventory[item] = 1
    if isinstance(done, (list, tuple, set)):
        updated = set(done)
        updated.update(SCENE3_ACTION_ALIASES[x] for x in done if x in SCENE3_ACTION_ALIASES)
        if progress.get("pit_safe"):
            updated.add("if_pit")
        if "ext_roof_avoid" in updated:
            updated.add("cm_wire")
            progress["roof_trap_disarmed"] = True
        raw["done"] = updated if isinstance(done, set) else sorted(updated)
    failed = raw.get("failed", [])
    if isinstance(failed, (list, tuple, set)) and all(isinstance(x, (list, tuple)) and len(x) == 2 for x in failed):
        updated = {tuple(x) for x in failed}
        # 새 길찾기(path)는 재시도 가능하다. 과거 실패를 새 길의 차단으로 옮기지 않는다.
        retry = {"cm_door_find", "cm_bash", "ii_wall", "sd_push"}
        updated.update((SCENE3_ACTION_ALIASES[x], actor) for x, actor in failed
                       if x in SCENE3_ACTION_ALIASES and SCENE3_ACTION_ALIASES[x] not in retry)
        raw["failed"] = updated if isinstance(failed, set) else [list(x) for x in sorted(updated)]
    once = raw.get("once_done", [])
    if isinstance(once, (list, tuple, set)):
        updated = set(once)
        # 기존 첫 hook은 천장 함정, 현행 첫 hook은 신원/문 단서다. 재사용하지 않는다.
        for key in ("enter:cloister_bodies:0", "enter:scriptorium_door:0"):
            if key in updated:
                updated.remove(key)
                updated.add("legacy:scene3:" + key)
        if progress.get("bodies_identified"):
            updated.add("enter:cloister_bodies:0")
        raw["once_done"] = updated if isinstance(once, set) else sorted(updated)
    party = raw.get("party", [])
    if party:
        hero = party[0] if isinstance(party[0], dict) else vars(party[0])
        if type(hero.get("level")) is int and hero["level"] < 2:
            progress["scene3_level_upgrade_pending"] = True
    combat = raw.get("combat")
    if isinstance(combat, dict) and combat.get("enc") == "zombies":
        on_end = combat.get("on_end", {})
        victory = on_end.get("victory") if isinstance(on_end, dict) else None
        if isinstance(victory, list) and any(isinstance(row, dict) and row.get("var") == "monk_zombies_resolved" for row in victory):
            if not any(isinstance(row, dict) and row.get("give") == "monk_clapper" for row in victory):
                victory.extend([_var("zombies_resolved"), _var("got_clapper"), {"give": "monk_clapper"}])
    progress["scene3_state_version"] = SCENE3_STATE_VERSION
    return result


def _install_scene3(content):
    """전달 장면의 원문 파일은 보존하고 출력 소유 복사본에 연결 효과만 보완한다."""
    scene = json.loads(Path(__file__).with_name("campaign_data").joinpath("scene3.json").read_text(encoding="utf-8"))
    scene = deepcopy(scene)
    c = content
    # 장면3은 2레벨 모험가 한 명을 기준으로 조우를 구성합니다.
    for encounter_id in ("crabs", "zombies"):
        for group in c.encounters[encounter_id]["monsters"]:
            group["count"] = 1
    old = {identifier: row for identifier, row in c.choices.items() if row["room"] in SCENE3_ROOMS}
    # 기존 판정 대기 저장이 참조하는 정의는 남기되 새 게임의 방 행동 목록에는 넣지 않는다.
    c.scene3_legacy_choices = {key: deepcopy(value) for key, value in old.items() if key.startswith("ext_")}
    for identifier in list(old):
        if not identifier.startswith("ext_"):
            c.choices.pop(identifier, None)
    c.scenes = [row for row in c.scenes if row["scene"] != 3]
    c.items.update({
        "gloves_swimming_climbing": {"name": "헤엄·등반용 장갑", "magic": True, "attunement_required": True,
            "source_card": "scn-h-rogue-gloves", "source_rule": "rule_a3d319cd5a"},
        "luckstone": {"name": "행운의 돌 조각", "magic": True, "attunement_required": True,
            "source_card": "scn-i-wizard-luckstone", "source_rule": "rule_9c9ee8e73a"},
        "periapt_health": {"name": "건강의 펜던트", "magic": True, "attunement_required": True,
            "source_card": "scn-i-cleric-periapt", "source_rule": "rule_9e28a741f4"},
        "monk_clapper": {"name": "닳은 종채", "quest": True, "source_card": "scn-v8-zombie-monk"},
    })
    scene["rooms"]["cloister_entry"]["on_enter"][0]["effects"].append(_var("scene3_state_version", SCENE3_STATE_VERSION))
    identity = scene["rooms"]["cloister_bodies"]["on_enter"][0]["effects"]
    identity.extend([_flag("identified_missing"), _var("family_whereabouts_confirmed"), {"show": "ext-clue-missing-identities"}])
    for room_id, room in scene["rooms"].items():
        c.rooms[room_id] = room
        c._room_choices[room_id] = []
    for row in scene["choices"]:
        identifier = row["id"]
        if identifier == "cb_examine":
            # 공개 카드의 조건 문장은 show 시점에 판정 결과를 읽는다.
            row["success"] = [_var("bodies_examined"), _var("bodies_not_drowned")] + row["success"]
        rewards = {"ce_gloves": ("gloves_swimming_climbing", 1), "cm_luckstone": ("luckstone", 1),
                   "ii_periapt": ("periapt_health", 1), "cb_garen": ("tinkers_tools", 1),
                   "ii_shelves": ("wax_earplugs", 4)}
        if identifier in rewards:
            item, quantity = rewards[identifier]
            row["success" if "check" in row else "effects"].append({"give": item, "n": quantity})
            if item in SCENE3_MAGIC:
                row["success" if "check" in row else "effects"].append({"say":
                    "마법 효과를 쓰려면 안전한 휴식 장소에서 한 시간 동안 집중해 이 물품과 동조해야 한다."})
        if identifier == "cb_garen":
            # 이 행동 자체가 획득이다. 상태와 물품을 확정한 뒤 획득 단서를 공개한다.
            acquired = [effect for effect in row["effects"]
                        if effect.get("flag") == "took_garen_tools" or effect.get("give") == "tinkers_tools"]
            row["effects"] = acquired + [effect for effect in row["effects"] if effect not in acquired]
        if identifier == "mc_zombie":
            combat = next(effect for effect in row["effects"] if "combat" in effect)
            combat["on_victory"].extend([_var("monk_zombies_resolved"), {"give": "infirmary_key"}, {"give": "monk_clapper"}])
        c.choices[identifier] = row
        c._room_choices[row["room"]].append(row)
    # 기존 후속 장면의 조건과 현재 장면의 조건을 함께 기록한다.
    for identifier, old_var, new_var in (("sd_push", "scriptorium_open", "scriptorium_door_open"),
            ("sd_lift", "scriptorium_open", "scriptorium_door_open"),
            ("cm_door_find", "infirmary_door_seen", "moss_door_found")):
        c.choices[identifier]["success"].append(_var(old_var))
    for identifier in ("if_pit", "if_cross"):
        row = c.choices[identifier]
        for branch in ("effects", "success", "failure"):
            if branch in row:
                row[branch].append(_var("infirmary_path_safe"))
    c.choices["ii_wall"]["success"].append(_var("quarry_door_found"))
    c.choices["cm_key"]["requires"]["all"].append({"item": "infirmary_key"})
    c.card_views["scn-s3-clue-bodies"] = {"parts": [{"match": "폐에 물", "when": {"var": "bodies_not_drowned"}}]}
    # 챙기는 행동 뒤에 공개되는 카드이므로 초기 자유 선택 제안은 UI 행동이 대신한다.
    # drop은 완료된 제안을 미공개 지식(deferred)으로 등록하지 않는다.
    c.card_views["scn-q6-clue-garen"] = {
        "drop": ["이 도구는 일행이 가져가도 되고, 두고 가도 된다."],
        # 현재 모델 보기의 규칙이다. 원본 엔진은 이 메타데이터를 실행하거나 deferred로 만들지 않는다.
        "current_view": {
            "completed_source": {"action_id": "cb_garen", "flag": "took_garen_tools", "item_id": "tinkers_tools"},
            "drop": ["시신 중 땜장이 가렌의 앞치마 안쪽에 가죽 도구 두루마리가 말려 있다."],
            "sections": [
                {"match": "작은 망치, 펜치, 줄칼, 기름병이 들어 있다.", "kind": "item_description"},
                {"match": "땜장이 도구 한 벌이다.", "kind": "item_description"},
                {"match": "가렌의 몸에는 해를 입은 흔적이 없다.", "kind": "acquisition_observation"},
            ],
        },
    }
    c.scene_titles[3], c.scene_status[3] = scene["title"], "playable"
    c.scenes.append(scene)
    c.scenes.sort(key=lambda row: row["scene"])
    for prior in c.scenes:
        quest = prior.get("quest_log", {}).get("family_search")
        if quest and not any(step.get("when") == {"var": "bodies_identified"} for step in quest["steps"]):
            quest["steps"].insert(-1, {"label": "물에 잠긴 회랑에서 토브·리나·가렌의 시신을 확인함", "when": {"var": "bodies_identified"}})
        if quest:
            quest["scope_note"] = "현재 확인한 단서를 따라 가족의 행방을 찾습니다. 실제로 확인한 내용을 세라에게 전하면 수색 보고가 완료됩니다."
    # 장갑의 속도 효과는 위치·속도를 계산하지 않는 현 엔진에서 수치화하지 않는다.
    c.scene3_rule_support = {"gloves_movement_speed": "not_simulated", "attunement": "short_rest_one_item_max_three",
        "dawn_clock": "adventure_elapsed_minutes_zero_is_dawn_1440_minute_period"}
    for identifier, row in c.choices.items():
        if "climb" in identifier and "check" in row:
            row["check"]["movement_context"] = "climb"
    c._check_trap_refs()
    return c


def _all(*conditions):
    return {"all": list(conditions)}


def _not_var(name):
    return {"not": {"var": name}}


def _var(name, value=True):
    return {"var": name, "value": value}


def _flag(name):
    return {"flag": name}


CHAPTER_SOURCE_MODES = frozenset({"legacy", "scenario_rag_preview"})
CHAPTER_SOURCE_VERSION = "chapter-contact-preview-r15-20261211"
CHAPTER_WARD_SPELL = "protection_from_evil_and_good"
CHAPTER_DOLL_PAUSE_SCHEMA = "chapter_shadow_pause.v1"
CHAPTER_GEAR_CHOICES = frozenset({"sw_gears_armor", "sw_gears_armor_oiled",
                                  "sw_gears_solo", "sw_gears_solo_oiled"})


def chapter_arrived_npcs(engine):
    """실제 공개된 종루 합류를 기존 인물 ID에 연결합니다. 상태는 바꾸지 않습니다."""
    state = engine.s
    # 기본 장면은 종실 도착 1d4턴 뒤 할빅이 일행을 따라옵니다. 등장 카드가 실제 공개된 뒤만 합류로 봅니다.
    if (getattr(engine.c, "campaign_chapter_source", None) == "legacy" and state.vars.get("halvik_arrived")
            and isinstance(state.shown, dict) and "scn-s6-npc-halvik-arrives" in state.shown):
        return {"scn-s1-npc-halvik": "scn-s6-npc-halvik-arrives"}
    if (getattr(engine.c, "campaign_chapter_source", None) != "scenario_rag_preview"
            or state.scene != 6 or "belfry_platform" not in state.visited
            or not isinstance(state.shown, dict)):
        return {}
    result = {}
    for profile, arrival in (("scn-s1-npc-halvik", "scn-s6-npc-halvik-arrives"),
                             ("scn-q1-npc-sera", "scn-q9-npc-sera-arrives")):
        knowers = state.shown.get(arrival)
        if (isinstance(knowers, (list, tuple, set)) and engine.hero.id in knowers
                and (profile != "scn-q1-npc-sera"
                     or "bp_sera" in state.done and "sera_pledge" in state.flags)):
            result[profile] = arrival
    return result


def _install_scenario_chapters(content):
    """전달 원문 4~6을 한 번에 설치하는 명시적 검토 경계입니다.

    원문 파일과 기존 게임은 바꾸지 않습니다. 보상·비밀 공개·종료·저장 이관이
    확정되기 전에는 기본 게임에서 이 공급자를 선택하지 않습니다.
    """
    if getattr(content, "campaign_chapter_source", None) == "scenario_rag_preview":
        if content.chapter_installation.get("version") != CHAPTER_SOURCE_VERSION:
            raise ValueError("이전 preview 정의는 원본 Content에서 다시 구성해야 합니다.")
        return content
    folder = Path(__file__).with_name("campaign_data")
    scenes, sources = [], {}
    for number in (4, 5, 6):
        path = folder / ("scene" + str(number) + ".json")
        raw = path.read_bytes()
        scene = json.loads(raw)
        if scene.get("scene") != number or not isinstance(scene.get("rooms"), dict) or not isinstance(scene.get("choices"), list):
            raise ValueError("장면 원문 형식이 다릅니다: " + path.name)
        scenes.append(deepcopy(scene))
        sources[path.name] = {"sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}
    room_ids = {identifier for scene in scenes for identifier in scene["rooms"]}
    new_ids = [row["id"] for scene in scenes for row in scene["choices"]]
    if len(room_ids) != sum(len(scene["rooms"]) for scene in scenes) or len(new_ids) != len(set(new_ids)):
        raise ValueError("새 장면 사이에 방 또는 행동 ID가 중복됐습니다.")
    old_rooms = {key: deepcopy(row) for key, row in content.rooms.items() if row.get("scene") in {4, 5, 6}}
    old_choices = {key: deepcopy(row) for key, row in content.choices.items() if row.get("room") in old_rooms}
    if any(identifier in content.choices and identifier not in old_choices for identifier in new_ids):
        raise ValueError("새 장면 행동 ID가 보존할 다른 장면의 행동과 충돌합니다.")
    for scene in scenes:
        for identifier, room in scene["rooms"].items():
            if room.get("scene") != scene["scene"]:
                raise ValueError("방의 장면 번호가 원문과 다릅니다: " + identifier)
        for row in scene["choices"]:
            if row.get("room") not in scene["rooms"]:
                raise ValueError("행동의 방이 같은 장면에 없습니다: " + row["id"])
    # 장면 5 원문의 임시 직행을 실제 장면 6 계단으로 잇습니다. 조건은 그대로 옮깁니다.
    chamber = scenes[1]["rooms"]["bell_chamber"]
    chamber["exits"] = ["belfry_stair" if value == "belfry_platform" else value for value in chamber["exits"]]
    requirements = chamber.setdefault("exit_requires", {})
    if "belfry_platform" in requirements:
        requirements["belfry_stair"] = requirements.pop("belfry_platform")
    stair = scenes[2]["rooms"]["belfry_stair"]
    stair.setdefault("on_enter", []).insert(0, {
        "requires": {"not": {"var": "chapter_preview_level3_entered"}},
        "effects": [{"level_up": 3}, _var("chapter_preview_level3_entered")],
        "source": {"type": "output_connection", "action": "scene5_to_scene6"}})
    # 원문 보상·end_scene와 기존 캠페인 완료를 함께 실행하지 않습니다.
    # 요구 조건은 원문 그대로 두고, 완료 효과의 실행 주체만 하나로 연결합니다.
    keepers = {"e1_rota": "halvik", "e1_sera": "sera", "e1_halvik": "halvik", "e1_self": "player"}
    rewards = {"s_pearl": ("success", "pearl_power"),
               "a_shield": ("effects", "shield_plus1"),
               "ub_mace": ("effects", "mace_plus1"),
               "sw_cloak": ("success", "cloak_elvenkind")}
    deferred = {}
    for scene in scenes:
        active = []
        for row in scene["choices"]:
            # 원문의 성공·획득 효과는 그대로 두고 실제 물품 지급만 연결합니다.
            reward = rewards.get(row["id"])
            if reward:
                branch, item = reward
                row[branch].append({"give": item})
            if row["id"] in keepers:
                row["effects"] = [_var("extension_ending_toll", keepers[row["id"]])]
            elif row["id"] == "e3_flee":
                row["effects"] = [_var("extension_ending_flee")]
            elif row["id"] == "e2_hold":
                # 종루의 선택은 복구 계획만 확정합니다. 기어가 있는 수문실로
                # 직접 돌아간 뒤 시작하며, 이동·전투·보상을 즉시 만들지 않습니다.
                row["label"] = "수문실로 돌아가 열 분 동안 배수 복구를 준비한다"
                row["requires"] = _all(row["requires"], _not_var("chapter_drain_pending"),
                                       _not_var("campaign_flee_pending"))
                row["effects"] = [_var("extension_ending_drain")]
            elif row["id"] in {"sw_gears_solo", "sw_gears_solo_oiled"}:
                # 원문이 명시한 밧줄·쐐기를 실제로 가진 경우만 준비할 수 있습니다.
                # 원문의 1인 판정 DC와 갑옷 협력의 자동 성공은 바꾸지 않습니다.
                row["requires"] = _all(row["requires"], {"item": "rope"}, {"item": "iron_spikes"})
            elif row["id"] == "bs_protect":
                row["label"] = "성수를 사용해 보호의 기도를 건다"
            elif row["id"] == "bc_doll":
                row["requires"] = _all(row["requires"], {"item": "rina_doll"})
            elif row["id"] == "sw_oil":
                row["requires"] = _all(row["requires"], {"item": "tinkers_tools"})
                row["check"]["tool"] = "tinkers_tools"
            active.append(row)
        scene["choices"] = active
    scenes[1]["choices"].append({
        "id": "chapter_drain_start", "room": "sluice_works", "actor": "party",
        "label": "준비한 양쪽 기어를 유지하며 열 분 동안 배수를 지킨다",
        "requires": _all({"var": "chapter_drain_pending"}, {"var": "chapter_gears_committed"},
                         {"flag": "sluice_closed"}, _not_var("campaign_flee_pending"),
                         {"not": {"any": [{"flag": "ending_toll"}, {"flag": "ending_drain"},
                                             {"flag": "ending_flee"}]}}),
        "effects": [_var("extension_drain_start")],
        "source": {"type": "output_connection", "ref": "scn-s5-secret-sluice · scn-s6-ending-drain"}})
    for scene, room, identifier in ((scenes[1], "bell_chamber", "chapter_plugs_bell"),
                                     (scenes[2], "belfry_stair", "chapter_plugs_belfry")):
        scene["choices"].append({
            "id": identifier, "room": room, "label": "밀랍 귀마개를 낀다",
            "requires": _all({"item": "wax_earplugs"}, _not_var("wax_plugs_worn")),
            "effects": [_var("wax_plugs_worn"), {"say": "밀랍 귀마개를 끼자 일그러진 종소리가 한결 작게 들린다."}],
            "source": {"type": "output_connection", "ref": "scn-q2-payoff-plugs · scn-s6-check-stair-pull"}})
    content.chapter_legacy_definitions = {"rooms": old_rooms, "choices": old_choices,
        "scenes": [deepcopy(row) for row in content.scenes if row["scene"] in {4, 5, 6}]}
    content.chapter_deferred_choices = deferred
    for identifier in old_choices:
        content.choices.pop(identifier)
    for identifier in old_rooms:
        content.rooms.pop(identifier)
        content._room_choices.pop(identifier, None)
    content.scenes = [row for row in content.scenes if row["scene"] not in {4, 5, 6}]
    for scene in scenes:
        content.scenes.append(scene)
        content.scene_titles[scene["scene"]] = scene["title"]
        content.scene_status[scene["scene"]] = "preview"
        for identifier, room in scene["rooms"].items():
            content.rooms[identifier] = room
            content._room_choices[identifier] = []
        for row in scene["choices"]:
            content.choices[row["id"]] = row
            content._room_choices[row["room"]].append(row)
    content.scenes.sort(key=lambda row: row["scene"])
    for scene in scenes:
        for room in scene["rooms"].values():
            if any(identifier not in content.rooms for identifier in room["exits"]):
                raise ValueError("연결할 출구의 방이 없습니다.")
    content._check_trap_refs()
    content.items.update({
        "pearl_power": {"name": "마력의 진주", "magic": True,
            "attunement_required": True, "source_card": "scn-h-wizard-pearl"},
        "shield_plus1": {"name": "+1 방패", "magic": True, "source_card": "scn-g-shield-loot"},
        "mace_plus1": {"name": "+1 철퇴", "magic": True, "source_card": "scn-g-mace-loot"},
        "cloak_elvenkind": {"name": "엘프의 망토", "magic": True,
            "attunement_required": True, "source_card": "scn-i-rogue-cloak"},
    })
    content.rules["weapons"]["mace_plus1"] = {
        **deepcopy(content.rules["weapons"]["mace"]),
        "name": "+1 철퇴", "damage": "1d6+1", "magic": True,
        "source_card": "scn-g-mace-loot"}
    content.campaign_chapter_source = "scenario_rag_preview"
    content.chapter_installation = {"provider": "scenario_rag_preview", "version": CHAPTER_SOURCE_VERSION,
        "sources": sources, "automatic_activation": False, "legacy_save_conversion_ready": False,
        "implemented_contracts": ["명확한 기어·구멍 증거·그림자 완료 상태 연결", "결말1 단일 보상·공개",
                                  "결말3 실제 지상 귀환 후 확정", "기어 준비 후 수문실의 배수 전투·10분 완료",
                                  "사슬 계단 구원·난간 판정·낙하 및 귀마개 착용",
                                  "보호 기도의 실제 성수·주문 슬롯·집중 효과",
                                  "도구 실소유·숙련 계산 및 인형의 단일 그림자 첫 라운드 공격 정지",
                                  "마법 물품 실제 획득·장착·동조/해제·효과와 진주 슬롯 회복",
                                  "실제 합류 카드의 기존 인물 연결 및 저장·정규 보기의 위치 일치"],
        "unresolved": ["상대의 감지 판정 경로가 없는 엘프 망토의 피감지 불리",
                       "비밀 카드의 실제 공개 사건", "매 라운드 기어 교대의 행동 비용",
                       "옛 장면4~6 저장의 선택지·대기 판정 이관"]}
    return content


def extend_campaign(content, *, chapter_source=None):
    """한 게임 전용 Content 복사본에 원문 기반 후속 정의를 붙여 반환합니다."""
    installed_source = getattr(content, "campaign_chapter_source", "legacy")
    mode = installed_source if chapter_source is None else chapter_source
    if not isinstance(mode, str) or mode not in CHAPTER_SOURCE_MODES:
        raise ValueError("검증되지 않은 장면 공급자입니다: " + str(mode))
    if getattr(content, "campaign_extension_version", None) == EXTENSION_VERSION:
        if installed_source == "scenario_rag_preview" and mode != installed_source:
            raise ValueError("다른 장면 공급자로 바꾸려면 원본 Content에서 다시 구성해야 합니다.")
        copied = deepcopy(content)
        return _install_scenario_chapters(copied) if mode == "scenario_rag_preview" else copied
    c = deepcopy(content)
    c.campaign_extension_version = EXTENSION_VERSION
    scenes = {n: {"scene": n, "title": title, "status": "playable", "rooms": {}, "choices": []}
              for n, title in [(3, "침수된 수도원 회랑"), (4, "필사실"),
                               (5, "종실과 수문"), (6, "종루와 마지막 선택")]}

    def room(identifier, scene, exits, *, source, **extra):
        row = {"name": c.room_names[identifier], "scene": scene, "exits": exits,
               "source": {"type": "output_adaptation", "cards": source}, **extra}
        scenes[scene]["rooms"][identifier] = row
        c.rooms[identifier] = row
        return row

    def choice(identifier, location, label, source, *, effects=None, **extra):
        row = {"id": identifier, "room": location, "label": label, "actor": "any",
               "source": {"type": "output_adaptation", "cards": source}, **extra}
        if effects is not None:
            row["effects"] = effects
        if identifier in c.choices:
            raise ValueError("추가 행동 ID 중복: " + identifier)
        c.choices[identifier] = row
        c._room_choices.setdefault(location, []).append(row)
        if location in c.rooms and c.rooms[location]["scene"] in scenes:
            scenes[c.rooms[location]["scene"]]["choices"].append(row)
        return row

    def clue(identifier, source_id, text, location, *, flag="", after=None):
        source = c.cards[source_id]
        c.cards[identifier] = {"id": identifier, "scene_id": source["scene_id"],
            "reveal_after": source["reveal_after"] if after is None else after,
            "owner": "all", "kind": "clue", "req_flag": flag,
            "room": location, "label": "단서", "text": text, "player_text": text,
            "gm_only_text": "", "source": {"type": "source_disclosure", "card_id": source_id}}
        return identifier

    # 실제로 연결된 길만 등록합니다. 보급 통로의 무너진 끝은 지상 지름길이 아닙니다.
    room("cloister_entry", 3, ["shaft_lower", "cloister_mid"], source=["scn-s3-desc"])
    room("cloister_mid", 3, ["cloister_entry", "cloister_bodies", "scriptorium_door", "infirmary", "monk_cells"],
         source=["scn-s3-desc", "scn-q2-check-door", "scn-v8-cells-desc"],
         exit_requires={"infirmary": {"flag": "opened_infirmary"},
                        "scriptorium_door": {"any": [{"flag": "ooze_noticed"}, {"var": "ooze_avoided"}, {"var": "ooze_resolved"}]}})
    crossing = [{"requires": _not_var("roof_crossed"),
                 "effects": [{"trap": "collapsing_roof"}, _var("roof_crossed")]}]
    room("cloister_bodies", 3, ["cloister_mid"], source=["scn-s3-clue-bodies"], on_enter=deepcopy(crossing))
    room("infirmary", 3, ["cloister_mid", "infirmary_inner"], source=["scn-q2-desc-infirmary"],
         rest="long", exit_requires={
             "cloister_mid": {"not": {"condition": "in_pit"}},
             "infirmary_inner": _all({"var": "infirmary_path_safe"}, {"not": {"condition": "in_pit"}})})
    room("infirmary_inner", 3, ["infirmary", "quarry_passage"], source=["scn-v8-ward-desc"],
         exit_requires={"quarry_passage": {"var": "quarry_door_found"}})
    room("quarry_passage", 3, ["infirmary_inner"], source=["scn-v8-quarry-desc"])
    room("monk_cells", 3, ["cloister_mid"], source=["scn-v8-cells-desc"])
    room("scriptorium_door", 3, ["cloister_mid", "scriptorium_hall"], source=["scn-s3-clue-door"],
         exit_requires={"scriptorium_hall": {"var": "scriptorium_open"}}, on_enter=deepcopy(crossing))
    room("scriptorium_hall", 4, ["scriptorium_door", "scriptorium_desks", "armor_corner", "scriptorium_shelves"],
         source=["scn-s4-desc", "scn-g-hall-paths"],
         on_enter=[{"effects": [{"level_up": 2}, {"show": "scn-g-hall-paths"}]}])
    room("scriptorium_desks", 4, ["scriptorium_hall"], source=["scn-q3-check-rota"])
    room("armor_corner", 4, ["scriptorium_hall"], source=["scn-g-armor-records"])
    room("scriptorium_shelves", 4, ["scriptorium_hall", "stairs_down"], source=["scn-g-shelves-more"])
    room("stairs_down", 4, ["scriptorium_shelves", "bell_chamber"], source=["scn-s4-clue-route"], rest="short")
    room("bell_chamber", 5, ["stairs_down", "bell_underside", "sluice_works", "belfry_stair"],
         source=["scn-s5-desc"], on_enter=[{"effects": [_var("bell_chamber_reached")]}])
    room("bell_underside", 5, ["bell_chamber", "bell_tongue"], source=["scn-s5-desc-underside"])
    room("bell_tongue", 5, ["bell_underside"], source=["scn-v8-tongue-desc"])
    room("sluice_works", 5, ["bell_chamber"], source=["scn-g-sluice-desc"])
    room("belfry_stair", 6, ["bell_chamber", "belfry_platform"], source=["scn-s6-desc-stair"],
         on_enter=[{"effects": [{"level_up": 3}, {"show": "scn-s6-clue-stair-wall"}, {"show": "scn-v8-specter-toll"}]}])
    room("belfry_platform", 6, ["belfry_stair"], source=["scn-s6-desc"])

    # 공개 카드의 판정 결과는 해당 판정 전에는 보이지 않게 나눕니다.
    c.card_views["scn-s3-clue-bodies"] = {"parts": [{"match": "폐에 물", "when": {"var": "bodies_examined"}}]}
    identity = clue("ext-clue-missing-identities", "scn-s3-secret-villagers",
        "토브의 허리띠 버클에는 채석장 각인이 있다. 리나의 손목에는 땋은 끈이, 가렌의 앞치마에는 땜납 막대가 남아 있다. 소지품을 대조해 회랑의 시신이 토브·리나·가렌임을 확인했다.",
        "cloister_bodies", flag="identified_missing")
    sluice = clue("ext-clue-sluice-operation", "scn-s5-secret-sluice", c.cards["scn-s5-secret-sluice"]["text"], "sluice_works")
    breach = clue("ext-clue-sluice-breach", "scn-s5-secret-halvik-truth",
        "수문 바깥쪽 벽의 구멍에는 바깥에서 안으로 파고든 곡괭이 자국이 남아 있다. 물이 들어온 경로다.", "sluice_works")
    voice = clue("ext-clue-living-voice", "scn-s6-secret-voice", c.cards["scn-s6-secret-voice"]["text"], "belfry_platform", flag="knows_living_voice")
    c.items.update({
        "wax_earplugs": {"name": "밀랍 귀마개", "quest": True, "source_card": "scn-q2-clue-loot"},
        "tinkers_tools": {"name": "가렌의 땜장이 도구", "quest": True, "source_card": "scn-q6-clue-garen"},
        "infirmary_key": {"name": "약품실 열쇠", "quest": True, "source_card": "scn-v8-zombie-monk"},
        "cloak_protection": {"name": "보호의 망토", "magic": True,
                             "attunement_required": True, "source_card": "scn-e-reward-drain"},
    })
    answered = deepcopy(c.encounters["ending2_hold"])
    answered.update(name="수문 복구: 그림자", room="sluice_works")
    answered["monsters"] = [row for row in answered["monsters"] if row["monster"] != "specter"]
    c.encounters["extension_ending2_answered"] = answered
    # 물을 빼는 동안 양쪽 기어를 잡는 실제 위치를 기록합니다.
    c.encounters["ending2_hold"]["room"] = "sluice_works"
    # 저장 파일은 공개한 카드의 ID와 원문을 대조합니다. 공개 시점에 정의를
    # 동적으로 만들면 새 Content로 복원할 수 없으므로 신뢰 원문에서 미리
    # 등록하고, 실제 열람 여부만 flags/shown으로 관리합니다.
    public_sources = ["scn-v8-diary-last", "scn-s6-ending-toll", "scn-s6-ending-drain", "scn-s6-ending-flee",
                      "scn-e-reward-toll", "scn-e-reward-drain", "scn-e-reward-flee",
                      "scn-q3-ending-rota", "scn-q9-ending-pledge"]
    for source_id in public_sources:
        public = deepcopy(c.cards[source_id])
        public.update(id="ext-public-" + source_id, owner="all", player_text=public["text"],
                      gm_only_text="", kind="clue", label="단서",
                      source={"type": "source_disclosure", "card_id": source_id})
        if source_id in {"scn-s6-ending-toll", "scn-q3-ending-rota", "scn-q9-ending-pledge"}:
            public["req_flag"] = "ending_toll"
        elif source_id.startswith("scn-s6-ending-"):
            public["req_flag"] = "ending_" + source_id.rsplit("-", 1)[1]
        c.cards[public["id"]] = public

    choice("ext_cloister_listen", "cloister_entry", "회랑의 물소리와 발소리를 살핀다", ["scn-g-cloister-echo"],
           once=True, effects=[{"show": "scn-g-cloister-echo"}])
    choice("ext_roof_inspect", "cloister_mid", "천장과 바닥의 철사를 살핀다", ["scn-g-roof-trap"],
           check={"ability": "wis", "skill": "perception", "dc": 11}, once=True,
           success=[_var("roof_trap_seen"), {"say": "삭은 천장 받침과 연결된 가는 철사를 찾아냈다."}],
           failure=[{"say": "물 위로 드러난 부분에서는 철사를 찾아내지 못했다."}])
    choice("ext_roof_avoid", "cloister_mid", "발견한 철사를 피해 안전한 쪽으로 건넌다", ["scn-g-roof-trap"],
           once=True, requires={"var": "roof_trap_seen"}, effects=[{"disarm_trap": "collapsing_roof"}, _var("roof_crossed")])
    choice("ext_ooze_notice", "cloister_mid", "탁한 물속의 움직임을 살핀다", ["scn-s3-monster-ooze"],
           check={"ability": "wis", "skill": "perception", "dc": 15}, once=True,
           success=[_flag("ooze_noticed"), {"say": "물과 다른 회색 덩어리가 느릿하게 움직인다. 물 밖의 높은 쪽으로 거리를 벌릴 수 있다."}],
           failure=[{"combat": "ooze", "on_retreat": [_var("ooze_avoided")], "on_victory": [_var("ooze_resolved")]}])
    choice("ext_infirmary_find", "cloister_mid", "서쪽 이끼 벽에서 문을 찾는다", ["scn-q2-check-door"],
           check={"ability": "wis", "skill": "perception", "dc": 13}, once=True,
           success=[_var("infirmary_door_seen"), {"say": "이끼 뒤에 잠긴 약품실 문이 있다."}],
           failure=[{"say": "이끼가 두꺼워 문 경계를 찾지 못했다."}])
    for identifier, label, chk in [
        ("ext_infirmary_force", "약품실 문을 어깨로 밀어 연다", {"ability": "str", "skill": "athletics", "dc": 15}),
        ("ext_infirmary_pick", "도둑 도구로 약품실 문을 연다", {"ability": "dex", "tool": "thieves_tools", "dc": 15})]:
        choice(identifier, "cloister_mid", label, ["scn-q2-check-door"],
               requires={"var": "infirmary_door_seen"}, check=chk, once=True,
               success=[_flag("opened_infirmary")], failure=[{"say": "잠긴 문이 열리지 않는다."}])
    choice("ext_infirmary_key", "cloister_mid", "관리인의 열쇠로 약품실 문을 연다", ["scn-q2-check-door", "scn-v8-zombie-monk"],
           once=True, requires={"item": "infirmary_key"}, effects=[_flag("opened_infirmary")])
    choice("ext_bodies_inspect", "cloister_bodies", "시신의 옷과 소지품을 확인한다", ["scn-s3-clue-bodies", "scn-s3-secret-villagers"],
           once=True, effects=[{"show": "scn-s3-clue-bodies"}, _flag("identified_missing"), {"show": identity}, _var("family_whereabouts_confirmed")])
    choice("ext_bodies_medicine", "cloister_bodies", "시신에 익사의 흔적이 있는지 살핀다", ["scn-s3-clue-bodies"],
           check={"ability": "wis", "skill": "medicine", "dc": 10}, once=True,
           success=[_var("bodies_examined"), {"say": "폐에 물이 없다. 익사한 것이 아님을 확인했다."}],
           failure=[{"say": "사인을 단정할 만큼 확인하지 못했다."}])
    choice("ext_garen_tools", "cloister_bodies", "가렌의 도구 두루마리를 가져간다", ["scn-q6-clue-garen"], once=True,
           requires={"flag": "identified_missing"}, effects=[{"show": "scn-q6-clue-garen"}, {"give": "tinkers_tools"}, _flag("took_garen_tools")])
    choice("ext_body_wounds", "cloister_bodies", "시신의 상처를 전장의 상처와 비교한다", ["scn-s3-clue-wounds"],
           actor="cls:fighter", once=True, effects=[{"show": "scn-s3-clue-wounds"}])
    choice("ext_body_tools", "cloister_bodies", "물속에 버려진 공구의 각인을 살핀다", ["scn-s3-clue-tools"],
           actor="cls:rogue", once=True, effects=[{"show": "scn-s3-clue-tools"}, _var("halvik_tool_evidence")])
    choice("ext_pit_inspect", "infirmary", "약품실 문턱과 바닥을 살핀다", ["scn-g-pit-trap"],
           requires={"not": {"condition": "in_pit"}},
           check={"ability": "int", "skill": "investigation", "dc": 15}, once=True,
           success=[_var("pit_seen"), {"say": "주변 바닥처럼 꾸민 구덩이 뚜껑을 발견했다."}],
           failure=[{"say": "바닥의 차이를 알아내지 못했다."}])
    choice("ext_pit_secure", "infirmary", "쐐기로 바닥 뚜껑을 고정한다", ["scn-g-pit-trap"], once=True,
           requires=_all({"item": "iron_spikes"}, {"not": {"condition": "in_pit"}}),
           effects=[{"disarm_trap": "hidden_pit"}, _var("infirmary_path_safe")])
    choice("ext_pit_cross", "infirmary", "확인한 구덩이를 피해 안쪽으로 건넌다", ["scn-g-pit-trap"], once=True,
           requires=_all({"var": "pit_seen"}, {"not": {"condition": "in_pit"}}),
           effects=[_var("infirmary_path_safe")])
    choice("ext_pit_step", "infirmary", "바닥을 밟고 안쪽으로 건넌다", ["scn-g-pit-trap"],
           requires=_all(_not_var("infirmary_path_safe"), {"not": {"condition": "in_pit"}}),
           effects=[{"trap": "hidden_pit"}])
    choice("ext_pit_assess", "infirmary", "구덩이 벽과 위쪽 출구를 살핀다", ["scn-g-pit-trap"],
           requires={"condition": "in_pit"},
           effects=[{"say": "입구는 10피트 위에 있고 벽은 매끈하다. 올라가려면 밧줄이나 등반 도구가 필요하다."}])
    choice("ext_pit_escape", "infirmary", "밧줄이나 등반 도구로 구덩이에서 나온다", ["scn-g-pit-trap"],
           requires=_all({"condition": "in_pit"}, {"any": [{"item": "rope"}, {"item": "climbing_gear"}]}),
           effects=[{"remove_condition": "in_pit"}, _var("infirmary_path_safe")])
    choice("ext_infirmary_loot", "infirmary_inner", "마른 선반의 치료 물품을 챙긴다", ["scn-q2-clue-loot", "scn-g-antitoxin"], once=True,
           effects=[{"show": "scn-q2-clue-loot"}, {"give": "potion_healing", "n": 2}, {"give": "wax_earplugs", "n": 4},
                    _flag("got_wax_plugs"), {"show": "scn-g-antitoxin"}, {"give": "antitoxin", "n": 2}])
    choice("ext_infirmary_rest", "infirmary", "문을 닫고 마른 약품실에서 긴 휴식을 한다", ["scn-h-rest-infirmary"],
           requires={"not": {"condition": "in_pit"}}, effects=[{"long_rest": {"cost_cp_per_person": 0}}])
    choice("ext_quarry_find", "infirmary_inner", "선반 뒤 벽의 이중 구조를 살핀다", ["scn-v8-quarry-door"],
           check={"ability": "wis", "skill": "perception", "dc": 13}, once=True,
           success=[_var("quarry_door_found")], failure=[{"say": "벽의 이음새를 찾아내지 못했다."}])
    choice("ext_quarry_records", "quarry_passage", "보급 상자와 위로 이어진 줄을 살핀다", ["scn-v8-quarry-crates", "scn-v8-quarry-cord"], once=True,
           effects=[{"show": "scn-v8-quarry-crates"}, {"show": "scn-v8-quarry-cord"}])
    choice("ext_quarry_collapse", "quarry_passage", "위쪽 통로의 무너진 바위를 조사한다", ["scn-v8-quarry-collapse"],
           check={"ability": "wis", "skill": "perception", "dc": 12}, once=True,
           success=[{"say": "암석은 안쪽에서 바깥쪽으로 밀려 무너졌다. 마을로 나갈 수 있는 길은 아니다."}],
           failure=[{"say": "바위가 통로를 막아 더 올라갈 수 없다."}])
    choice("ext_cells_relics", "monk_cells", "목찰과 남겨진 유품을 살핀다", ["scn-v8-cells-relics", "scn-v8-cells-tally"], once=True,
           effects=[{"show": "scn-v8-cells-relics"}, {"show": "scn-v8-cells-tally"}])
    choice("ext_cells_keeper", "monk_cells", "움직이는 수도사에게 접근한다", ["scn-v8-zombie-monk"],
           requires=_not_var("monk_zombies_resolved"), effects=[{"combat": "zombies", "on_victory": [_var("monk_zombies_resolved"), {"give": "infirmary_key"}]}])
    for identifier, label, chk in [
        ("ext_scriptorium_force", "필사실 문을 힘으로 밀어 연다", {"ability": "str", "skill": "athletics", "dc": 15}),
        ("ext_scriptorium_pick", "도둑 도구로 필사실 빗장을 들어 올린다", {"ability": "dex", "tool": "thieves_tools", "dc": 13})]:
        choice(identifier, "scriptorium_door", label, ["scn-s3-clue-door"], check=chk, path=True,
               success=[_var("scriptorium_open")], failure=[{"say": "빗장이 풀리지 않았다. 문과 쪽창을 다시 확인할 수 있다."}])
    choice("ext_scriptorium_cord", "scriptorium_door", "쪽창으로 늘어진 빗장 줄을 당겨 본다", ["scn-s3-clue-door"],
           once=True, effects=[_var("scriptorium_open"), {"say": "쪽창으로 나온 빗장 줄을 당겨 문을 열었다."}])
    choice("ext_net_notice", "scriptorium_hall", "책상 쪽 철사와 머리 위를 살핀다", ["scn-g-net-trap"],
           check={"ability": "wis", "skill": "perception", "dc": 11}, once=True,
           success=[{"disarm_trap": "falling_net"}, {"say": "철사와 매달린 그물을 찾아 피해 갈 수 있게 했다."}],
           failure=[{"say": "책상 쪽의 철사를 찾지 못했다."}])
    choice("ext_net_escape", "scriptorium_desks", "포박한 그물을 힘으로 벗어난다", ["scn-g-net-trap"],
           requires={"condition": "restrained"}, check={"ability": "str", "skill": "athletics", "dc": 10}, path=True,
           success=[{"remove_condition": "restrained"}], failure=[{"say": "그물이 아직 몸을 묶고 있다."}])
    choice("ext_rota_find", "scriptorium_desks", "서랍의 이중 바닥을 살핀다", ["scn-q3-check-rota", "scn-q4-payoff-lullaby"],
           check={"ability": "int", "skill": "investigation", "dc": 13}, once=True,
           success=[_flag("found_rota"), {"show": "scn-q3-clue-rota"}],
           failure=[{"say": "서랍 아래에서 더 찾지 못했다."}])
    choice("ext_armor_inspect", "armor_corner", "갑옷 발치의 교대 당번 일지를 읽는다", ["scn-g-armor-records"],
           once=True, effects=[{"show": "scn-g-armor-records"}, _var("armor_ritual_seen")])
    choice("ext_armor_ritual", "armor_corner", "기록을 내려놓고 교대 의식의 동작을 취한다", ["scn-q7-check-armor-ritual"],
           requires={"var": "armor_ritual_seen"}, check={"ability": "int", "skill": "history", "dc": 13}, once=True,
           success=[_flag("armor_calmed"), _flag("armor_resolved"), {"say": "갑옷이 천천히 무릎을 꿇고 움직임을 멈춘다."}],
           failure=[{"combat": "armor", "on_victory": [_flag("armor_resolved")], "on_peace": [_flag("armor_resolved")]}])
    choice("ext_armor_attack", "armor_corner", "기록물에 손대지 않고 구석의 갑옷을 먼저 공격한다", ["scn-s4-monster-armor"],
           requires={"not": {"flag": "armor_resolved"}},
           effects=[{"say": "무기가 판금에 부딪히자 투구 안쪽에서 푸르스름한 빛이 번쩍인다. 갑옷이 삐걱이며 벽에서 떨어져 나온다!"},
                    {"combat": "armor", "on_victory": [_flag("armor_resolved")], "on_peace": [_flag("armor_resolved")]}])
    choice("ext_ledger_read", "scriptorium_shelves", "살아남은 장부와 평면도를 읽는다", ["scn-s4-clue-ledger", "scn-g-shelves-more"],
           once=True, effects=[{"show": "scn-s4-clue-ledger"}, {"show": "scn-g-shelves-more"}])
    choice("ext_diary_find", "scriptorium_shelves", "서가 아래 밀랍 병을 찾는다", ["scn-v8-diary-find"],
           check={"ability": "int", "skill": "investigation", "dc": 12}, once=True,
           success=[_flag("found_monk_diary"), {"show": "scn-v8-diary-first"}], failure=[{"say": "서가 아래에서 병을 찾지 못했다."}])
    choice("ext_bell_pattern", "stairs_down", "종소리의 박자를 세어 본다", ["scn-v8-sos-pattern"],
           check={"ability": "wis", "skill": "perception", "dc": 12}, once=True,
           success=[_var("sos_pattern_noticed"), {"say": "세 번, 쉼, 세 번의 박자가 되풀이된다."}], failure=[{"say": "박자가 아직 불규칙하게 들린다."}])
    choice("ext_bell_inspect", "bell_underside", "종의 아가리와 사슬을 살핀다", ["scn-s5-clue-bell"],
           once=True, effects=[{"show": "scn-s5-clue-bell"}, {"show": "scn-s5-clue-chain"}])
    choice("ext_shadow_avoid", "bell_chamber", "빛을 끄고 그림자와 거리를 벌린다", ["scn-s5-monster-shadows"],
           effects=[_var("shadows_hidden"), {"say": "빛이 꺼지자 물 위의 그림자들이 어둠 속으로 숨는다."}])
    choice("ext_shadow_fight", "bell_chamber", "다가오는 그림자들과 맞선다", ["scn-s5-monster-shadows"],
           requires=_not_var("shadows_resolved"), effects=[{"combat": "shadows", "on_victory": [_var("shadows_resolved")], "on_avoid": [_var("shadows_hidden")]}])
    # 원문: 가장 작은 그림자가 인형에 반응해 다음 한 라운드 공격하지 않는다. 그림자 전투의 첫 공격 차례에 한 번 적용한다.
    choice("ext_doll_call", "bell_chamber", "리나의 이름을 부르며 인형을 보여 준다", ["scn-q1-payoff-doll"],
           requires=_all({"flag": "identified_missing"}, {"item": "rina_doll"},
                         _not_var("rina_shadow_paused"), _not_var("shadows_resolved")),
           effects=[{"show": "scn-q1-payoff-doll"},
                    {"say": "종실의 그림자 가운데 몸집이 가장 작은 하나가 인형을 향해 머리를 돌린다."},
                    _var("rina_shadow_paused")])
    choice("ext_last_pages", "bell_tongue", "문어를 피해 밀랍 병을 가져온다", ["scn-v8-lastpages-find"],
           check={"ability": "dex", "skill": "stealth", "dc": 14}, once=True,
           success=[_flag("found_last_pages")], failure=[{"combat": "octopus", "on_victory": [_flag("found_last_pages")]}])
    choice("ext_sluice_inspect", "sluice_works", "두 기어와 물이 들어오는 구멍을 조사한다", ["scn-s5-secret-sluice", "scn-s5-secret-halvik-truth"],
           once=True, effects=[{"show": sluice}, {"show": breach}, _var("sluice_understood"), _var("halvik_breach_evidence")])
    choice("ext_darts_notice", "sluice_works", "기어 사이 압력판과 벽의 구멍을 살핀다", ["scn-g-darts-trap"],
           check={"ability": "wis", "skill": "perception", "dc": 15}, once=True,
           success=[_var("darts_seen")], failure=[{"say": "기어 사이에서 장치를 찾아내지 못했다."}])
    choice("ext_darts_secure", "sluice_works", "쐐기로 압력판을 고정한다", ["scn-g-darts-trap"], once=True,
           requires=_all({"var": "darts_seen"}, {"item": "iron_spikes"}), effects=[{"disarm_trap": "poisoned_darts"}])
    choice("ext_gears_service", "sluice_works", "가렌의 도구로 녹슨 기어를 손본다", ["scn-q6-payoff-gears"],
           requires={"flag": "took_garen_tools"}, check={"ability": "dex", "dc": 12}, once=True,
           success=[_var("gears_serviced"), {"say": "녹슨 이를 갈고 기름을 먹여 기어가 부드러워졌다. 동시에 돌리는 조건은 그대로다."}],
           failure=[{"say": "기어가 아직 뻣뻣하다."}])
    choice("ext_earplugs_wear", "bell_chamber", "밀랍 귀마개를 낀다", ["scn-q2-payoff-plugs"],
           requires={"item": "wax_earplugs"}, effects=[_var("wax_plugs_worn")])
    choice("ext_stair_ascent", "belfry_stair", "사슬을 붙잡고 종루 단으로 오른다", ["scn-s6-check-stair-pull"],
           effects=[_var("extension_stair_attempt")])
    choice("ext_final_inspect", "belfry_platform", "타종 장치와 남은 교대 기록을 살핀다", ["scn-s6-secret-voice"], once=True,
           effects=[_flag("knows_living_voice"), {"show": voice}])
    choice("ext_wait_halvik", "belfry_platform", "단의 입구를 살피며 잠시 기다린다", ["scn-s6-npc-halvik-arrives"],
           requires=_not_var("halvik_arrived"), effects=[{"say": "계단 아래의 발소리에 귀를 기울인다."}])
    choice("ext_confront_halvik", "belfry_platform", "지금까지 확인한 증거를 할빅에게 내민다", ["scn-q8-check-confront"],
           target_npc="할빅", interaction="talk",
           requires=_all({"var": "halvik_arrived"}, _not_var("halvik_confessed")), effects=[_var("extension_confront_attempt")])
    choice("ext_answer_call", "belfry_platform", "일지의 마지막 기록을 보여 주고 응답을 부탁한다", ["scn-v8-halvik-neglect", "scn-v8-ending-answer"],
           target_npc="할빅", interaction="talk",
           once=True, requires=_all({"var": "halvik_arrived"}, {"flag": "found_last_pages"}),
           effects=[_flag("answered_the_call"), _flag("halvik_confessed"), _var("halvik_confessed"),
                    {"say": "할빅이 이름을 부른다. ‘칼릭, 내가 왔소. 밧줄을 내리지 못했소.’ 응답을 받은 망령이 타종을 멈춘다."}])
    choice("ext_ending_toll_self", "belfry_platform", "단에 남아 종을 치며 목소리를 겹친다", ["scn-s6-ending-toll"],
           once=True, requires={"flag": "knows_living_voice"}, effects=[_var("extension_ending_toll", "player")])
    choice("ext_ending_toll_halvik", "belfry_platform", "할빅에게 첫 당번을 맡기고 교대를 약속한다", ["scn-s6-ending-toll", "scn-q3-ending-rota"],
           target_npc="할빅", interaction="talk",
           once=True, requires=_all({"flag": "knows_living_voice"}, {"var": "halvik_arrived"},
                                   {"any": [{"var": "halvik_confessed"}, {"flag": "found_rota"}]}),
           effects=[_var("extension_ending_toll", "halvik")])
    choice("ext_ending_toll_sera", "belfry_platform", "세라의 서약을 받아 마을의 교대를 시작한다", ["scn-q9-ending-pledge"],
           target_npc="세라", interaction="talk",
           once=True, requires=_all({"flag": "knows_living_voice"}, {"flag": "sera_pledge"}),
           effects=[_var("extension_ending_toll", "sera")])
    choice("ext_ending_drain", "sluice_works", "갑옷과 양쪽 기어를 동시에 돌려 수문 복구를 시작한다", ["scn-s5-secret-sluice", "scn-q7-payoff-armor", "scn-s6-ending-drain"],
           requires=_all({"var": "sluice_understood"}, {"flag": "armor_calmed"}, {"flag": "knows_living_voice"}),
           effects=[_var("extension_drain_attempt")])
    choice("ext_ending_flee", "belfry_platform", "봉인 복구를 포기하고 지상으로 돌아간다", ["scn-s6-ending-flee"],
           once=True, effects=[_var("extension_ending_flee")])
    choice("ext_report_family", "village_square", "확인한 가족의 생사와 소지품을 세라에게 전한다", ["scn-s3-secret-villagers", "scn-q1-npc-sera"],
           target_npc="세라", interaction="talk", operation="report", report_topic="family_fate",
           report_facts={"deaths_confirmed": ["토브", "리나"], "family_search_completed": True},
           once=True, requires=_all({"flag": "identified_missing"}, {"var": "sera_help_accepted"}),
           effects=[_var("family_search_resolved"), _var("family_search_reported"),
                    {"say": "시신의 소지품을 대조해 토브와 리나의 사망을 확인했다는 사실을 세라에게 전했다."}])
    choice("ext_sera_pledge", "village_square", "봉인을 지킬 교대 계획을 세라와 상의한다", ["scn-q9-npc-sera-arrives", "scn-q9-ending-pledge"],
           target_npc="세라", interaction="talk",
           once=True, requires=_all({"var": "family_search_resolved"}, {"flag": "knows_living_voice"}),
           effects=[_flag("sera_pledge"), {"say": "세라가 교대 약속에 응한다. ‘이 마을에서 한 사람씩 올라가겠어요. 내가 처음이 될게요.’"}])

    # 수색 완료와 초반 물길의 중간 보고를 분리합니다.
    for scene in c.scenes:
        quest = scene.get("quest_log", {}).get("family_search")
        if quest:
            quest["completed_when"] = {"var": "family_search_resolved"}
            quest["scope_note"] = "소지품으로 생사를 확인하고 세라에게 직접 전했을 때 수색 보고가 완료된다. 구출을 뜻하지 않는다."
    for number, scene in scenes.items():
        c.scene_titles[number] = scene["title"]
        c.scene_status[number] = "playable"
        c.scenes = [row for row in c.scenes if row["scene"] != number]
        c.scenes.append(scene)
    c._check_trap_refs()
    c = _install_scene3(c)
    c.campaign_chapter_source = "legacy"
    c.chapter_installation = {"provider": "legacy", "version": EXTENSION_VERSION, "automatic_activation": True}
    return _install_scenario_chapters(c) if mode == "scenario_rag_preview" else c


class CampaignProgressionMixin:
    """원본 엔진에 없는 시나리오 연결만 보조합니다. 규칙 계산은 원본 함수를 씁니다."""

    def _chapter_contract_sync(self):
        """실제 행동·전투가 확정한 동일 의미의 완료 상태만 연결합니다."""
        if getattr(self.c, "campaign_chapter_source", None) != "scenario_rag_preview":
            return
        progress, flags = self.s.vars, self.s.flags
        if progress.get("gears_oiled") is True or progress.get("gears_serviced") is True:
            progress["gears_oiled"] = progress["gears_serviced"] = True
        for flag, variable in (("halvik_hole_found", "halvik_breach_evidence"),
                               ("shadows_resolved", "shadows_resolved")):
            if flag in flags or progress.get(variable) is True:
                flags.add(flag)
                progress[variable] = True

    def _campaign_resolve_requested_ending(self):
        """기존 완료 처리를 한 경로로 사용하며 포기는 실제 귀환만 시작합니다."""
        events = []
        if self.s.vars.pop("extension_ending_drain", False):
            self.s.vars["chapter_drain_pending"] = True
            events.append(Event("say", "수문실로 돌아가 양쪽 기어를 유지하며 물을 빼기로 했다. 먼저 왔던 길을 따라 수문실로 돌아가자."))
        if self.s.vars.pop("extension_drain_start", False):
            events += self._chapter_start_drain()
        keeper = self.s.vars.pop("extension_ending_toll", None)
        if keeper:
            events += self._campaign_finish("toll", keeper)
        if self.s.vars.pop("extension_ending_flee", False):
            self.s.vars.pop("chapter_drain_pending", None)
            self.s.vars["campaign_flee_pending"] = True
            events += self._enter("belfry_stair")
            events.append(Event("say", "복구를 포기하고 돌아가기로 했다. 올라온 길과 준비한 밧줄을 따라 지상으로 돌아가자."))
        return events

    def _chapter_drain_ready(self):
        """조회만으로 상태를 바꾸지 않고 현재 기어 준비를 확인합니다."""
        progress = self.s.vars
        if (getattr(self.c, "campaign_chapter_source", None) != "scenario_rag_preview"
                or self.s.room != "sluice_works" or self.s.combat or self.s.pending or self.s.ended
                or not progress.get("chapter_drain_pending") or not progress.get("chapter_gears_committed")
                or progress.get("chapter_gears_choice") not in CHAPTER_GEAR_CHOICES
                or "sluice_closed" not in self.s.flags or progress.get("campaign_flee_pending")
                or self.s.flags.intersection({"ending_toll", "ending_drain", "ending_flee"})):
            return False
        crew = progress.get("chapter_gears_crew")
        return ((crew == "armor" and "armor_calmed" in self.s.flags)
                or (crew == "solo" and self.s.has_item("rope") and self.s.has_item("iron_spikes")))

    def _chapter_start_drain(self):
        """실제 준비를 마친 수문실에서만 배수를 시작합니다.

        sw_gears_*의 판정과 갑옷 자동 성공을 다시 굴리지 않습니다.
        원문에 없는 라운드별 행동 비용이나 적 수 변경은 추가하지 않습니다.
        """
        progress = self.s.vars
        if not self._chapter_drain_ready():
            raise ValueError("수문실에서 양쪽 기어의 준비와 복구 계획을 먼저 확인해야 합니다.")
        progress.update(drain_started_at=self.s.minutes, drain_active=True, chapter_drain_active=True)
        encounter = "extension_ending2_answered" if "answered_the_call" in self.s.flags else "ending2_hold"
        events = [Event("say", "양쪽 기어를 유지하자 물이 빠지기 시작한다. 배수가 끝나려면 열 분 동안 버텨야 한다.")]
        return events + self.start_combat(encounter)

    def _chapter_ward_ready(self):
        """전투 밖 보호 기도를 실제로 시전할 수 있는지 확인합니다."""
        spell = self.c.rules["spells"][CHAPTER_WARD_SPELL]
        hero = self.hero
        return bool(getattr(self.c, "campaign_chapter_source", None) == "scenario_rag_preview"
            and self.s.room == "belfry_stair" and not self.s.combat and not self.s.pending and not self.s.ended
            and hero.can_act() and hero.cls == "cleric" and CHAPTER_WARD_SPELL in hero.spells
            and hero.concentration != CHAPTER_WARD_SPELL and CHAPTER_WARD_SPELL not in hero.conditions
            and self.s.has_item(spell["material"]) and self._slot_level(hero, spell["level"]) is not None)

    def _chapter_cast_ward(self):
        """기존 보호 주문의 자원·집중·지속 시간을 전투 밖 시전에 연결합니다.

        전투 중 _cast와 동일한 규칙 표를 사용하되, 없는 전투 차례를 만들지는 않습니다.
        원문 행동의 공개 문장과 완료 기록은 이어지는 _run_choice가 처리합니다.
        """
        if not self._chapter_ward_ready():
            raise ValueError("보호 기도에 필요한 성수와 주문 슬롯, 시전 상태를 먼저 확인해야 합니다.")
        spell, hero = self.c.rules["spells"][CHAPTER_WARD_SPELL], self.hero
        level = self._slot_level(hero, spell["level"])
        hero.resources["slots"][level - 1] -= 1
        self.s.inventory[spell["material"]] -= 1
        self._end_concentration(hero)
        hero.concentration = CHAPTER_WARD_SPELL
        hero.conditions[CHAPTER_WARD_SPELL] = spell["minutes"]
        return [Event("spell", f"보호 기도: {level}레벨 주문 슬롯과 성수 한 병을 사용했다. 보호 효과에 집중한다 (최대 {spell['minutes']}분).",
                      {"spell": CHAPTER_WARD_SPELL, "level": level, "material": spell["material"],
                       "minutes": spell["minutes"], "concentration": True, "source_card": "scn-h-cleric-protection"})]

    def _scene3_attuned(self, item, char=None):
        return ((char is None or char.id == self.hero.id) and self.s.has_item(item)
                and item in self.s.vars.get("attuned_items", []))

    def _chapter_magic_enabled(self):
        return getattr(self.c, "campaign_chapter_source", None) == "scenario_rag_preview"

    def _chapter_cloak_active(self, item, char=None):
        """소유·착용·동조가 모두 맞는 한 벌의 망토만 효과를 냅니다."""
        return (self._chapter_magic_enabled() and self._scene3_attuned(item, char)
                and self.s.vars.get("magic_loadout", {}).get("cloak") == item)

    def _chapter_caster(self, char):
        return (isinstance(char.spellcasting, str) and char.spellcasting in ABILITY_KO
                and bool(char.cantrips or char.spells))

    def _chapter_mace_ready(self, char):
        return (self._chapter_magic_enabled() and char.id == self.hero.id
                and self.s.has_item("mace_plus1") and "mace_plus1" in char.weapons)

    def armor_class(self, char):
        value = super().armor_class(char)
        if (self._chapter_magic_enabled() and char.id == self.hero.id and char.shield is True
                and self.s.has_item("shield_plus1")
                and self.s.vars.get("magic_loadout", {}).get("shield") == "shield_plus1"):
            value += 1  # 일반 방패의 +2는 원본 계산에 이미 포함되어 있습니다.
        return value + int(self._chapter_cloak_active("cloak_protection", char))

    def weapon_attack(self, char, wid):
        ability, bonus = super().weapon_attack(char, wid)
        return ability, bonus + int(wid == "mace_plus1" and self._chapter_mace_ready(char))

    def combat_choices(self):
        rows = super().combat_choices()
        return [row for row in rows if not row.id.startswith("cmb:attack:mace_plus1:")
                or self._chapter_mace_ready(self.hero)]

    def _hero_weapon_attack(self, wid, target):
        if wid != "mace_plus1":
            return super()._hero_weapon_attack(wid, target)
        if not self._chapter_mace_ready(self.hero):
            raise ValueError("실제로 소유하고 준비한 마법 철퇴만 사용할 수 있습니다.")
        # 이 철퇴는 근접·비기교 무기입니다. 원본 굴림·피해·저항 처리를 재사용하며
        # 비마법 무기에만 해당하는 점액 부식은 적용하지 않습니다.
        weapon = self.c.rules["weapons"][wid]
        ability, bonus = self.weapon_attack(self.hero, wid)
        hit, critical, _mode_used, event = self._attack_roll(target, bonus, weapon["name"] + " 공격")
        if not hit:
            return [event]
        damage, rolls = self._roll_damage(weapon["damage"], critical)
        modifier = self.hero.mod(ability)
        why = weapon["name"]
        return [event] + self._hurt_monster(target, max(0, damage + modifier),
                                           weapon["type"], critical, why)

    def _apply(self, effects, actor):
        before = self.s.inventory.get("mace_plus1", 0)
        events = super()._apply(effects, actor)
        if (self._chapter_magic_enabled() and self.s.inventory.get("mace_plus1", 0) > before
                and "mace_plus1" not in self.hero.weapons):
            self.hero.weapons.append("mace_plus1")
            events.append(Event("status", "+1 철퇴를 공격에 사용할 수 있게 준비했다.",
                                {"item": "mace_plus1", "equipped": True}))
        return events

    def roll_check(self, char, chk, method_index=None):
        selected = self.selected_check(char, chk, method_index)
        if (selected.get("ability") != "dex" or selected.get("skill") != "stealth"
                or not self._chapter_cloak_active("cloak_elvenkind", char)):
            return super().roll_check(char, chk, method_index)
        modifier, name = self.check_mod(char, selected)
        mode = _mode(True, "poisoned" in char.conditions)
        die, rolls = self.dice.d20(mode)
        total, dc = die + modifier, selected["dc"]
        success = total >= dc
        tag = " (엘프의 망토: 이점)" if mode == "advantage" else " (망토의 이점·중독의 불리 상쇄)"
        text = (f"{char.name}의 {name} 판정: d20 {rolls if len(rolls) > 1 else die} "
                f"{modifier:+d} = {total} vs DC {dc} → {'성공' if success else '실패'}{tag}")
        return success, Event("check", text, {"char": char.id, "roll": die, "rolls": rolls,
            "mod": modifier, "total": total, "dc": dc, "success": success,
            "method_index": method_index, "ability": selected["ability"],
            **{key: selected[key] for key in ("skill", "tool") if key in selected}})

    def check_mod(self, char, chk):
        modifier, label = super().check_mod(char, chk)
        if (getattr(self.c, "campaign_chapter_source", None) == "scenario_rag_preview"
                and chk.get("tool") == "tinkers_tools"):
            label = label.replace("tinkers_tools", "땜장이 도구")
        if self._scene3_attuned("luckstone", char):
            modifier += 1
            label += " · 행운석 +1"
        if (self._scene3_attuned("gloves_swimming_climbing", char)
                and chk.get("ability") == "str" and chk.get("skill") == "athletics"
                and chk.get("movement_context") in {"climb", "swim"}):
            modifier += 5
            label += " · 헤엄·등반용 장갑 +5"
        return modifier, label

    def save_mode(self, char, ability, avoids=None, advantage=False):
        if avoids == "poisoned" and self._scene3_attuned("periapt_health", char):
            advantage = True
        return super().save_mode(char, ability, avoids, advantage)

    def roll_save(self, char, ability, dc, advantage=False, avoids=None):
        success, event = super().roll_save(char, ability, dc, advantage, avoids)
        labels = []
        if self._scene3_attuned("luckstone", char):
            labels.append("행운석 +1")
        if self._chapter_cloak_active("cloak_protection", char):
            labels.append("보호의 망토 +1")
        extra = len(labels)
        if extra:
            old_mod, old_total = event.data["mod"], event.data["total"]
            event.data.update(mod=old_mod + extra, total=old_total + extra, success=old_total + extra >= dc)
            success = event.data["success"]
            before, _, after = event.text.partition("→")
            tag = " (이점)" if "(이점)" in after else " (불리)" if "(불리)" in after else ""
            event.text = (before.replace(f"{old_mod:+d} = {old_total}", f"{old_mod + extra:+d} = {old_total + extra}")
                          + "→ " + ("성공" if success else "실패") + tag + " (" + " · ".join(labels) + ")")
        return success, event

    def _death_save(self, char):
        """활성 보호 망토의 보너스만 더하고 원본 죽음·안정화 처리를 따릅니다."""
        if not self._chapter_cloak_active("cloak_protection", char):
            return super()._death_save(char)
        state = char.conditions["dying"]
        natural, _ = self.dice.d20()
        if natural == 20:
            char.conditions.pop("dying")
            char.hp = 1
            return [Event("check", f"{char.name}의 죽음 구원 굴림: d20 20 → 기적처럼 의식을 되찾았다! HP 1/{char.max_hp}")]
        die, note = natural, ""
        if die <= 9 and self.s.has_item(PERIAPT_WOUND):
            # 원본 펜던트는 1도 10으로 바꿉니다. 망토는 주사위 눈을 바꾸지 않습니다.
            note, die = f" (상처 봉합의 부적: {die} → 10)", 10
        bonus = 1 + int(self._scene3_attuned("luckstone", char))
        total = die + bonus
        if die == 1:
            state["fail"] += 2
            result = "실패 2회 (1)"
        elif total >= 10:
            state["success"] += 1
            result = "성공"
        else:
            state["fail"] += 1
            result = "실패"
        labels = "보호의 망토 +1" + (" · 행운석 +1" if bonus == 2 else "")
        events = [Event("check", f"{char.name}의 죽음 구원 굴림: d20 {die}{note} {bonus:+d} = {total} "
                        f"→ {result} (성공 {state['success']} / 실패 {state['fail']}) ({labels})",
                        {"char": char.id, "actor": char.id, "side": "player", "save": "death",
                         "roll": natural, "effective_roll": die, "mod": bonus, "total": total,
                         "dc": 10, "success": die != 1 and total >= 10})]
        if state["fail"] >= 3:
            events += self._die(char, "죽음 구원 실패 3회")
        elif state["success"] >= 3:
            events += self._make_stable(char)
        return events

    def _scene3_next_dawn(self):
        """명시된 세계 시계를 우선하고, 없으면 경과분 0=첫날 새벽으로 둔다.

        1440분 주기는 SRD 규칙 자체가 아니라 절대 시각이 없는 게임의 시계 적용 방식이다.
        긴 휴식 완료마다 재충전하지 않으며 기존 저장의 경과분을 변경하지 않는다.
        """
        progress, now = self.s.vars, self.s.minutes
        explicit = progress.get("next_dawn_minute")
        if type(explicit) is int and explicit > now:
            return explicit
        clock = progress.get("world_clock", {})
        hour = clock.get("hour") if isinstance(clock, dict) else None
        hour = progress.get("world_hour", hour)
        if type(hour) in (int, float) and 0 <= hour < 24:
            minute = clock.get("minute", 0) if isinstance(clock, dict) else 0
            if type(minute) is int and 0 <= minute < 60:
                return now + int((360 - (hour * 60 + minute)) % 1440 or 1440)
        offset = progress.get("world_dawn_offset_minutes", 0)
        if type(offset) is not int:
            offset = 0
        return now + ((offset - now) % 1440 or 1440)

    def _pass_time(self, minutes):
        before = self.s.minutes
        events = super()._pass_time(minutes)
        elapsed = self.s.minutes - before
        # 기존 저장에 명시적인 세계 시계가 있을 때만 그 시계도 함께 진행한다.
        # 시계가 없는 장면1/2의 상태에는 새 필드를 만들지 않는다.
        clock = self.s.vars.get("world_clock")
        if isinstance(clock, dict) and type(clock.get("hour")) in (int, float):
            current = clock["hour"] * 60 + clock.get("minute", 0) + elapsed
            clock.update(hour=int(current // 60) % 24, minute=int(current % 60))
        hour = self.s.vars.get("world_hour")
        if type(hour) in (int, float):
            self.s.vars["world_hour"] = (hour + elapsed / 60) % 24
        return events

    def _scene3_magic_choices(self):
        if self.s.ended or self.s.pending or not self.hero.can_act() or "in_pit" in self.hero.conditions:
            return []
        rows = []
        bound = self.s.vars.get("attuned_items", [])
        room = self.c.rooms[self.s.room]
        safe = room.get("rest") in {"short", "long"} and (self.s.room != "infirmary" or self.s.vars.get("pit_safe"))
        if not self.s.combat and safe and len(bound) < 3:
            for item in SCENE3_MAGIC:
                if self.s.has_item(item) and item not in bound:
                    rows.append(ChoiceView("attune:" + item, self.c.items[item]["name"] + "에 집중해 동조한다 (짧은 휴식 1시간)",
                                           [self.hero.id], self.hero.id, key="attune-" + item))
        turn = self.s.combat.get("turn") if self.s.combat else None
        if (self._scene3_attuned("periapt_health") and self.hero.hp < self.hero.max_hp
                and self.s.minutes >= self.s.vars.get("periapt_health_recharge_at", 0)
                and (not self.s.combat or turn and turn.get("action", 0) > 0 and not turn.get("surged"))):
            left = self._scene3_next_dawn() - self.s.minutes
            rows.append(ChoiceView("magic:periapt_health", f"건강의 펜던트로 {spread('2d4+2')} 회복한다 (마법 행동, 다음 새벽까지 {left // 60}시간 {left % 60}분)",
                                   [self.hero.id], self.hero.id, key="periapt"))
        return rows + self._chapter_magic_choices()

    def _chapter_plain_shield_owned(self):
        setup = self.s.vars.get("setup", {})
        equipped = setup.get("equipped_items", {}) if isinstance(setup, dict) else {}
        return self.s.has_item("shield") or isinstance(equipped, dict) and equipped.get("shield", 0) > 0

    def _chapter_magic_choices(self):
        """현재 상태만 읽습니다. 조회로 물품·장착·동조·충전 상태를 만들지 않습니다."""
        if (not self._chapter_magic_enabled() or self.s.ended or self.s.pending
                or not self.hero.can_act() or any(condition in self.hero.conditions
                    for condition in ("in_pit", "incapacitated", "unconscious", "dead"))):
            return []
        rows, hero = [], self.hero
        bound = self.s.vars.get("attuned_items", [])
        loadout = self.s.vars.get("magic_loadout", {})

        def add(identifier, label):
            rows.append(ChoiceView(identifier, label, [hero.id], hero.id, key=identifier))

        if not self.s.combat:
            if self.s.has_item("shield_plus1") and (loadout.get("shield") != "shield_plus1" or not hero.shield):
                add("equip:shield_plus1", "+1 방패를 든다 (현재 미사용, 방어도 +1 추가)")
            if self._chapter_plain_shield_owned() and (loadout.get("shield") == "shield_plus1" or not hero.shield):
                add("equip:shield", "일반 방패를 든다")
            if hero.shield:
                add("unequip:shield", "들고 있는 방패를 내려놓는다")
            if self.s.has_item("mace_plus1"):
                if "mace_plus1" in hero.weapons:
                    add("unequip:mace_plus1", "+1 철퇴를 공격 준비에서 뺀다 (현재 준비됨)")
                else:
                    add("equip:mace_plus1", "+1 철퇴를 공격에 사용할 수 있게 준비한다")
            for item in ("cloak_elvenkind", "cloak_protection"):
                if self.s.has_item(item) and loadout.get("cloak") != item:
                    state = "동조됨" if item in bound else "동조 필요"
                    add("equip:" + item, josa(self.c.items[item]["name"], "를") + " 입는다 (" + state + ", 망토 한 벌)")
            if loadout.get("cloak"):
                item = loadout["cloak"]
                state = "효과 활성" if self._chapter_cloak_active(item) else "동조 필요"
                add("unequip:cloak", josa(self.c.items[item]["name"], "를") + " 벗는다 (현재 착용, " + state + ")")
            room = self.c.rooms[self.s.room]
            safe = room.get("rest") in {"short", "long"} and (self.s.room != "infirmary" or self.s.vars.get("pit_safe"))
            if safe and hero.hp >= 1:
                for item in CHAPTER_MAGIC_ATTUNED:
                    if (len(bound) < 3 and self.s.has_item(item) and item not in bound
                            and (item != "pearl_power" or self._chapter_caster(hero))):
                        add("attune:" + item, self.c.items[item]["name"] + "에 집중해 동조한다 (짧은 휴식 1시간)")
                for item in (*SCENE3_MAGIC, *CHAPTER_MAGIC_ATTUNED):
                    if self._scene3_attuned(item) and not self.c.items[item].get("cursed"):
                        add("unattune:" + item, self.c.items[item]["name"] + "의 동조를 해제한다 (별도 짧은 휴식 1시간)")
        turn = self.s.combat.get("turn", {}) if self.s.combat else None
        if (self._scene3_attuned("pearl_power") and self._chapter_caster(hero)
                and self.s.minutes >= self.s.vars.get("pearl_power_recharge_at", 0)
                and (not self.s.combat or turn.get("action", 0) > 0 and not turn.get("surged"))):
            current, maximum = hero.resources.get("slots", []), self.class_value(hero, "slots", [])
            for level in range(1, min(3, len(maximum), len(current)) + 1):
                if type(current[level - 1]) is int and 0 <= current[level - 1] < maximum[level - 1]:
                    add(f"magic:pearl_power:{level}", f"마력의 진주로 소모한 {level}레벨 주문 슬롯 하나를 회복한다 (마법 행동)")
        return rows

    def _chapter_equip_magic(self, identifier):
        operation, item = identifier.split(":", 1)
        loadout = self.s.vars.setdefault("magic_loadout", {})
        equipped = operation == "equip"
        if item in {"shield", "shield_plus1"}:
            self.hero.shield = equipped
            loadout["shield"] = "shield_plus1" if equipped and item == "shield_plus1" else None
        elif item == "mace_plus1":
            if equipped:
                self.hero.weapons.append(item)
            else:
                self.hero.weapons.remove(item)
        else:
            loadout["cloak"] = item if equipped else None
        name = self.c.items[item]["name"] if item in self.c.items else "망토"
        return [Event("status", name + (" 장착·준비를 마쳤다." if equipped else " 장착·준비를 해제했다.")
                      + " 동조와 재충전 기록은 유지된다.",
                      {"item": item, "equipped": equipped,
                       "magic_loadout": dict(loadout), "ac": self.armor_class(self.hero)})]

    def _scene3_magic_choose(self, identifier, actor_id, method_index):
        offered = {row.id: row for row in self._scene3_magic_choices()}
        if identifier not in offered or actor_id not in (None, self.hero.id) or method_index is not None:
            raise ValueError("현재 실행할 수 없는 마법 물품 행동입니다.")
        if identifier.startswith(("equip:", "unequip:")):
            return self._chapter_equip_magic(identifier)
        if identifier.startswith(("attune:", "unattune:")):
            releasing = identifier.startswith("unattune:")
            item = identifier.split(":", 1)[1]
            before = self.hero.hp
            events = self._pass_time(60)
            interrupted = (self.s.combat or self.s.ended or self.hero.hp < before or not self.hero.can_act()
                           or any(event.kind == "damage" or event.data.get("test") == "initiative"
                                  or event.kind == "spell" and event.data.get("level", 1) > 0 for event in events))
            if interrupted:
                text = "동조 해제는 이루어지지 않아 기존 동조를 유지한다." if releasing else "동조는 이루어지지 않았다."
                return events + [Event("say", "휴식 중 위험이 닥쳐 집중이 끊겼다. " + text)]
            bound = self.s.vars.setdefault("attuned_items", [])
            if self._chapter_magic_enabled() and (not self.s.has_item(item)
                    or not releasing and (len(bound) >= 3 or item == "pearl_power" and not self._chapter_caster(self.hero))
                    or releasing and (item not in bound or self.c.items[item].get("cursed"))):
                return events + [Event("say", "휴식이 끝났지만 물품의 소유·동조 조건이 달라져 동조 기록은 변경하지 않았다.")]
            if releasing:
                bound.remove(item)
            elif item not in bound:
                bound.append(item)
            text = ("에 한 시간 집중해 동조를 해제했다. 물품의 소유·착용·재충전 기록은 유지된다." if releasing else
                    "에 한 시간 집중해 동조를 마쳤다. 물품을 몸에 지니고 사용할 수 있다.")
            events.append(Event("rest", self.c.items[item]["name"] + text,
                                {"item": item, "attuned": not releasing, "minutes": 60}))
            if self._hd_useful(self.hero):
                self.s.pending = {"type": "hit_dice"}
                events.append(Event("status", "짧은 휴식으로 체력 주사위를 사용할 수 있다."))
            else:
                events += self._finish_short_rest()
            return events
        if identifier.startswith("magic:pearl_power:"):
            level = int(identifier.rsplit(":", 1)[1])
            self.hero.resources["slots"][level - 1] += 1
            if self.s.combat:
                self.s.combat["turn"]["action"] -= 1
            ready = self._scene3_next_dawn()
            self.s.vars["pearl_power_recharge_at"] = ready
            remaining = ready - self.s.minutes
            return [Event("status", f"마력의 진주로 소모한 {level}레벨 주문 슬롯 하나를 회복했다. "
                          f"다음 새벽까지 {remaining // 60}시간 {remaining % 60}분 후 다시 사용할 수 있다.",
                          {"item": "pearl_power", "slot_level": level, "restored": 1,
                           "recharge_at": ready, "magic_action": True})]
        if self.s.combat:
            self.s.combat["turn"]["action"] -= 1
        amount, rolls = self.dice.roll("2d4+2")
        before = self.hero.hp
        self.hero.hp = min(self.hero.max_hp, self.hero.hp + amount)
        ready = self._scene3_next_dawn()
        self.s.vars["periapt_health_recharge_at"] = ready
        remaining = ready - self.s.minutes
        return [Event("status", f"건강의 펜던트: {amount} 회복. "
                      f"HP {before} → {self.hero.hp}/{self.hero.max_hp}. 다음 새벽까지 게임 시간 {remaining // 60}시간 {remaining % 60}분 후 다시 사용할 수 있다.",
                      {"item": "periapt_health", "heal": self.hero.hp - before, "recharge_at": ready})]

    def start_combat(self, enc_id, on_end=None):
        """조우 정의를 읽어 적의 현재 HP와 우선권 순서를 만들고 전투를 시작합니다.

        입력은 enc_id와 결과별 후속 효과(on_end)입니다. s.combat에는 적 목록, 순서표,
        라운드, 현재 차례 위치, 행동 횟수 등을 저장합니다.
        NPC 조우라면 저장된 실제 인물 HP도 반영합니다. 결과 Event를 반환하며,
        몬스터가 먼저 움직이면 주인공 차례가 올 때까지 자동으로 처리합니다."""
        enc = self.c.encounters[enc_id]
        if self.s.combat:
            raise ValueError("이미 전투 중입니다.")
        npc_card_id = enc.get("npc_card_id")
        npc_status = self.npc_state(npc_card_id) if npc_card_id else None
        if npc_status and npc_status["status"] != "alive":
            raise ValueError("기절했거나 사망한 인물과 전투를 다시 시작할 수 없습니다.")
        enemies, order = {}, []
        events = [Event("combat", f"⚔ 전투 시작: {enc['name']}", {"encounter": enc_id})]
        hero = self.hero
        surprised = bool(enc.get("surprise_unless_flag")) and enc["surprise_unless_flag"] not in self.s.flags
        adv = bool(enc.get("init_advantage_flag")) and enc["init_advantage_flag"] in self.s.flags
        d, rolls = self.dice.d20(_mode(adv, surprised))   # 기습당하면 우선권 불리 [SRD p.13]
        initiative_bonus = 1 if self._scene3_attuned("luckstone", hero) else 0
        hero_init = d + hero.mod("dex") + initiative_bonus
        tag = " (기습당함: 불리)" if surprised and not adv else " (이점)" if adv and not surprised else ""
        events.append(Event("check", f"{hero.name}의 우선권: d20 {rolls if len(rolls) > 1 else d} {hero.mod('dex') + initiative_bonus:+d} = {hero_init}{tag}",
                            {"char": hero.id, "actor": hero.id, "side": "player", "test": "initiative",
                             "roll": d, "rolls": rolls, "mod": hero.mod("dex") + initiative_bonus, "total": hero_init}))
        order.append(("hero", hero_init, 0))
        for gi, grp in enumerate(enc["monsters"]):
            md = self.c.monsters[grp["monster"]]
            gd, group_rolls = self.dice.d20()              # 같은 종류는 한 번만 굴린다 [SRD p.13]
            init = gd + md["init"]
            for i in range(grp["count"]):
                mid = f"{grp['monster']}_{i + 1}"
                name = md["name"] + (f" {i + 1}" if grp["count"] > 1 else "")
                starting_hp = npc_status["hp"] if npc_status else md["hp"]
                enemies[mid] = {"id": mid, "kind": grp["monster"], "name": name, "hp": starting_hp, "hp_max": md["hp"],
                                "conditions": {}, "used": {}, "out": ""}
                order.append((mid, init, 1 + gi))
            events.append(Event("check", f"{md['name']}의 우선권: {init}",
                                {"actor": f"{grp['monster']}_1", "side": "enemy", "test": "initiative",
                                 "actors": [f"{grp['monster']}_{i + 1}" for i in range(grp["count"])],
                                 "roll": gd, "rolls": group_rolls, "mod": md["init"], "total": init}))
        order.sort(key=lambda x: (-x[1], x[2]))           # 동점이면 PC 먼저 [보완]
        self.s.combat = {"enc": enc_id, "round": 1, "order": [o[0] for o in order], "idx": 0, "enemies": enemies,
                         "turn": None, "xp": 0, "guided": None, "dodging": False, "on_end": on_end or {}}
        events.append(Event("combat", "순서: " + " → ".join(hero.name if o == "hero" else enemies[o]["name"]
                                                          for o in self.s.combat["order"])))
        if any("shriek" in self.c.monsters[m["kind"]]["traits"] for m in enemies.values()):
            self.s.vars["noise:shriekers"] = True          # 다가오면 비명 [SRD p.283, 원본: 아래쪽 전부가 안다]
            events.append(Event("say", "버섯이 귀를 찢는 비명을 지른다! 아래쪽 전부가 이 소리를 들었을 것이다."))
        return events + self._run_until_hero()

    def _enter(self, room_id):
        previous = self.s.room
        if (getattr(self.c, "campaign_extension_version", None)
                and previous == "belfry_stair" and room_id == "belfry_platform"
                and not getattr(self, "_campaign_stair_crossing", False)):
            # 지도 이동도 명시적인 등반 행동과 같은 판정을 거칩니다. 이 함수는
            # 원본 choose가 행동자·판정 방법을 검증한 뒤에만 호출합니다.
            return self._campaign_stair()
        if (getattr(self.c, "campaign_chapter_source", None) == "scenario_rag_preview"
                and self.c.rooms[room_id].get("scene") in {4, 5, 6}):
            # 계단 경계는 위에서 확인하고, 나머지는 새 원문 진입 효과만 적용합니다.
            events = super()._enter(room_id)
            self._campaign_sync_people()
            return events
        events = super()._enter(room_id)
        if not getattr(self.c, "campaign_extension_version", None):
            return events
        if room_id == "bell_chamber" and "halvik_arrival_turns" not in self.s.vars:
            self.s.vars["halvik_arrival_turns"] = self.dice.die(4)
        if room_id == "cloister_mid" and previous != "cloister_bodies" and self.s.vars.get("shrieker_alerted"):
            self.s.vars["ooze_awake"] = True
        if room_id == "scriptorium_desks" and self.trap_active("falling_net"):
            events += self._trap("falling_net", self.hero)
        if room_id == "belfry_platform" and self.s.vars.get("halvik_arrived"):
            events += self._show("scn-s6-npc-halvik-arrives")
        if room_id == "belfry_platform" and "sera_pledge" in self.s.flags:
            events += self._show("scn-q9-npc-sera-arrives")
        if room_id == "bell_tongue" and "found_last_pages" in self.s.flags:
            events += self._campaign_source_disclosure("scn-v8-diary-last")
        self._campaign_sync_people()
        if room_id in {"well_side", "village_square"} and self.s.vars.get("campaign_flee_pending"):
            events += self._campaign_finish("flee")
        return events

    def available_choices(self):
        if (getattr(self.c, "campaign_extension_version", None)
                and not (getattr(self.c, "campaign_chapter_source", None) == "scenario_rag_preview" and self.s.scene >= 4)):
            self._campaign_sync_people()
            rota = self.c.choices.get("ext_rota_find")
            if rota:
                rota["check"]["dc"] = 10 if "heard_lullaby" in self.s.flags else 13
        choices = super().available_choices()
        if (getattr(self.c, "campaign_extension_version", None)
                and "in_pit" in self.hero.conditions and not self.s.pending and not self.s.combat):
            # 상태를 제거하기 전에는 방 출구나 위쪽 바닥의 행동을 실행할 수 없습니다.
            # 회복 소모품과 구덩이 내부 조사·장비를 이용한 탈출은 계속 가능합니다.
            legacy = []
            for identifier in ("ext_pit_assess", "ext_pit_escape"):
                action = self.c.choices.get(identifier)
                if action and self.cond(action.get("requires")):
                    legacy.append(ChoiceView(identifier, action["label"], [self.hero.id], self.hero.id, key=identifier))
            return [row for row in choices if row.id.startswith("use:")] + legacy
        if (getattr(self.c, "campaign_chapter_source", None) == "scenario_rag_preview"
                and not self._chapter_drain_ready()):
            choices = [row for row in choices if row.id != "chapter_drain_start"]
        if (getattr(self.c, "campaign_chapter_source", None) == "scenario_rag_preview"
                and not self._chapter_ward_ready()):
            choices = [row for row in choices if row.id != "bs_protect"]
        if (getattr(self.c, "campaign_chapter_source", None) == "scenario_rag_preview"
                and self.s.vars.get("chapter_drain_pending") and not self.s.combat
                and not self.s.pending and not self.s.ended):
            choices.append(ChoiceView("chapter:cancel_drain", "배수 복구 계획을 취소한다",
                                      [self.hero.id], self.hero.id, key="chapter:cancel_drain"))
        return choices + self._scene3_magic_choices()

    def choose(self, choice_id, actor_id=None, method_index=None):
        active = getattr(self.c, "campaign_extension_version", None)
        if not active:
            return super().choose(choice_id, actor_id, method_index)
        if choice_id == "chapter:cancel_drain":
            if (choice_id not in {row.id for row in self.available_choices()}
                    or actor_id not in {None, self.hero.id} or method_index is not None):
                raise ValueError("현재 취소할 수 있는 배수 계획이 없습니다.")
            self.s.vars.pop("chapter_drain_pending", None)
            events = [Event("say", "배수 복구 계획을 취소했다.")]
            self.s.log.append({"choice": choice_id, "actor": self.hero.id,
                               "events": [event.text for event in events]})
            return events
        if choice_id.startswith(("attune:", "magic:", "unattune:", "equip:", "unequip:")):
            return self._scene3_magic_choose(choice_id, actor_id, method_index)
        if getattr(self.c, "campaign_chapter_source", None) == "scenario_rag_preview" and self.s.scene >= 4:
            # 검토 경로의 미확정 결과에 기존 결말·합류 후처리를 섞지 않는다.
            events = super().choose(choice_id, actor_id, method_index)
            self._chapter_contract_sync()
            self._campaign_sync_people()
            return events + self._campaign_resolve_requested_ending()
        # 모든 부가 효과는 원본 choose의 ID·행동자·판정 방법 검증 뒤에만 생깁니다.
        # 통로의 함정도 원본 _enter가 처리하는 on_enter 효과로 정의했습니다.
        events = super().choose(choice_id, actor_id, method_index)
        self._chapter_contract_sync()
        if getattr(self.c, "campaign_chapter_source", None) == "scenario_rag_preview" and self.s.scene >= 4:
            self._campaign_sync_people()
            return events + self._campaign_resolve_requested_ending()
        if self.s.scene >= 3:
            _scene3_links(self.s)
        if self.s.ended == "game_over":
            return events
        if self.s.vars.pop("extension_stair_attempt", False):
            events += self._campaign_stair()
        if self.s.vars.pop("extension_confront_attempt", False):
            events += self._campaign_confront()
        if self.s.vars.pop("extension_drain_attempt", False):
            events += self._campaign_drain()
        events += self._campaign_resolve_requested_ending()
        if self.s.room == "bell_tongue" and "found_last_pages" in self.s.flags:
            # GM 전용 원문을 임의로 일반 검색에 풀지 않고, 병을 실제 회수했을 때만 공개합니다.
            events += self._campaign_source_disclosure("scn-v8-diary-last")
        if choice_id == "ext_infirmary_rest":
            for event in events:
                if event.kind == "rest":
                    event.text = event.text.replace("여관에서 하룻밤을 보냈다.", "문을 닫은 마른 약품실에서 긴 휴식을 마쳤다.")
        remaining = self.s.vars.get("halvik_arrival_turns")
        if remaining is not None and self.s.scene >= 5 and not self.s.vars.get("halvik_arrived") and not self.s.ended:
            if remaining > 0:
                remaining -= 1
                self.s.vars["halvik_arrival_turns"] = remaining
            # 시나리오 32쪽: 합류 카드는 장면 6 종루 단에 있습니다. 종실 도착 뒤 1d4턴이 지났고
            # 일행이 종루 단에 있을 때 내려옵니다. 장면 5에서는 나타나지 않습니다.
            if remaining <= 0 and self.s.room == "belfry_platform" and self.npc_can_talk("scn-s1-npc-halvik"):
                self.s.vars["halvik_arrived"] = True
                self.s.shown.setdefault("scn-s1-npc-halvik", [self.hero.id])
                events += self._show("scn-s6-npc-halvik-arrives")
        self._campaign_sync_people()
        return events

    def _run_choice(self, choice, actor, method_index=None):
        events = []
        if (getattr(self.c, "campaign_chapter_source", None) == "scenario_rag_preview"
                and choice["id"] == "bs_protect"):
            events = self._chapter_cast_ward()
        doll = (getattr(self.c, "campaign_chapter_source", None) == "scenario_rag_preview"
                and choice["id"] == "bc_doll")
        if doll and not self.s.has_item("rina_doll"):
            raise ValueError("인형을 실제로 가지고 있어야 그림자에게 보여 줄 수 있습니다.")
        events += super()._run_choice(choice, actor, method_index)
        if (doll and choice["id"] in self.s.done and "rina_shadow_calmed" in self.s.flags
                and not self.s.vars.get("chapter_doll_spent")):
            self.s.vars["chapter_doll_armed"] = True
        return events

    def _resolve_check(self, choice, actor, success):
        closed_before = "sluice_closed" in self.s.flags
        events = super()._resolve_check(choice, actor, success)
        identifier = choice["id"]
        if (getattr(self.c, "campaign_chapter_source", None) == "scenario_rag_preview"
                and identifier in CHAPTER_GEAR_CHOICES and success and not closed_before
                and "sluice_closed" in self.s.flags):
            self.s.vars.update(chapter_gears_committed=True, chapter_gears_choice=identifier,
                chapter_gears_crew="armor" if "_armor" in identifier else "solo")
        return events

    def _campaign_sync_people(self):
        """뒤따라온 사람만 현재 장소에 배치합니다. 다른 장소 사람의 원격 대화가 아닙니다."""
        if getattr(self.c, "campaign_chapter_source", None) == "scenario_rag_preview":
            arrived = chapter_arrived_npcs(self)
            for identifier, home in (("scn-s1-npc-halvik", "halvik_house"),
                                     ("scn-q1-npc-sera", "village_square")):
                card = self.c.cards.get(identifier)
                if card:
                    card["room"] = "belfry_platform" if identifier in arrived else home
            return
        halvik = self.c.cards.get("scn-s1-npc-halvik")
        if halvik:
            halvik["room"] = self.s.room if self.s.vars.get("halvik_arrived") else "halvik_house"
        sera = self.c.cards.get("scn-q1-npc-sera")
        if sera:
            sera["room"] = "belfry_platform" if "sera_pledge" in self.s.flags and self.s.room == "belfry_platform" else "village_square"

    def restart_from_checkpoint(self):
        events = super().restart_from_checkpoint()
        if getattr(self.c, "campaign_chapter_source", None) == "scenario_rag_preview":
            self._campaign_sync_people()
        return events

    def _campaign_source_disclosure(self, card_id):
        identifier = "ext-public-" + card_id
        if identifier not in self.c.cards:
            raise ValueError("등록되지 않은 비밀 공개 경로입니다: " + card_id)
        return self._show(identifier)

    def _campaign_stair(self):
        events = []
        # 한 번 등반에 성공해도 다음 등반이 안전해지는 것은 아닙니다. 원문상
        # 봉인을 복구해 종이 제 소리를 되찾았을 때에만 끌어당김이 사라집니다.
        self.s.vars["stair_ascent_safe"] = bool(self.s.vars.get("seal_restored"))
        if not self.s.vars["stair_ascent_safe"]:
            plugs = bool(self.s.vars.get("wax_plugs_worn"))
            if getattr(self.c, "campaign_chapter_source", None) == "scenario_rag_preview":
                plugs = plugs and self.s.has_item("wax_earplugs")
            ok, event = self.roll_save(self.hero, "wis", 12, advantage=plugs)
            events.append(event)
            if not ok:
                held, check = self.roll_check(self.hero, {"ability": "str", "skill": "athletics", "dc": 10, "movement_context": "climb"})
                events.append(check)
                if not held:
                    amount, rolls = self.dice.roll("2d6")
                    events += self._damage(self.hero, amount, "사슬 계단에서 20피트 낙하")
                    if not self.s.ended:
                        events += self._enter("bell_chamber")
                    return events
        self._campaign_stair_crossing = True
        try:
            return events + self._enter("belfry_platform")
        finally:
            self._campaign_stair_crossing = False

    def _campaign_confront(self):
        count = sum(bool(x) for x in [
            self.s.vars.get("halvik_body_evidence") or "hh_hands_alt" in self.s.done or "hh_hands" in self.s.done,
            self.s.vars.get("halvik_tool_evidence") or "scn-s3-clue-tools" in self.s.shown,
            self.s.vars.get("halvik_breach_evidence"),
        ])
        if not count:
            return [Event("say", "내밀 수 있는 증거를 아직 확인하지 못했다. 몸의 흔적·버려진 공구·수문의 구멍을 직접 조사해야 한다.")]
        events = []
        if count < 3:
            ok, check = self.roll_check(self.hero, {"ability": "cha", "skill": "persuasion", "dc": 15 if count == 1 else 12})
            events.append(check)
            if not ok:
                return events + [Event("say", "할빅이 입을 다문다. 더 확인한 증거가 있으면 다시 내밀 수 있다.")]
        self.s.vars["halvik_confessed"] = True
        self.s.flags.add("halvik_confessed")
        return events + self._show("scn-q8-npc-halvik-ally")

    def _campaign_drain(self):
        events = []
        if self.trap_active("poisoned_darts"):
            events += self._trap("poisoned_darts", self.hero)
            if self.s.ended:
                return events
        dc = 12 if self.s.vars.get("gears_serviced") else 15
        ok, check = self.roll_check(self.hero, {"ability": "str", "skill": "athletics", "dc": dc})
        events.append(check)
        # Animated Armor의 STR 14(+2), 원본 몬스터 자료의 해당 수정치만 사용합니다.
        modifier = self.c.monsters["animated_armor"]["saves"]["str"]
        rolled, rolls = self.dice.d20()
        ally_ok = rolled + modifier >= dc
        events.append(Event("check", f"갑옷의 기어 판정: d20 {rolled} {modifier:+d} = {rolled + modifier} vs DC {dc} → {'성공' if ally_ok else '실패'}",
                            {"actor": "campaign_armor_ally", "roll": rolled, "rolls": rolls,
                             "mod": modifier, "total": rolled + modifier, "dc": dc, "success": ally_ok, "source_card": "scn-q7-payoff-armor"}))
        if not (ok and ally_ok):
            return events + [Event("say", "두 기어가 함께 돌아가지 않아 수문 복구가 시작되지 않았다.")]
        self.s.vars["drain_started_at"] = self.s.minutes
        self.s.vars["drain_active"] = True
        encounter = "extension_ending2_answered" if "answered_the_call" in self.s.flags else "ending2_hold"
        return events + self.start_combat(encounter)

    def _validate_chapter_doll_state(self):
        """인형의 실제 사용과 단일 전투 대상 기록을 적용 전에 확인합니다."""
        progress, combat = self.s.vars, self.s.combat
        for key in ("chapter_doll_armed", "chapter_doll_spent"):
            if key in progress and type(progress[key]) is not bool:
                raise ValueError("인형 사용 기록의 상태가 올바르지 않습니다.")
        armed = progress.get("chapter_doll_armed", False)
        spent = progress.get("chapter_doll_spent", False)
        marker_present = isinstance(combat, dict) and "chapter_doll_pause" in combat
        marker = combat.get("chapter_doll_pause") if marker_present else None
        if not armed and not spent and not marker_present:
            return
        if (getattr(self.c, "campaign_chapter_source", None) != "scenario_rag_preview"
                or armed and spent or "bc_doll" not in self.s.done
                or "rina_shadow_calmed" not in self.s.flags):
            raise ValueError("인형 사용 기록과 실제 장면 행동이 일치하지 않습니다.")
        declaration = self.c.choices.get("bc_doll", {}).get("effects", [])
        say = next((row["say"] for row in declaration if isinstance(row, dict)
                    and isinstance(row.get("say"), str)), None)
        if not isinstance(say, str) or not isinstance(self.s.log, list) or not any(
                   isinstance(row, dict) and row.get("choice") == "bc_doll"
                   and isinstance(row.get("events"), list) and say in row["events"]
                   for row in self.s.log):
            raise ValueError("인형을 보여 준 실제 실행 기록을 확인할 수 없습니다.")
        if not marker_present:
            return
        if (not isinstance(marker, dict)
                or set(marker) != {"schema", "target", "until_round"}
                or marker.get("schema") != CHAPTER_DOLL_PAUSE_SCHEMA
                or type(marker.get("until_round")) is not int or marker["until_round"] != 1
                or not isinstance(marker.get("target"), str)
                or armed or not spent or combat.get("enc") != "shadows"
                or self.s.room != "bell_chamber" or type(combat.get("round")) is not int
                or combat["round"] < 1 or not isinstance(combat.get("enemies"), dict)):
            raise ValueError("그림자 한 라운드 정지 기록이 올바르지 않습니다.")
        targets = sorted(identifier for identifier, enemy in combat["enemies"].items()
                         if isinstance(identifier, str) and isinstance(enemy, dict)
                         and enemy.get("kind") == "shadow" and enemy.get("id") == identifier)
        if not targets or marker["target"] != targets[0]:
            raise ValueError("인형에 반응한 그림자 대상을 확인할 수 없습니다.")

    def _chapter_bind_doll_pause(self):
        """첫 차례 전에 대상을 한 번 고정하여 적 선행 공격에도 적용합니다."""
        combat = self.s.combat
        if (getattr(self.c, "campaign_chapter_source", None) != "scenario_rag_preview"
                or not combat):
            return
        self._validate_chapter_doll_state()
        if (not self.s.vars.get("chapter_doll_armed") or self.s.vars.get("chapter_doll_spent")
                or combat.get("enc") != "shadows" or self.s.room != "bell_chamber"
                or combat.get("round") != 1 or "chapter_doll_pause" in combat):
            return
        targets = sorted(identifier for identifier, enemy in combat["enemies"].items()
                         if enemy["kind"] == "shadow")
        if not targets:
            return
        combat["chapter_doll_pause"] = {"schema": CHAPTER_DOLL_PAUSE_SCHEMA,
                                        "target": targets[0], "until_round": 1}
        self.s.vars.update(chapter_doll_armed=False, chapter_doll_spent=True)

    def _monster_attack(self, monster, attack):
        combat = self.s.combat
        if (getattr(self.c, "campaign_chapter_source", None) == "legacy" and self.s.vars.get("rina_shadow_paused")
                and isinstance(combat, dict) and combat.get("enc") == "shadows" and monster["kind"] == "shadow"):
            # 인형에 반응한 그림자 하나는 이번 차례 공격을 건너뛰고, 효과는 한 번으로 끝납니다.
            self.s.vars["rina_shadow_paused"] = False
            return [Event("combat", "인형을 본 작은 그림자가 멈춰 서서 이번 라운드에는 공격하지 않는다.",
                          {"actor": monster["id"], "effect": "doll_pause", "source_card": "scn-q1-payoff-doll"})]
        marker = combat.get("chapter_doll_pause") if isinstance(combat, dict) else None
        if (getattr(self.c, "campaign_chapter_source", None) == "scenario_rag_preview"
                and isinstance(marker, dict) and marker.get("schema") == CHAPTER_DOLL_PAUSE_SCHEMA
                and marker.get("target") == monster["id"] and monster["kind"] == "shadow"
                and combat.get("enc") == "shadows" and combat.get("round") == 1
                and marker.get("until_round") == 1 and self.s.vars.get("chapter_doll_spent") is True):
            return [Event("combat", "인형에 반응한 그림자는 잠시 멈춰 서서 공격하지 않는다.",
                          {"actor": monster["id"], "round": 1, "effect": "chapter_doll_pause",
                           "source_card": "scn-q1-payoff-doll"})]
        return super()._monster_attack(monster, attack)

    def _chapter_drain_deadline(self):
        """10분이 끝난 뒤 첫 차례에서 추가 공격 없이 완료합니다."""
        if (getattr(self.c, "campaign_chapter_source", None) == "scenario_rag_preview"
                and self.s.vars.get("chapter_drain_active") and self.s.vars.get("drain_active")
                and self.s.combat and self.s.combat["enc"] in {"ending2_hold", "extension_ending2_answered"}
                and self.s.combat["round"] > 100 and not self.hero.down and not self.s.ended):
            self.s.combat["round"] = 100
            return self._end_combat("avoid", "10분 동안 버텼다. 물이 빠지고 종이 제 소리를 되찾는다.")
        return None

    def _monster_turn(self, monster_id):
        events = self._chapter_drain_deadline()
        if events is not None:
            return events
        self._chapter_bind_doll_pause()
        return super()._monster_turn(monster_id)

    def _hero_turn_start(self):
        events = self._chapter_drain_deadline()
        if events is not None:
            return events, False
        self._chapter_bind_doll_pause()
        if (getattr(self.c, "campaign_extension_version", None) and self.s.vars.get("drain_active")
                and self.s.combat and self.s.combat["round"] > 100
                and not (self.s.vars.get("chapter_drain_active") and self.hero.down)):
            self.s.combat["round"] = 100
            return self._end_combat("avoid", "10분 동안 버텼다. 물이 빠지고 종이 제 소리를 되찾는다."), False
        return super()._hero_turn_start()

    def _end_combat(self, outcome, text=None):
        draining = bool(getattr(self.c, "campaign_extension_version", None) and self.s.vars.get("drain_active")
                        and self.s.combat and self.s.combat["enc"] in {"ending2_hold", "extension_ending2_answered"})
        preview_draining = draining and self.s.vars.get("chapter_drain_active")
        rounds = self.s.combat["round"] if self.s.combat else 0
        events = super()._end_combat(outcome, text)
        self._chapter_contract_sync()
        if self.s.scene >= 3:
            _scene3_links(self.s)
        if draining:
            self.s.vars["drain_active"] = False
            if preview_draining:
                self.s.vars.pop("chapter_drain_active", None)
                self.s.vars.pop("chapter_drain_pending", None)
            completed = outcome == "victory" or (outcome == "avoid" and (not preview_draining or rounds >= 100))
            if completed and not self.s.ended:
                elapsed = self.s.minutes - self.s.vars["drain_started_at"]
                events += self._pass_time(max(0, 10 - elapsed))
                events += self._campaign_finish("drain")
        return events

    def _campaign_finish(self, kind, keeper=None):
        if self.s.vars.get("campaign_finished"):
            return []
        events = []
        if kind == "flee" and self.s.room not in {"well_side", "village_square"}:
            raise ValueError("포기 결말은 실제 지상에 도착한 뒤에만 확정할 수 있습니다.")
        self.s.flags.add("ending_" + kind)
        self.s.vars.pop("chapter_drain_pending", None)
        self.s.vars.pop("chapter_drain_active", None)
        self.s.vars.update(campaign_finished=True, campaign_ending=kind, seal_restored=kind != "flee")
        events += self._campaign_source_disclosure("scn-s6-ending-" + kind)
        if kind == "toll":
            self.s.vars["bell_keeper"] = keeper
            if "sera_pledge" in self.s.flags and keeper == "sera":
                events += self._campaign_source_disclosure("scn-q9-ending-pledge")
            elif "found_rota" in self.s.flags and keeper != "player":
                events += self._campaign_source_disclosure("scn-q3-ending-rota")
            events += self._apply([{"gold_cp": 10000}, {"inspiration": True}], self.hero)
            self.s.vars["inn_free_lodging"] = True
        elif kind == "drain":
            events += self._apply([{"gold_cp": 15000}, {"give": "cloak_protection"}], self.hero)
            if getattr(self.c, "campaign_chapter_source", None) == "scenario_rag_preview":
                self.s.flags.add("got_cloak_of_protection")
        events += self._campaign_source_disclosure("scn-e-reward-" + kind)
        self.s.ended = "campaign_" + kind
        events.append(Event("end", {"toll": "결말 · 살아 있는 목소리로 종을 잇다", "drain": "결말 · 수문을 복구하다", "flee": "결말 · 마을을 떠나다"}[kind],
                            {"ending": kind, "source_card": "scn-s6-ending-" + kind}))
        return events
