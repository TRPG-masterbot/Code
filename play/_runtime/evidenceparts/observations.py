"""방 입장·선택지에서 화면에 보인 관찰 기록과 시나리오 공개 상태."""
from copy import copy, deepcopy
from functools import lru_cache
import hashlib
import json
import re
from copy import deepcopy


# ── public_facts ──
# 출력 — 배준호 · 마지막 수정: 2026-12-09 20:17 (한국시간)
"""현재 화자에게 제공된 보호 사실의 단일 정규화 보기.

사건 기간·실종자 상태·확정 보고만 다루는 제한된 출력 어댑터다. 원본 자료를
변경하지 않으며 임의 한국어의 의미를 판정하는 범용 추론기는 아니다.
"""

_CURRENT_VIEW_TITLES = ("현재 소지품 설명", "획득 당시 물품 설명 · 현재 보유 없음", "획득 당시 관찰")


class _EngineScenarioState(dict):
    """프로세스 안에서 엔진이 만든 보기. JSON 입력의 임의 allowlist와 구분한다."""


ROOM_ENTRY_OBSERVATIONS_KEY = "public_room_entry_observations"
ROOM_ENTRY_OBSERVATIONS_SCHEMA = "public_room_entry_observations.v1"


def room_entry_say_definitions(content, room_id):
    """방 진입 효과에 선언된 say의 원문과 경로만 읽습니다. 조건은 실행하지 않습니다."""
    rows = []
    def walk(effects, path, entry_path, active_sets=()):
        if not isinstance(effects, list):
            return
        for index, effect in enumerate(effects):
            if not isinstance(effect, dict):
                continue
            here = path + [index]
            if "use" in effect:
                identifier = effect["use"]
                if isinstance(identifier, str) and identifier not in active_sets:
                    walk(content.effect_sets.get(identifier), ["effect_sets", identifier], entry_path,
                         (*active_sets, identifier))
            elif "enter" in effect:
                continue  # 다른 방의 설명을 현재 방의 진입 관찰로 섞지 않습니다.
            elif "if" in effect:
                for branch in ("then", "else"):
                    walk(effect.get(branch), here + [branch], entry_path, active_sets)
            elif "say" in effect and isinstance(effect["say"], str) and effect["say"].strip():
                rows.append({"source_text": effect["say"], "source_path": here + ["say"],
                             "entry_path": entry_path})
    for index, hook in enumerate(content.rooms.get(room_id, {}).get("on_enter", [])):
        if isinstance(hook, dict):
            path = ["rooms", room_id, "on_enter", index, "effects"]
            walk(hook.get("effects"), path, path)
    return rows


def _observation_sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


CHOICE_OBSERVATION_LIMIT = 32


def _retain_displayed_observations(records):
    """방 진입 기록은 보존하고 같은 선택 문장의 최신 표시를 제한된 수만 보관합니다."""
    entries, choices = [], {}
    for row in records:
        if row.get("origin") != "choice_say":
            entries.append(row)
            continue
        key = (row["room_id"], row["choice_id"], tuple(row["source_path"]), row["public_sha256"])
        choices.pop(key, None)
        choices[key] = row
    return entries + list(choices.values())[-CHOICE_OBSERVATION_LIMIT:]


def choice_say_definitions(content, choice_id):
    """선택지에 선언된 문장과 경로만 읽습니다. 판정과 조건은 실행하지 않습니다."""
    definition = content.choices.get(choice_id, {})
    rows = []
    def walk(effects, path, entry_path, active=()):
        for index, effect in enumerate(effects if isinstance(effects, list) else []):
            if not isinstance(effect, dict):
                continue
            here = path + [index]
            if isinstance(effect.get("use"), str) and effect["use"] not in active:
                name = effect["use"]
                walk(content.effect_sets.get(name), ["effect_sets", name], entry_path, (*active, name))
            elif "if" in effect:
                for branch in ("then", "else"):
                    walk(effect.get(branch), here + [branch], entry_path, active)
            elif isinstance(effect.get("say"), str) and effect["say"].strip():
                rows.append({"source_text": effect["say"], "source_path": here + ["say"],
                             "entry_path": entry_path})
    for branch in ("before", "effects", "success", "failure"):
        path = ["choices", choice_id, branch]
        walk(definition.get(branch), path, path)
    return rows


