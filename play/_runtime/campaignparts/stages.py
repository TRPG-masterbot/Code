"""진행 단계·소개 출처 상수와 장면 3 저장 이관 도우미."""
from copy import deepcopy
import json
from pathlib import Path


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
    "scn-s1-npc-halvik": "마을에 무슨 일이 있었는지는 촌장 할빅께서 더 잘 아실 거예요. 한번 찾아가 보세요.",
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
    scene = json.loads(Path(__file__).parent.with_name("campaign_data").joinpath("scene3.json").read_text(encoding="utf-8"))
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


# 원래 모듈이 밑줄 이름까지 그대로 다시 내보내도록
__all__ = [name for name in dir() if not name.startswith("__")]