def _room_entry_public_text_supported(content, room_id, choice_id, source_text, public_text):
    """고정 세계 투영과 고유명 가림만 허용합니다. 과거의 공개 조건을 다시 평가하지 않습니다."""
    from types import SimpleNamespace
    from actions import present_world_observation
    from game.content import npc_name
    if not isinstance(source_text, str) or not isinstance(public_text, str):
        return False
    frozen_room = SimpleNamespace(s=SimpleNamespace(room=room_id))
    projected = present_world_observation(frozen_room, source_text, source_kind="action", source_id=choice_id).strip()
    replacements = {}
    for card in content.cards.values():
        name = npc_name(card)
        if name:
            replacements.setdefault(name, set()).add("낯선 사람")
    for destination in content.rooms:
        name = content.room_name(destination)
        labels = replacements.setdefault(name, set())
        labels.add("아직 알지 못하는 곳")
        for origin in content.rooms.values():
            for number, target in enumerate(origin.get("exits", []), 1):
                if target == destination:
                    declared = origin.get("exit_labels", {}).get(destination)
                    labels.add(declared if isinstance(declared, str) and declared else f"눈앞에 이어진 길 {number}")
    names = sorted((name for name in replacements if name), key=len, reverse=True)
    if not names:
        return projected == public_text
    entities = re.compile("|".join(re.escape(name) for name in names))
    pieces, cursor = [], 0
    for match in entities.finditer(projected):
        pieces.append(re.escape(projected[cursor:match.start()]))
        allowed = {match.group(), *replacements[match.group()]}
        pieces.append("(?:" + "|".join(re.escape(value) for value in sorted(allowed)) + ")")
        cursor = match.end()
    pieces.append(re.escape(projected[cursor:]))
    return re.fullmatch("".join(pieces), public_text) is not None


def public_room_entry_observations(engine, *, current_room_only=True, include_choice_says=False):
    """실행 로그와 정규 선언이 일치하는 저장 원장만 검증합니다. 과거 기록을 추정하지 않습니다."""
    ledger = engine.s.vars.get(ROOM_ENTRY_OBSERVATIONS_KEY)
    report = {"schema": ROOM_ENTRY_OBSERVATIONS_SCHEMA, "ledger_present": ledger is not None,
              "restoration_scope": "recorded_displayed_room_entries_only" if ledger is not None else "legacy_no_observation_ledger",
              "reconstructed_from_log_or_once_done": False, "invalid_records": 0,
              "provided_records": 0,
              "scope": "observation_at_entry_not_global_truth"}
    if include_choice_says:
        report.update(restoration_scope=("recorded_displayed_entries_and_choices_only" if ledger is not None
                                         else "legacy_no_observation_ledger"),
                      scope=("current_room_observations_not_NPC_memory" if current_room_only
                             else "recorded_room_observations_not_NPC_memory"),
                      choice_observation_limit=CHOICE_OBSERVATION_LIMIT,
                      choice_observations_retained=0)
    if ledger is None:
        return [], report
    if (not isinstance(ledger, dict) or ledger.get("schema") != ROOM_ENTRY_OBSERVATIONS_SCHEMA
            or not isinstance(ledger.get("records"), list)):
        report["invalid_records"] = 1
        return [], report
    result, choice_count = [], 0
    for row in ledger["records"]:
        try:
            if not isinstance(row, dict):
                raise ValueError
            choice_say = row.get("origin") == "choice_say"
            if choice_say and not include_choice_says:
                continue
            if choice_say:
                choice_count += 1
                if choice_count > CHOICE_OBSERVATION_LIMIT:
                    report["invalid_records"] += 1
                    report["choice_observation_limit_exceeded"] = True
                    return [], report
            if row.get("origin") not in (None, "choice_say"):
                raise ValueError
            room = row["room_id"]
            definitions = (choice_say_definitions(engine.c, row["choice_id"]) if choice_say
                           else room_entry_say_definitions(engine.c, room))
            source = next((value for value in definitions if value["source_path"] == row["source_path"]
                           and value["entry_path"] == row["entry_path"]), None)
            if (source is None or source["source_text"] != row["source_text"]
                    or _observation_sha(row["source_text"]) != row["source_sha256"]
                    or not isinstance(row["public_text"], str) or not row["public_text"].strip()
                    or _observation_sha(row["public_text"]) != row["public_sha256"]
                    or not _room_entry_public_text_supported(engine.c, room, row["choice_id"],
                                                            row["source_text"], row["public_text"])
                    or not isinstance(row["display_sha256"], str)
                    or re.fullmatch(r"[0-9a-f]{64}", row["display_sha256"]) is None
                    or row["scene"] != engine.c.rooms[room]["scene"]
                    or any(type(row[key]) is not int or row[key] < 0 for key in
                           (("log_index", "log_event_index", "message_index") if choice_say else
                            ("log_index", "log_event_index", "move_log_event_index", "message_index")))):
                raise ValueError
            log = engine.s.log[row["log_index"]]
            resolution = (inspiration_choice_source(engine, row["log_index"])
                          if choice_say and log.get("choice") != row["choice_id"] else None)
            if (not isinstance(row["choice_id"], str)
                    or log.get("choice") != row["choice_id"]
                    and (not resolution or resolution["choice_id"] != row["choice_id"]
                         or row["entry_path"][-1] != resolution["branch"])
                    or log["events"][row["log_event_index"]] != row["source_text"]):
                raise ValueError
            if choice_say:
                messages = getattr(engine, "_public_observation_messages", ())
                message = messages[row["message_index"]]
                if (engine.c.choices.get(row["choice_id"], {}).get("room") != room
                        or message.get("role") != "assistant"
                        or message.get("response_origin") not in {
                            "confirmed_authored_say", "confirmed_action_summary", "engine_confirmed_observation"}
                        or _observation_sha(message["content"]) != row["display_sha256"]
                        or row["public_text"] not in message["content"]):
                    raise ValueError
            elif (log["events"][row["move_log_event_index"]] != "== " + engine.c.room_name(room) + " =="
                  or row["move_log_event_index"] >= row["log_event_index"]):
                raise ValueError
            if current_room_only and room != engine.s.room:
                continue
            # 공개 원문과 근거 위치만 전달하며 source.ref 같은 부가 설명은 복사하지 않습니다.
            keys = ("room_id", "scene", "source_path", "entry_path", "source_text", "source_sha256",
                    "public_text", "public_sha256", "choice_id", "log_index", "log_event_index",
                    "move_log_event_index", "message_index", "display_sha256", "origin")
            result.append({key: deepcopy(row[key]) for key in keys if key in row})
        except (KeyError, TypeError, IndexError, ValueError, AttributeError):
            report["invalid_records"] += 1
    report["provided_records"] = len(result)
    if include_choice_says:
        report["choice_observations_retained"] = sum(row.get("origin") == "choice_say" for row in result)
    return result, report


def record_displayed_room_entry_observations(engine, event_records, *, choice_id, displayed_says,
                                             message_index, displayed_text):
    """실제 이동 표시 뒤에만 정규 on_enter say와 일치한 실행 로그를 기록합니다."""
    room = engine.s.room
    if (not isinstance(choice_id, str) or not engine.s.log or not isinstance(displayed_says, dict)
            or type(message_index) is not int or message_index < 0):
        return 0
    log_index = len(engine.s.log) - 1
    log = engine.s.log[log_index]
    if log.get("choice") != choice_id or not isinstance(log.get("events"), list):
        return 0
    moves = [index for index, row in enumerate(event_records) if row.get("kind") == "move"]
    if not moves:
        return 0
    start = moves[-1]
    if (event_records[start].get("data") or {}).get("room") != room:
        return 0
    move_text = event_records[start].get("text")
    matches = [index for index, text in enumerate(log["events"]) if text == move_text]
    if not matches:
        return 0
    move_index, cursor = matches[-1], matches[-1] + 1
    definitions = room_entry_say_definitions(engine.c, room)
    previous, report = public_room_entry_observations(engine, current_room_only=False, include_choice_says=True)
    if report["invalid_records"]:
        return 0
    added = []
    for event in event_records[start + 1:]:
        raw = event.get("text")
        if event.get("kind") != "say" or raw not in displayed_says:
            continue
        declared = [row for row in definitions if row["source_text"] == raw]
        positions = [index for index in range(cursor, len(log["events"])) if log["events"][index] == raw]
        public = displayed_says[raw]
        if (len(declared) != 1 or not positions or not public or public not in displayed_text
                or not _room_entry_public_text_supported(engine.c, room, choice_id, raw, public)):
            continue
        position = positions[0]
        cursor = position + 1
        row = {**deepcopy(declared[0]), "room_id": room, "scene": engine.c.rooms[room]["scene"],
               "source_sha256": _observation_sha(raw), "public_text": public,
               "public_sha256": _observation_sha(public), "choice_id": choice_id,
               "log_index": log_index, "log_event_index": position, "move_log_event_index": move_index,
               "message_index": message_index, "display_sha256": _observation_sha(displayed_text)}
        if not any(old["log_index"] == log_index and old["log_event_index"] == position for old in previous):
            added.append(row)
    if added:
        engine.s.vars[ROOM_ENTRY_OBSERVATIONS_KEY] = {"schema": ROOM_ENTRY_OBSERVATIONS_SCHEMA,
                                                     "records": _retain_displayed_observations(previous + added)}
    return len(added)


def inspiration_choice_source(engine, log_index=None):
    """영감 대기·실제 결과 로그를 원래 실패한 판정과 연결합니다. 로그는 바꾸지 않습니다."""
    logs = engine.s.log
    if log_index is not None and (type(log_index) is not int or not 0 <= log_index < len(logs)):
        return None
    pending = engine.s.pending if log_index is None else None
    index = len(logs) - 1 if log_index is None else log_index - 1
    if type(index) is not int or index < 0 or index >= len(logs):
        return None
    original = logs[index]
    if not isinstance(original, dict):
        return None
    choice_id = original.get("choice")
    definition = engine.c.choices.get(choice_id, {})
    actor = next((member for member in engine.s.party if member.id == original.get("actor")), None)
    check = definition.get("check")
    events = original.get("events", [])
    if (not isinstance(check, dict) or type(check.get("dc")) is not int or actor is None
            or not isinstance(events, list) or len(events) < 2
            or events[-1] != f"{actor.name}에게 영웅적 영감이 있다. 이 판정을 다시 굴릴 수 있다."):
        return None

    def outcome(text):
        if not isinstance(text, str):
            return None
        match = re.fullmatch(re.escape(actor.name) + r"의 .+ 판정: d20 (\d+|\[\d+(?:,\s*\d+)?\]) ([+-]\d+) = (-?\d+) vs DC (\d+) → (성공|실패)( .*)?", text)
        if match is None:
            return None
        rolls = json.loads(match[1]) if match[1].startswith("[") else [int(match[1])]
        modifier, total, dc = map(int, match.group(2, 3, 4))
        success = match[5] == "성공"
        suffix = match[6] or ""
        forced = (engine.s.vars.get("developer_used") is True
                  and suffix == f" [개발자: 결과 강제 {match[5]}]")
        tags = {"", " (중독: 불리)", " (엘프의 망토: 이점)", " (망토의 이점·중독의 불리 상쇄)"}
        if (dc != check["dc"] or not all(type(value) is int and 1 <= value <= 20 for value in rolls)
                or total - modifier not in rolls or suffix not in tags and not forced
                or not forced and success != (total >= dc)
                or suffix == " (중독: 불리)" and (len(rolls) != 2 or total - modifier != min(rolls))
                or suffix == " (엘프의 망토: 이점)" and (len(rolls) != 2 or total - modifier != max(rolls))):
            return None
        return success

    if outcome(events[-2]) is not False:
        return None
    if log_index is None:
        if (not isinstance(pending, dict) or pending.get("type") != "inspire"
                or pending.get("choice") != choice_id or pending.get("actor") != actor.id
                or definition.get("room") != engine.s.room or not actor.heroic_inspiration):
            return None
        try:
            engine.selected_check(actor, check, pending.get("method_index"))
        except (KeyError, TypeError, ValueError):
            return None
        return {"choice_id": choice_id, "origin_log_index": index, "branch": None}
    resolution = logs[log_index]
    if not isinstance(resolution, dict):
        return None
    records = resolution.get("events", [])
    if resolution.get("actor") is not None or not isinstance(records, list):
        return None
    if resolution.get("choice") == "inspire:yes":
        if (len(records) < 2 or records[0] != f"{actor.name}가 영웅적 영감을 써서 다시 굴린다."
                or outcome(records[1]) is None):
            return None
        branch = "success" if outcome(records[1]) else "failure"
    elif resolution.get("choice") == "inspire:no":
        branch = "failure"
    else:
        return None
    return {"choice_id": choice_id, "origin_log_index": index, "branch": branch}


def record_displayed_choice_observations(engine, event_records, *, choice_id, messages, message_start):
    """실행 선언·로그·현재 세션의 확정 표시가 모두 맞는 선택지 say만 보관합니다."""
    if (not isinstance(choice_id, str) or not engine.s.log
            or messages is not getattr(engine, "_public_observation_messages", None)
            or any(row.get("kind") == "move" for row in event_records)):
        return 0
    definition = engine.c.choices.get(choice_id, {})
    log_index = len(engine.s.log) - 1
    log = engine.s.log[log_index]
    resolution = inspiration_choice_source(engine, log_index) if log.get("choice") != choice_id else None
    if (definition.get("room") != engine.s.room or log.get("choice") != choice_id
            and (not resolution or resolution["choice_id"] != choice_id)):
        return 0
    previous, report = public_room_entry_observations(engine, current_room_only=False, include_choice_says=True)
    if report["invalid_records"]:
        return 0
    added = []
    for event in event_records:
        if event.get("kind") != "say":
            continue
        raw = event.get("text")
        declared = [row for row in choice_say_definitions(engine.c, choice_id) if row["source_text"] == raw
                    and (not resolution or row["entry_path"][-1] == resolution["branch"])]
        positions = [i for i, text in enumerate(log.get("events", [])) if text == raw]
        if len(declared) != 1 or len(positions) != 1:
            continue
        for index in range(message_start, len(messages)):
            message = messages[index]
            if (message.get("role") != "assistant" or message.get("response_origin") not in {
                    "confirmed_authored_say", "confirmed_action_summary", "engine_confirmed_observation"}):
                continue
            # 모델이 새로 쓴 대사가 아닌 정규 엔진 문장의 고정 투영만 인정합니다.
            public = next((text for text in message.get("content", "").split("\n\n")
                if text and _room_entry_public_text_supported(engine.c, engine.s.room, choice_id, raw, text)), None)
            if not public:
                continue
            row = {**deepcopy(declared[0]), "origin": "choice_say", "room_id": engine.s.room,
                "scene": engine.c.rooms[engine.s.room]["scene"], "choice_id": choice_id,
                "source_sha256": _observation_sha(raw), "public_text": public,
                "public_sha256": _observation_sha(public), "log_index": log_index,
                "log_event_index": positions[0], "message_index": index,
                "display_sha256": _observation_sha(message["content"])}
            if not any(old["log_index"] == log_index and old["log_event_index"] == positions[0]
                       for old in previous + added):
                added.append(row)
            break
    if added:
        engine.s.vars[ROOM_ENTRY_OBSERVATIONS_KEY] = {"schema": ROOM_ENTRY_OBSERVATIONS_SCHEMA,
                                                     "records": _retain_displayed_observations(previous + added)}
    return len(added)


def scenario_disclosure_state(engine):
    """검색 권한과 실제 표시 권한을 구분하기 위한 엔진 상태 사본이다."""
    state, hero = engine.s, engine.hero
    observations, observation_report = public_room_entry_observations(engine, include_choice_says=True)
    variables = deepcopy(state.vars)
    variables.pop(ROOM_ENTRY_OBSERVATIONS_KEY, None)
    mode = getattr(engine.c, "campaign_chapter_source", "legacy")
    if mode not in ("legacy", "scenario_rag_preview"):
        raise ValueError("공개 근거의 장면 공급자를 확인할 수 없습니다.")
    snapshot = _EngineScenarioState({"schema": "engine_scenario_disclosure_1", "scene": state.scene, "cls": hero.cls,
            "chapter_source": mode,
            "room": state.room, "flags": sorted(state.flags), "vars": variables,
            "room_entry_observations": [row for row in observations if row.get("origin") != "choice_say"],
            "choice_observations": [row for row in observations if row.get("origin") == "choice_say"],
            "room_entry_observation_report": observation_report,
            "visited": sorted(state.visited), "inventory": deepcopy(state.inventory),
            "done": sorted(state.done),
            "shown": deepcopy(state.shown),
            "deferred_parts": [{"id": key, "card_id": row.get("card")} for key, row in state.deferred.items()
                               if isinstance(row, dict) and "part" in row],
            "hero": {"id": hero.id, "conditions": deepcopy(hero.conditions)}})
    # 복사해도 유지되는 프로세스 내부의 결합입니다. JSON의 같은 이름만으로
    # 다른 장면 정의를 선택하거나 공개 권한을 만들 수는 없습니다.
    snapshot._chapter_source_mode = mode
    return snapshot


def _canonical_scenario_content(snapshot):
    """엔진에서 생성한 보기의 장면 공급자와 정규 정의를 함께 검증합니다."""
    if not isinstance(snapshot, _EngineScenarioState):
        return None
    mode = getattr(snapshot, "_chapter_source_mode", "legacy")
    if (not isinstance(mode, str) or mode not in ("legacy", "scenario_rag_preview")
            or snapshot.get("chapter_source", "legacy") != mode):
        return None
    return _scenario_disclosure_content(mode)


@lru_cache(maxsize=2)
def _scenario_disclosure_content(chapter_source="legacy"):
    # 원본 JSON을 읽기만 한다. 게임별 상태·NPC 위치를 이 정의에 쓰지 않는다.
    from campaign import extend_campaign
    from game.content import Content
    if chapter_source not in ("legacy", "scenario_rag_preview"):
        raise ValueError("검증되지 않은 장면 공급자입니다.")
    return extend_campaign(Content(), chapter_source=chapter_source)


# 원래 모듈이 밑줄 이름까지 그대로 다시 내보내도록
__all__ = [name for name in dir() if not name.startswith("__")]
