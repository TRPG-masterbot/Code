# 출력 — 배준호 · 마지막 수정: 2026-12-14 16:35 (한국시간)
"""공개 사실과 질문 범위를 정리하고 답변의 사실 일치를 검사합니다."""


# ── public_facts ──
# 출력 — 배준호 · 마지막 수정: 2026-12-09 20:17 (한국시간)
"""현재 화자에게 제공된 보호 사실의 단일 정규화 보기.

사건 기간·실종자 상태·확정 보고만 다루는 제한된 출력 어댑터다. 원본 자료를
변경하지 않으며 임의 한국어의 의미를 판정하는 범용 추론기는 아니다.
"""
from copy import copy, deepcopy
from functools import lru_cache
import hashlib
import json
import math
import re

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


def room_entry_observation_sources(payload, *, include_choice_says=False):
    """현재 방의 typed 공개 관찰만 모델 후보에 연결합니다. JSON 권한 표시는 신뢰하지 않습니다."""
    snapshot = payload.get("scenario_disclosure_state")
    if not isinstance(snapshot, _EngineScenarioState) or snapshot.get("schema") != "engine_scenario_disclosure_1":
        return []
    content = _canonical_scenario_content(snapshot)
    if content is None:
        return []
    rows = []
    records = list(snapshot.get("room_entry_observations", []))
    if include_choice_says:
        records += list(reversed(snapshot.get("choice_observations", [])))
    for record in records:
        if (not isinstance(record, dict) or record.get("room_id") != snapshot.get("room")
                or not isinstance(record.get("public_text"), str)
                or _observation_sha(record["public_text"]) != record.get("public_sha256")
                or not _room_entry_public_text_supported(content, record.get("room_id"),
                    record.get("choice_id"), record.get("source_text"), record["public_text"])):
            continue
        choice_say = record.get("origin") == "choice_say"
        if choice_say:
            declarations = choice_say_definitions(content, record.get("choice_id"))
            if not any(row["source_path"] == record.get("source_path")
                       and row["entry_path"] == record.get("entry_path")
                       and row["source_text"] == record.get("source_text")
                       and _observation_sha(row["source_text"]) == record.get("source_sha256") for row in declarations):
                continue
        metadata = {key: deepcopy(record[key]) for key in
                    ("room_id", "scene", "source_path", "entry_path", "source_sha256", "public_sha256",
                     "choice_id", "log_index", "log_event_index", "move_log_event_index", "message_index", "display_sha256") if key in record}
        metadata.update(kind="displayed_choice_observation" if choice_say else "displayed_room_entry_observation",
                        authority="engine_displayed_choice" if choice_say else "engine_displayed_room_entry",
                        scope="observed_at_action_not_NPC_memory" if choice_say else "observation_at_entry_not_global_truth")
        rows.append({"text": record["public_text"], "metadata": metadata})
    return rows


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


def _scenario_view_engine(payload):
    """직접 출력 API도 같은 정규 정의와 공개 조건을 사용한다."""
    from game.engine import Engine, SENTENCE_SPLIT
    snapshot = payload.get("scenario_disclosure_state")
    trusted = isinstance(snapshot, _EngineScenarioState) and snapshot.get("schema") == "engine_scenario_disclosure_1"
    if not trusted:
        snapshot = payload.get("game_state", {})
    if not isinstance(snapshot, dict):
        return None
    content = _canonical_scenario_content(snapshot) if trusted else _scenario_disclosure_content()
    if content is None:
        return None
    preview = trusted and getattr(content, "campaign_chapter_source", None) == "scenario_rag_preview"
    if preview:
        content = copy(content)
        content.cards = dict(content.cards)
        for identifier in ("scn-s1-npc-halvik", "scn-q1-npc-sera"):
            if identifier in content.cards:
                content.cards[identifier] = dict(content.cards[identifier])
    cls = snapshot.get("cls")
    character = next((row for row in content._chars if row["cls"] == cls), None)
    if character is None:
        return None
    engine = Engine(content=content, char_id=character["id"])
    scene = snapshot.get("scene")
    if type(scene) is not int or scene < 1:
        return None
    engine.s.scene = scene
    engine.s.room = snapshot.get("room", snapshot.get("current_room", engine.s.room))
    for key in ("flags", "visited"):
        values = snapshot.get(key, [])
        if not isinstance(values, (list, tuple, set)) or any(not isinstance(value, str) for value in values):
            return None
        setattr(engine.s, key, set(values))
    for key in ("vars", "inventory"):
        value = snapshot.get(key, {})
        if not isinstance(value, dict):
            return None
        setattr(engine.s, key, deepcopy(value))
    if trusted:
        for row in snapshot.get("deferred_parts", []):
            if not isinstance(row, dict):
                continue
            key, identifier = row.get("id"), row.get("card_id")
            if not isinstance(key, str) or not isinstance(identifier, str) or not key.startswith(identifier + "#"):
                continue
            index = key[len(identifier) + 1:]
            parts = content.card_views.get(identifier, {}).get("parts", [])
            if not index.isdigit() or int(index) >= len(parts):
                continue
            match = parts[int(index)].get("match", "")
            sentences = SENTENCE_SPLIT.split(content.cards.get(identifier, {}).get("player_text", ""))
            engine.s.deferred[key] = {"card": identifier, "part": " ".join(text for text in sentences if match in text)}
    hero = snapshot.get("hero", {})
    if isinstance(hero, dict):
        conditions = hero.get("conditions", {})
        if isinstance(conditions, list):
            conditions = {name: None for name in conditions if isinstance(name, str)}
        if isinstance(conditions, dict):
            engine.hero.conditions = deepcopy(conditions)
    shown = snapshot.get("shown", {}) if trusted else {}
    if not isinstance(shown, dict):
        return None
    # 원래 캐릭터 ID가 전달됐더라도 같은 직업으로 생성한 보기의 ID와 대조한다.
    knower = hero.get("id", engine.hero.id) if isinstance(hero, dict) else engine.hero.id
    engine.s.shown = {identifier: [engine.hero.id] for identifier, knowers in shown.items()
                      if isinstance(knowers, (list, tuple, set)) and knower in knowers}
    if trusted:
        done = snapshot.get("done", [])
        if not isinstance(done, (list, tuple, set)) or any(not isinstance(identifier, str) for identifier in done):
            return None
        engine.s.done = set(done)
    if preview:
        from campaign import CampaignProgressionMixin
        CampaignProgressionMixin._campaign_sync_people(engine)
    return engine


def _current_card_source_view(engine, identifier, text):
    """출처별 once 완료 규칙으로 현재 위치와 획득 당시 지식을 분리한다."""
    from game.engine import SENTENCE_SPLIT
    result = {"card_id": identifier, "text": text}
    rule = engine.c.card_views.get(identifier, {}).get("current_view")
    if not isinstance(rule, dict) or not isinstance(rule.get("completed_source"), dict):
        return result
    source = rule["completed_source"]
    action, flag, item = source.get("action_id"), source.get("flag"), source.get("item_id")
    if any(not isinstance(value, str) or not value for value in (action, flag, item)):
        return result
    definition = engine.c.choices.get(action, {})
    effects = definition.get("effects", [])
    if (not definition.get("once") or action not in engine.s.done or flag not in engine.s.flags
            or not any(effect.get("give") == item for effect in effects)
            or not any(effect.get("show") == identifier for effect in effects)):
        return result
    quantity = engine.s.inventory.get(item, 0)
    if type(quantity) is not int or quantity < 0:
        return result
    sentences = [sentence.strip() for sentence in SENTENCE_SPLIT.split(text) if sentence.strip()]
    kept = [sentence for sentence in sentences if not any(match in sentence for match in rule.get("drop", []))]
    sections = []
    for sentence in kept:
        kind = next((part.get("kind") for part in rule.get("sections", [])
                     if isinstance(part, dict) and isinstance(part.get("match"), str) and part["match"] in sentence),
                    "acquisition_observation")
        if kind not in {"item_description", "acquisition_observation"}:
            kind = "acquisition_observation"
        if sections and sections[-1]["kind"] == kind:
            sections[-1]["text"] += " " + sentence
        else:
            sections.append({"kind": kind, "text": sentence})
    result.update(text=" ".join(kept), current_sections=sections,
                  completed_source={"action_id": action, "item_id": item, "current_quantity": quantity})
    return result


def _render_current_source_view(public, scope=None):
    """표시한 범위를 넓히지 않으며 지식의 시점만 명시한다. 새 행동은 서술하지 않는다."""
    if not public.get("current_sections"):
        return public["text"] if scope is None else scope
    rows = []
    quantity = public["completed_source"]["current_quantity"]
    for section in public["current_sections"]:
        text = section["text"] if scope is None else _disclosure_scope_intersection(scope, section["text"])
        text = re.sub(r"^\[[^\]\n]+\](?:\s*\([^)]*\))?\s*", "", text).strip()
        if not text:
            continue
        if section["kind"] == "item_description":
            title = _CURRENT_VIEW_TITLES[0] if quantity > 0 else _CURRENT_VIEW_TITLES[1]
        else:
            title = _CURRENT_VIEW_TITLES[2]
        rows.append("[" + title + "] " + text)
    return "\n".join(rows)


def public_scenario_source_view(engine):
    """카드의 표시 권한·조건부 문장으로만 모델용 공개 원문을 만든다.

    NPC/장면 묘사는 현재 장면·방문·직업·flag가 허용하는 정규 공개 본문을
    유지한다. 조사·판정·획득 단서는 실제 shown 기록이 있어야 한다.
    """
    result = {}
    if engine is None:
        return result
    for identifier, card in engine.c.cards.items():
        known = engine.hero.id in engine.s.shown.get(identifier, [])
        if not (known or card.get("kind") in {"npc", "desc"}):
            continue
        if not engine.eligible(identifier, engine.hero) or not card.get("player_text"):
            continue
        text, _ = engine._view_text(identifier)
        # 조건이 충족돼도 실제 재열람으로 전달하기 전의 부분은 공개하지 않는다.
        removed_part = False
        for pending in engine.s.deferred.values():
            if (isinstance(pending, dict) and pending.get("card") == identifier
                    and isinstance(pending.get("part"), str)):
                text = text.replace(pending["part"], "")
                removed_part = True
        if removed_part:
            text = " ".join(text.split())
        if not isinstance(text, str) or not text.strip():
            continue
        row = _current_card_source_view(engine, identifier, text)
        result[identifier] = row
        # 실제 사건으로 공개한 별도 카드가 있을 때만 GM 원본 ID의 검색 결과를
        # 그 공개 카드로 연결한다. GM 원문 자체를 전달하지 않는다.
        source = card.get("source", {})
        if known and isinstance(source, dict) and source.get("type") == "source_disclosure":
            original = source.get("card_id")
            if isinstance(original, str):
                result[original] = row
    return result


def _disclosure_scope_intersection(original, current):
    """실제 표시 사건의 범위를 현재 정규 공개 문장과 교차한다. 새 문장을 만들지 않는다."""
    from game.engine import SENTENCE_SPLIT
    if not isinstance(original, str) or not isinstance(current, str):
        return ""
    header = re.match(r"^\[[^\]\n]+\](?:\s*\([^)]*\))?\s*", original)
    body = original[header.end():] if header else original
    # 앞선 모델 사본에 붙인 구조적 시점 제목만 정규화한다. 원문 문장을 삭제하지 않는다.
    body = re.sub(r"(?m)^\[(?:" + "|".join(map(re.escape, _CURRENT_VIEW_TITLES)) + r")\]\s*", "", body)
    normalize = lambda text: " ".join(text.split())
    allowed = normalize(current)
    if not allowed or not normalize(body):
        return ""
    if normalize(body) in allowed:
        return original.strip()
    kept = [sentence.strip() for sentence in SENTENCE_SPLIT.split(body)
            if normalize(sentence) and normalize(sentence) in allowed]
    if not kept:
        return ""
    return ((header.group() if header else "") + " ".join(kept)).strip()


def _project_disclosure_rows(records, viewer, allowed):
    """원장 사본의 모델용 public_text만 현재 보기로 좁힌다. ID·상태·원문은 유지한다."""
    from actions import present_world_observation
    if not isinstance(records, list):
        return records
    result = []
    for original in records:
        if not isinstance(original, dict):
            continue
        row = deepcopy(original)
        identifier = row.get("source_card_id")
        if not identifier:
            result.append(row)  # 실제 실행 결과 등 카드에 속하지 않는 의무는 유지한다.
            continue
        public = allowed.get(identifier)
        if (viewer is None or public is None or public["card_id"] != identifier
                or viewer.hero.id not in viewer.s.shown.get(identifier, [])):
            continue
        current = present_world_observation(viewer, public["text"], source_kind="card", source_id=identifier)
        safe = _disclosure_scope_intersection(row.get("public_text") or row.get("source_text"), current)
        if not safe:
            continue
        row["public_text"] = _render_current_source_view(public, safe)
        if not row["public_text"].strip():
            continue
        if "source_text" in row:
            row["source_text"] = row["public_text"]  # 옛 fallback 본문을 되살리지 않는다.
        result.append(row)
    return result


class _ScenarioProjectionReport(dict):
    """동일 전달 사본의 제거 진단만 잇습니다. 공개 권한으로 사용하지 않습니다."""


def _projection_digest(value):
    try:
        encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False,
                             separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError, OverflowError):
        return None
    return hashlib.sha256(encoded).hexdigest()


def _projection_rows_digest(payload):
    records = []
    def walk(node, path=()):
        if isinstance(node, dict):
            for key, value in node.items():
                if key in {"scenario_disclosure_report", "scenario_disclosure_state", "upstream_handoff"}:
                    continue
                if key in {"scenario_results", "scenarios", "provided_sources", "actual_sources", "sources"}:
                    records.append([path + (key,), value])
                else:
                    walk(value, path + (key,))
        elif isinstance(node, list):
            for index, value in enumerate(node):
                walk(value, path + (index,))
    walk(payload)
    return _projection_digest(records)


def _projection_scope(payload, state, authority):
    trace = payload.get("input_trace")
    return _projection_digest({"authority": authority, "state": state,
        "player_input": payload.get("player_input"), "retrieval_query": payload.get("retrieval_query"),
        "input_retrieval_query": trace.get("retrieval_query") if isinstance(trace, dict) else None})


def _projection_report(authority, removed, provided, reasons, scope, rows_digest):
    report = _ScenarioProjectionReport(authority=authority,
        removed_card_ids=list(dict.fromkeys(removed)), provided_card_ids=list(dict.fromkeys(provided)),
        removed_reasons=[{"card_id": identifier, "reason": reason}
                         for identifier, reason in dict.fromkeys(reasons)])
    report._scope, report._rows = scope, rows_digest
    report._content = _projection_digest(report)
    return report


def _previous_projection(report, scope, rows_digest):
    return (type(report) is _ScenarioProjectionReport and scope is not None and rows_digest is not None
            and getattr(report, "_scope", None) == scope and getattr(report, "_rows", None) == rows_digest
            and getattr(report, "_content", None) == _projection_digest(report))


def scenario_projection_diagnostics(payload):
    """내부에서 검증한 카드 ID·권위·거절 사유만 복사합니다. 원문은 담지 않습니다."""
    report = payload.get("scenario_disclosure_report") if isinstance(payload, dict) else None
    if type(report) is not _ScenarioProjectionReport:
        return None
    snapshot = payload.get("scenario_disclosure_state")
    state = snapshot if isinstance(snapshot, _EngineScenarioState) else payload.get("game_state")
    if not _previous_projection(report, _projection_scope(payload, state, report.get("authority")),
                                _projection_rows_digest(payload)):
        return None
    return deepcopy(dict(report))


def _scenario_rejection_reason(viewer, identifier):
    if not isinstance(identifier, str):
        return "missing_card_id"
    if viewer is None:
        return "public_view_unavailable"
    card = viewer.c.cards.get(identifier)
    if card is None:
        return "unknown_card_id"
    if viewer.hero.id not in viewer.s.shown.get(identifier, []) and card.get("kind") not in {"npc", "desc"}:
        return "not_displayed_to_hero"
    if not viewer.eligible(identifier, viewer.hero):
        return "public_conditions_not_met"
    return "no_current_public_text"


def project_scenario_handoff(value, engine=None):
    """검색 사본만 공개 원문으로 재구성한다. 카드 ID·상태가 권한의 기준이다.

    검색 점수와 상대 순서는 유지하되 미공개/불명 ID는 제외한다. 원문을
    담을 수 있는 검색 metadata는 복사하지 않고 S 번호는 남은 순서로 붙인다.
    """
    payload = json.loads(value) if isinstance(value, str) else deepcopy(value)
    if not isinstance(payload, dict):
        return payload
    if engine is not None:
        payload["scenario_disclosure_state"] = scenario_disclosure_state(engine)
    viewer = engine if engine is not None else _scenario_view_engine(payload)
    authority = ("engine_public_card_view" if engine is not None or isinstance(payload.get("scenario_disclosure_state"), _EngineScenarioState)
                 else "canonical_static_public_view")
    allowed = public_scenario_source_view(viewer)
    snapshot = payload.get("scenario_disclosure_state")
    scope_state = snapshot if isinstance(snapshot, _EngineScenarioState) else payload.get("game_state")
    removed, provided, reasons = [], [], []
    containers = 0

    def rows(records):
        if not isinstance(records, list):
            return records
        selected = []
        for original in records:
            if not isinstance(original, dict):
                continue
            metadata = original.get("metadata", {})
            identifier = original.get("card_id") or (metadata.get("card_id") if isinstance(metadata, dict) else None)
            public = allowed.get(identifier) if isinstance(identifier, str) else None
            if public is None:
                rejected = identifier if isinstance(identifier, str) else "unknown"
                removed.append(rejected)
                reasons.append((rejected, _scenario_rejection_reason(viewer, identifier)))
                continue
            score = original.get("score")
            score = score if type(score) in (int, float) and math.isfinite(score) else None
            prior = metadata.get("retrieved_card_id") if isinstance(metadata, dict) else None
            retrieved = prior if isinstance(prior, str) and allowed.get(prior, {}).get("card_id") == public["card_id"] else identifier
            selected.append({"source": "scenario", "text": _render_current_source_view(public), "score": score,
                             "metadata": {"card_id": public["card_id"], "retrieved_card_id": retrieved,
                                          "public_card_id": public["card_id"], "authority": authority}, "card_id": public["card_id"],
                             "source_id": "S" + str(len(selected) + 1)})
            provided.append(public["card_id"])
        return selected

    def walk(node):
        nonlocal containers
        if isinstance(node, dict):
            old = node.pop("scenario_disclosure_report", None)
            start_removed, start_provided, start_reasons = len(removed), len(provided), len(reasons)
            start_containers = containers
            logical_handoff = node is payload or isinstance(node.get("player_input"), str)
            scope = _projection_scope(node, scope_state, authority) if logical_handoff else None
            same_question = node is payload or node.get("player_input") == payload.get("player_input")
            if (same_question and type(old) is _ScenarioProjectionReport
                    and _previous_projection(old, scope, _projection_rows_digest(node))):
                removed.extend(old["removed_card_ids"])
                reasons.extend((row["card_id"], row["reason"]) for row in old["removed_reasons"])
            # 과거 read_handoff가 보관한 전체 검색 원문은 모델 경계에 재사용하지 않는다.
            node.pop("upstream_handoff", None)
            for key, item in list(node.items()):
                if key in {"scenario_results", "scenarios"}:
                    containers += 1
                    node[key] = rows(item)
                elif key == "disclosure_obligations":
                    node[key] = _project_disclosure_rows(item, viewer, allowed)
                elif key in {"provided_sources", "actual_sources", "sources"} and isinstance(item, list):
                    containers += 1
                    scenario_rows = [row for row in item if isinstance(row, dict) and (
                        row.get("source") == "scenario" or re.fullmatch(r"S[1-9][0-9]*", str(row.get("label", "")))
                        or row.get("card_id") or isinstance(row.get("metadata"), dict) and row["metadata"].get("card_id"))]
                    node[key] = [row for row in item if row not in scenario_rows] + rows(scenario_rows)
                elif key != "scenario_disclosure_state":
                    walk(item)
            if containers > start_containers and logical_handoff:
                node["scenario_disclosure_report"] = _projection_report(authority,
                    removed[start_removed:], provided[start_provided:], reasons[start_reasons:], scope,
                    _projection_rows_digest(node))
        elif isinstance(node, list):
            for item in node:
                walk(item)
    walk(payload)
    return payload


def project_action_scenario_inputs(value, handoff=None):
    """직접 행동 API의 caller와 별도 handoff에 같은 엔진 보기 권한을 연결한다."""
    caller = deepcopy(value)
    original = deepcopy(handoff if handoff is not None else caller.get("input_handoff")) if isinstance(caller, dict) else None
    if isinstance(original, str):
        original = json.loads(original)
    authority = caller.get("scenario_disclosure_state") if isinstance(caller, dict) else None
    if not isinstance(authority, _EngineScenarioState) and isinstance(original, dict):
        authority = original.get("scenario_disclosure_state")
    if isinstance(authority, _EngineScenarioState):
        caller["scenario_disclosure_state"] = deepcopy(authority)
        if isinstance(original, dict):
            original["scenario_disclosure_state"] = deepcopy(authority)
    if handoff is None and isinstance(caller, dict) and isinstance(original, dict):
        caller["input_handoff"] = original
    return project_scenario_handoff(caller), project_scenario_handoff(original) if handoff is not None else None

SPAN = re.compile(r"(?:지난\s*)?(?:반\s*년|\d+\s*(?:년|개월|달|주|일)|(?:한|두|세|네|다섯|여섯|일곱|여덟|아홉|열)\s*(?:년|개월|달|주|일))(?:\s*(?:전부터|전|사이|동안|째))?")
TOPIC = {"water": r"우물(?:물)?|물길|물이|말랐|마르|말라|끊겼|끊긴",
         "missing": r"실종(?:자)?|가족|남편|아내|따님|딸|아들|사라|목격|행방|두\s*(?:사람|분)|그들|그분"}
STATUS = {
    "alive": re.compile(r"살아\s*(?:있|계|돌아)|생존(?:해|했|중)|무사(?:해|합|하오)|목숨.{0,5}붙어|숨을\s*쉬"),
    "dead": re.compile(r"죽(?:었|은|지)|사망(?:했|한|을\s*확인)|숨졌|시신(?:으로)?\s*(?:발견|확인)"),
    "returned": re.compile(r"돌아왔|돌아오셨|귀환했"),
    "search_completed": re.compile(r"(?:수색|가족.{0,4}찾기|의뢰).{0,16}(?:완료|끝났|해결)|찾았|찾아냈|구출했|구출됐"),
}
UNKNOWN = re.compile(r"모르|모릅|알지\s*못|알\s*수\s*없|확인.{0,10}(?:없|않|어렵|못)|단정.{0,10}(?:없|않)|확실.{0,10}(?:없|않)|미확인|미정")
HEARSAY = re.compile(r"소문|추측|전언|(?:라고|다고|다는).{0,8}(?:들었|하더|전해)|확인되지\s*않은")
NEGATION = re.compile(r"아니(?:고|에|다|라|며|었|$)|아닌|사실.{0,6}(?:아니|없)|맞지\s*않|끊기지\s*않|마르지\s*않|죽지\s*않|않았|없었")
QUOTES = re.compile(r'“[^“”]*”|"[^"\n]*"|‘[^‘’]*’|\'[^\'\n]*\'')


def compact(text):
    return re.sub(r"\s+", "", text or "")


def unquoted_text(text):
    """인용된 발언과 현재 화자의 직접 주장을 분리하되 위치는 유지한다."""
    return QUOTES.sub(lambda m: " " * len(m.group()), text)


def clauses(text, aliases=()):
    subjects = r"우물|물길|물이|가족|실종자|남편|아내|따님|딸|아들|두\s*(?:사람|분)|그들|그분"
    if aliases:
        subjects += "|" + "|".join(map(re.escape, aliases))
    boundary = (r"[.!?。！？;\n]+|[,，]\s*|(?:하지만|그러나|반면|다만)\s*|(?<=지만)\s*"
                r"|(?<=[가-힣])(?:고|며)\s+(?=(?:" + subjects + r"))")
    return [s.strip() for s in re.split(boundary, text) if s.strip()]


def period_key(value):
    text = compact(value)
    words = {"한": 1, "두": 2, "세": 3, "네": 4, "다섯": 5, "여섯": 6,
             "일곱": 7, "여덟": 8, "아홉": 9, "열": 10}
    if "반년" in text:
        amount, unit = 6, "months"
    else:
        match = re.search(r"(\d+|한|두|세|네|다섯|여섯|일곱|여덟|아홉|열)(년|개월|달|주|일)", text)
        if not match:
            return None
        amount = int(match[1]) if match[1].isdigit() else words[match[1]]
        unit = {"년": "months", "개월": "months", "달": "months", "주": "weeks", "일": "days"}[match[2]]
        if match[2] == "년": amount *= 12
    scope = "window" if "사이" in text or "지난" in text else "past" if "전" in text else "duration"
    return amount, unit, scope


def modality(text, *, match=None, metadata=None):
    """부정·유보·소망·전언을 확정 주장과 구분한다. 다른 절은 여기 들어오지 않는다."""
    tail = text[match.end():] if match else text
    if match and (re.search(r"^(?:기를|길\s*바라|으면|다면|는다면|을\s*수도|을지도)", tail)
                  or re.search(r"(?:바라|희망|빌고|좋겠)", text)):
        return "hypothetical", "affirmed"
    if UNKNOWN.search(text):
        # '살아 있는지는 모른다' 같은 명제 자체의 미정. 소문은 별도로 남긴다.
        if not HEARSAY.search(text): return "unknown", "unknown"
    evidence = (metadata or {}).get("evidence") or {}
    tags = " ".join(str(x) for x in [(metadata or {}).get("kind"), evidence.get("type"), evidence.get("certainty")])
    if HEARSAY.search(text) or re.search(r"rumor|hearsay|unconfirmed|소문|전언", tags, re.I):
        return "hearsay", "negated" if NEGATION.search(text) else "affirmed"
    if NEGATION.search(text): return "asserted", "negated"
    return "asserted", "affirmed"


def period_claims(text, *, fallback_topic=None, aliases=()):
    result = []
    for clause in clauses(text, aliases):
        for span in SPAN.finditer(clause):
            anchors = []
            for topic, pattern in {"water": r"마르|말랐|말라|끊겼|끊긴|끊겨", "missing": r"실종|사라|목격"}.items():
                if topic == "water" and not re.search(r"우물|물길|물이|물은|물의", clause): continue
                for anchor in re.finditer(pattern, clause):
                    anchors.append((max(span.start()-anchor.end(), anchor.start()-span.end(), 0), topic))
            if not anchors:
                for topic, pattern in TOPIC.items():
                    for anchor in re.finditer(pattern, clause):
                        anchors.append((max(span.start()-anchor.end(), anchor.start()-span.end(), 0), topic))
            distance = min((x[0] for x in anchors), default=None)
            nearest = {topic for d, topic in anchors if d == distance}
            topic = next(iter(nearest)) if len(nearest) == 1 else fallback_topic if not nearest else None
            certainty, polarity = modality(clause)
            normalized = period_key(span.group())
            result.append({"topic": topic, "value": span.group(), "normalized_value": list(normalized) if normalized else None,
                           "polarity": polarity, "certainty": certainty, "clause": clause})
    return result


def subjects_in(text, people, *, default_group=False, aliases=None):
    matched = [person for person in people if person in text]
    if matched: return matched
    roles = [person for alias, person in (aliases or {}).items() if alias in text]
    if roles: return list(dict.fromkeys(roles))
    # '실종자 가렌'처럼 다른 사람을 명시했으면 가족 전체의 근거로 확대하지 않는다.
    named = re.search(r"실종자\s+([가-힣]{2,6})(?:은|는|이|가|의|을|를|[ ,·])", text)
    if named and named[1] not in people: return []
    explicit = re.match(r"([가-힣]{2,6})(?:은|는|이|가)\s", text)
    if explicit and not re.fullmatch(r"가족(?:분들)?|실종자(?:들)?|두사람|그분(?:들)?|그들|남편|아내|따님|딸|아들", explicit[1]):
        return []
    if re.search(TOPIC["missing"], text) or default_group:
        return list(people) or ["group:missing"]
    return []


def status_claims(text, people, *, question_relevant=False, metadata=None, aliases=None):
    rows = []
    for clause in clauses(text, list(people)+list(aliases or {})):
        for field, pattern in STATUS.items():
            for hit in pattern.finditer(clause):
                subjects = ["quest:family"] if field == "search_completed" else subjects_in(clause, people, default_group=question_relevant, aliases=aliases)
                if field == "search_completed" and not re.search(r"가족|실종|행방|그분|두\s*(?:사람|분)", clause):
                    if not question_relevant: continue
                certainty, polarity = modality(clause, match=hit, metadata=metadata)
                rows.extend({"subject_id": person, "predicate": field, "value": True,
                             "certainty": certainty, "polarity": polarity, "clause": clause} for person in subjects)
        if "시신" in clause and re.search(r"대조|확인|신원|임을", clause) and not UNKNOWN.search(clause) and not HEARSAY.search(clause):
            rows.extend({"subject_id": person, "predicate": "dead", "value": True,
                         "certainty": "asserted", "polarity": "affirmed", "clause": clause}
                        for person in subjects_in(clause, people, aliases=aliases))
    return rows


def canonical_status(field):
    return ("life_state", field) if field in {"alive", "dead"} else (field, True)


def authoritative_values(view, subject, predicate):
    """동일 주체·술어의 권한을 비교한다. 같은 권한의 충돌은 임의로 고르지 않는다."""
    priority = {"engine_event": 3, "received_report": 3, "recorded_quest": 3, "public_source": 1}
    rows = [a for a in view.get("atoms", []) if a["subject_id"] == subject and a["predicate"] == predicate
            and a["certainty"] in {"confirmed", "source_statement"} and a["polarity"] == "affirmed"]
    highest = max((priority.get(a["source_ref"]["authority"], 0) for a in rows), default=-1)
    return [a["value"] for a in rows if priority.get(a["source_ref"]["authority"], 0) == highest]


def received_reports(payload):
    actor = payload.get("actor_context") or {}
    speaker = actor.get("card_id") or actor.get("speaker_id")
    result = []
    if not speaker: return result
    question = str(payload.get("player_input") or "")
    for row in (payload.get("quest_context") or {}).get("confirmed_reports", []):
        if not (isinstance(row, dict) and row.get("confirmed") is True and row.get("recipient_speaker_id") == speaker
                and isinstance(row.get("public_text"), str) and row["public_text"].strip()): continue
        facts = row.get("facts") if isinstance(row.get("facts"), dict) else {}
        names = [x for x in facts.get("deaths_confirmed", []) if isinstance(x, str) and x]
        relevant = bool(re.search(TOPIC["missing"], question) or any(x in question for x in names)
                        or re.search(r"전해|보고|알려|소식|들으|들었|들어|사망", question))
        result.append({**deepcopy(row), "facts": deepcopy(facts), "question_relevant": relevant})
    return result


_EPI_WITNESS = re.compile(r"목격(?:했|한|하였)|봤(?:다|어|습니다|던|는지)|보았(?:다|어|습니다|던|는지)|본\s*(?:것|건|적|모습|날|때)|(?:보지|목격하지)\s*(?:않|못)")
_EPI_MEMORY = re.compile(r"기억(?:한|하|해|합|했|이|은|을)")
_EPI_HEARSAY = re.compile(r"전해\s*들|전해\s*듣|전해졌|소문|전언|(?:라고|다고|다는).{0,12}(?:들었|듣|하더|해요|합니다)")
_EPI_OVERLAP = re.compile(r"(?:으?면서|던\s*순간|는\s*순간|자마자).{0,50}(?:사라|실종)")
_EVENT_CAUSE = re.compile(r"때문|덕분|탓|원인|초래|야기|불러(?:왔|온|오)|이끌|유인|(?:사라지|실종되)게\s*(?:했|만들)")
_EVENT_LIMIT = re.compile(r"유일(?:한|하|해)|오직|단\s*하나|최소|최대|필수|반드시|없으면.{0,12}(?:불가|안\s*되|못)")
_PERSONAL_EVENT = re.compile(
    r"(?:제가|내가|저는|나는|저도|나도|우리가|우리는|우리도|저희가|저희는)\s*"
    r"(?:(?:그날\s*밤|그날|당시|그때|밤에|이곳에서|거기서|함께|모두|역시|전에|한때)\s*){0,4}"
    r"(?:실종(?:됐|되었)|사라졌|납치(?:됐|되었|당했)|끌려갔|"
    r"(?:실종된|사라진|납치된|끌려간)\s*(?:적|것|건|날|때|상태))")
_OBJECTIVE_SCOPE = re.compile(r"단서|증거|조건|금액|돈|선금|가격|수량|비용|준비물|도구|장비|열쇠|재료|통과|필요|실종|사라|납치|끌려|죽|사망|원인|방법")
_AFFECTIVE_SCOPE = re.compile(r"희망|위안|위로|기쁨|소망|바람|마음|감사|고맙|안심|기뻐|행복|걱정|두렵|불안|최선을|힘이\s*나|최대한\s*(?:돕|도와|도울|노력)")


def _source_bound_event_kinds(text):
    """원문 범위를 넘어가기 쉬운 관계·범위·화자 사건만 한정해 구별합니다."""
    affective = bool(_AFFECTIVE_SCOPE.search(text) and not _OBJECTIVE_SCOPE.search(text))
    cause, limit = _EVENT_CAUSE.search(text), _EVENT_LIMIT.search(text)
    def affective_target(hit):
        tail = text[hit.end():] if hit else ''
        return bool(_AFFECTIVE_SCOPE.search(tail) and not _OBJECTIVE_SCOPE.search(tail))
    emotion_effect = bool(cause and cause.group() in {'때문','덕분','탓'} and affective_target(cause))
    return (["event_causation"] if cause and not (affective or emotion_effect) else []) + (
        ["objective_limit"] if limit and not (affective or affective_target(limit)) else []) + (
        ["personal_event"] if _PERSONAL_EVENT.search(text) else [])


def _source_bound_nonassertion(text):
    if text.rstrip().endswith(("?", "？")):
        return True
    if re.search(r"(?:인지|는지|였는지|었는지).{0,24}(?:모르|알\s*수\s*없|확인.{0,8}(?:못|없)|알려\s*주)", text):
        return True
    if re.search(r"(?:단정|확정|확신|보장|판단|확인).{0,12}(?:없|못|않|어렵)", text):
        return True
    if re.search(r"(?:때문|원인|유일|최소|최대|필수|실종|사라|납치|끌려).{0,22}(?:아니|아닌|아닙|않)", text):
        return True
    if re.search(r"(?:원인|유일|최소|최대|필수).{0,22}(?:라고|다고|이라).{0,8}할\s*수\s*없", text):
        return True
    return bool(not re.search(r"일지도|것\s*같|생각|추측", text)
                and re.search(r"(?:주세요|주십시오|주실래요|해볼게요|해\s*봅시다|가\s*봅시다)[.!。！]*$", text))


def _literal_statement(text):
    value = re.sub(r'\s+', '', text).strip('“”\"‘’\'')
    return value.rstrip('.!?。！？').strip('“”\"‘’\'')


def _source_bound_statements(text):
    # 숫자 사이의 점은 문장 끝이 아닙니다. 소수 값의 뒤쪽을 버리지 않습니다.
    parts = re.split(r'((?<!\d)[.!?。！？]+|[.!?。！？]+(?!\d)|\n+)', text)
    return [parts[i].strip() + (parts[i+1] if i+1 < len(parts) and '\n' not in parts[i+1] else '')
            for i in range(0, len(parts), 2) if parts[i].strip()]


def inspect_source_bound_events(blocks, contract):
    """고위험 관계는 같은 원문 문장을 보존할 때만 허용합니다. 일반 의미 판정은 아닙니다."""
    support = (contract.get('epistemic_sources') or {}).get('source_bound_spans', [])
    codes = {'event_causation':'unsupported_event_causation', 'objective_limit':'unsupported_objective_limit',
             'personal_event':'unsupported_personal_event'}
    issues = []
    roles = contract.get('request_roles') or {}
    purpose = contract.get('request_purpose') or ''
    # 상대에게 해 주겠다는 동사의 어간을 검사해 조건·제안형도 같은 수행 역할로 읽습니다.
    service = r'(?:드리|드릴|드려)'
    tasks = [(r'찾|수색|구출', rf'찾아\s*(?:{service}|주겠)|찾겠|찾을게|찾아\s*나서겠|(?:수색|구출)(?:해\s*{service}|하겠|할게)'),
             (r'조사|확인', rf'조사(?:해\s*{service}|하겠|할게|하기\s*위해)|제가.{{0,20}}확인(?:하겠|할게)'),
             (r'전달|배달|가져|건네', rf'제가.{{0,24}}(?:전달|배달|가져|건네).{{0,12}}(?:{service}|하겠|할게|주겠)')]
    reverse = (roles.get('status') in {'offered','accepted','reported','completed'}
               and roles.get('requester') == 'speaker' and roles.get('performer') == 'listener')
    for block in blocks:
        if block.get('kind') not in (None, 'speech'):
            continue
        raw = block.get('text', '')
        quoted = [match.group()[1:-1] for match in QUOTES.finditer(raw)]
        units = [row for value in quoted+[unquoted_text(raw)] for row in _source_bound_statements(value)]
        for text in units:
            kinds = _source_bound_event_kinds(text)
            if kinds and not _source_bound_nonassertion(text):
                for kind in kinds:
                    statement_sha = hashlib.sha256(_literal_statement(text).encode('utf-8')).hexdigest()
                    supported = any(kind in row.get('kinds', []) and not row.get('nonassertive')
                        and statement_sha == row.get('normalized_statement_sha256')
                        and (kind != 'personal_event' or row.get('owned_by_current_speaker')) for row in support)
                    if not supported:
                        issues.append({'code':codes[kind], 'clause':text,
                            'message':'이 사건 관계·대상·객관적 범위를 뒷받침하는 같은 원문 문장이 없습니다.'})
        if reverse:
            for text in re.findall(r'[^.!?。！？\n]+[.!?。！？]?', unquoted_text(raw)):
                if re.search(rf'하지\s*않|(?:할|드릴|찾을)\s*수(?:는|도)?\s*없|못\s*하|해드렸|찾아드렸|수색했|조사했|{service}(?:지는?|는\s*(?:것|건)(?:이|은)?)\s*(?:않|아니)', text):
                    continue
                if any(re.search(goal, purpose) and re.search(action, text) for goal, action in tasks):
                    issues.append({'code':'request_performer_reversal', 'clause':text,
                        'message':'현재 의뢰를 부탁한 인물이 상대방의 수행 역할을 자신의 일로 바꾸지 마세요.'})
    return issues


def _epistemic_assertion(text):
    """명시적인 부정·유보·전언만 분리한다. 사건의 일반 의미를 추정하지 않는다."""
    if _EPI_HEARSAY.search(text):
        return "hearsay"
    if UNKNOWN.search(text) or re.search(r"기억.{0,8}(?:못|않|없)|(?:봤|보았|본|목격).{0,10}(?:는지|인지|을지)", text):
        return "uncertain"
    if re.search(r"못\s*(?:봤|보았|보|목격)|(?:보지|목격하지)\s*(?:않|못)|(?:본\s*적|목격한\s*적).{0,6}없|(?:본\s*것|봤다는\s*것).{0,8}아니", text):
        return "negated"
    return "affirmed"


def epistemic_source_view(payload, sources):
    """원문에 명시된 기억·전언·목격 유형과 소유자만 보존한다.

    knowledge.direct의 주제 목록은 직접 관찰한 사건 목록이 아니다. 귀속이 없는
    RAG 목격 문장은 현재 NPC의 직접 목격 허가로 사용하지 않는다.
    """
    profile = payload.get("speaker_profile") or {}
    actor = payload.get("actor_context") or {}
    speaker = actor.get("card_id") or actor.get("speaker_id") or profile.get("speaker_id") or profile.get("card_id")
    units, source_bound_spans = [], []
    for source in sources:
        metadata = source.get("metadata") or {}
        attribution = metadata.get("evidence") or {}
        if not isinstance(attribution, dict):
            attribution = {}
        origin = "npc_profile" if metadata.get("kind") == "npc_profile" else "provided_source"
        owner = (attribution.get("observer_id") or attribution.get("speaker_id") or attribution.get("holder_id")
                 or (metadata.get("speaker_id") if origin == "npc_profile" else None))
        declared = attribution.get("type")
        for text in _source_bound_statements(source.get('text', '')):
            kinds = _source_bound_event_kinds(text)
            if kinds:
                start = source.get('text', '').find(text)
                source_bound_spans.append({'normalized_statement_sha256':hashlib.sha256(_literal_statement(text).encode('utf-8')).hexdigest(), 'kinds':kinds,
                    'nonassertive':_source_bound_nonassertion(text),
                    'owned_by_current_speaker':bool(speaker and owner == speaker),
                    'source_ref':{'id':source.get('label') or source.get('card_id'),
                        'start':start, 'end':start+len(text),
                        'text_sha256':hashlib.sha256(source.get('text', '').encode('utf-8')).hexdigest()}})
        for span in re.finditer(r"[^.!?。！？\n]+[.!?。！？]?", source.get("text", "")):
            text = span.group().strip()
            if not text:
                continue
            if _EPI_HEARSAY.search(text) or declared in {"hearsay", "reported", "rumor"}:
                mode = "hearsay"
            elif _EPI_MEMORY.search(text) or declared == "memory":
                mode = "memory"
            elif declared in {"direct_observation", "direct_witness", "witness"} or _EPI_WITNESS.search(text):
                mode = "direct_observation"
            else:
                continue
            # '기억한다'는 목격 허가도 면제도 아니다. 원문에 긍정적인 시각
            # 경험이 별도로 명시돼 있는 경우만 그 성분을 보존한다.
            visual = bool(_EPI_WITNESS.search(text))
            if origin == "npc_profile":
                name = profile.get("name")
                body = re.sub(r"^\s*" + re.escape(name) + r"(?:은|는|이|가)\s+", "", text, count=1) if isinstance(name, str) and name else text
                observer = re.match(r"([가-힣A-Za-z0-9_]+?)(?:은|는|이|가)\s+(?:(?:그|이|저)\s+)?(?:\S+(?:을|를)\s+)?(?:직접\s*)?(?:본|봤|보았|목격)", body)
                if observer and observer[1] not in {name, "저", "제", "나", "내"}:
                    visual = False
            units.append({"source_id": source.get("label") or source.get("card_id"), "origin": origin,
                "quote": text, "knowledge_mode": mode, "holder_id": owner,
                "explicit_visual_experience": visual,
                "source_ref": {"id": source.get("label") or source.get("card_id"),
                    "authority": "speaker_profile" if origin == "npc_profile" else metadata.get("authority", "public_source"),
                    "card_id": metadata.get("card_id") or source.get("card_id"),
                    "start": span.start() + len(span.group()) - len(span.group().lstrip()),
                    "end": span.start() + len(span.group()) - len(span.group().lstrip()) + len(text),
                    "text_sha256": hashlib.sha256(source.get("text", "").encode("utf-8")).hexdigest()},
                "owned_by_current_speaker": bool(speaker and owner == speaker),
                "assertion": _epistemic_assertion(text),
                "explicit_missing_event_overlap": bool(_EPI_OVERLAP.search(text) or re.search(r"동시에|동시\s*발생", text))})
    return {"schema": "npc_epistemic_sources.v1", "units": units, "source_bound_spans":source_bound_spans,
            "scope": "explicit_source_modality_and_attributed_observation_not_complete_event_semantics"}


def inspect_epistemic_upgrade(blocks, perspective):
    """현재 NPC의 명시적 목격 주장과 실종 동시성 연결만 제한적으로 검사한다.

    모든 사건을 해석하거나 목격 근거 사이의 사건 동일성을 판정하지 않는다.
    보통 대화·질문·부정·유보·전언을 직접 목격 주장으로 처리하지 않는다.
    """
    units = (perspective or {}).get("units") or []
    if not units:
        return []
    owned = [unit for unit in units if unit.get("owned_by_current_speaker")]
    witness_allowed = any(unit["knowledge_mode"] in {"direct_observation", "memory"}
                          and unit.get("explicit_visual_experience") and unit["assertion"] == "affirmed" for unit in owned)
    overlap_allowed = any(unit.get("explicit_missing_event_overlap") and unit["assertion"] == "affirmed"
                          and unit["knowledge_mode"] != "hearsay" for unit in units)
    issues = []
    for block in blocks:
        if block.get("kind") not in (None, "speech"):
            continue
        scoped_text = re.sub(r"(?:하지만|그러나|반면|다만)\s*|(?<=지만)\s*", "\n", unquoted_text(block.get("text", "")))
        for span in re.finditer(r"[^.!?。！？\n]+[.!?。！？]?", scoped_text):
            text = span.group().strip()
            if text.endswith(("?", "？")) or _epistemic_assertion(text) != "affirmed":
                continue
            witness = _EPI_WITNESS.search(text)
            own_claim = (bool(re.search(r"제가|내가|저는|나는|저도|나도", text))
                         or bool(re.match(r"마지막으로\s*.+본\s*(?:것|건)", text))
                         or bool(re.match(r"(?:직접\s*)?(?:봤|보았|목격)", text)))
            if witness and own_claim and not witness_allowed:
                issues.append({"code": "unsupported_first_person_witness", "clause": text,
                    "message": "현재 화자의 직접 목격 근거 없이 기억·전언을 목격담으로 바꾸지 마세요."})
            if _EPI_OVERLAP.search(text) and not overlap_allowed:
                issues.append({"code": "unsupported_missing_event_overlap", "clause": text,
                    "message": "같은 날의 기억이나 전언만으로 실종과 다른 사건이 동시에 일어났다고 연결하지 마세요."})
    return issues


def build_public_fact_view(payload, *, sources=(), temporal=None, engine_result=None):
    """한 번 추출한 같은 원자가 프롬프트·검사·대체 응답의 권한이 된다."""
    profile = payload.get("speaker_profile") or {}
    actor = payload.get("actor_context") or {}
    speaker = actor.get("card_id") or actor.get("speaker_id") or profile.get("speaker_id")
    reports = received_reports(payload)
    people = list(dict.fromkeys([row["person"] for row in profile.get("relationships", [])
                                 if isinstance(row, dict) and isinstance(row.get("person"), str)]
                                + [x for report in reports for x in report["facts"].get("deaths_confirmed", [])]))
    aliases = {row['relation_to_me']:row['person'] for row in profile.get('relationships', [])
               if isinstance(row,dict) and isinstance(row.get('person'),str) and isinstance(row.get('relation_to_me'),str)}
    for role, polite in [('딸','따님'),('아들','아드님'),('아내','부인')]:
        if role in aliases: aliases[polite]=aliases[role]
    unknown = " ".join(str(x) for x in (profile.get("knowledge") or {}).get("unknown", []))
    facts_text = " ".join(str(x) for x in profile.get("first_person_facts", profile.get("facts", [])))
    requests = [row for row in (payload.get("quest_context") or {}).get("issued_requests", [])
                if isinstance(row, dict) and re.search(r"실종|가족|행방", str(row.get("purpose", "")))]
    active = bool(re.search(r"실종.{0,15}(?:생사|행방|위치)|가족.{0,15}(?:생사|행방).{0,12}모르", unknown+" "+facts_text)) or bool(requests) or bool(reports)
    entities = people or (["group:missing"] if active else [])
    atoms = []
    def add(subject, predicate, value, *, certainty, polarity="affirmed", source_id=None, statement="", authority="public_source", literal=None):
        item = {"subject_id": subject, "predicate": predicate, "value": value, "polarity": polarity,
                "certainty": certainty, "known_by": [speaker] if speaker else [],
                "source_ref": {"id": source_id, "authority": authority}, "statement": statement[:400]}
        if literal is not None: item["literal"] = literal
        item["fact_id"] = "fact:"+hashlib.sha256(repr((subject,predicate,value,polarity,certainty,source_id)).encode()).hexdigest()[:16]
        if not any(x["fact_id"] == item["fact_id"] for x in atoms): atoms.append(item)
    rows = list(sources) if sources else list((payload.get("retrieval") or {}).get("scenario_results", []))
    source_by_id = {row.get('label') or row.get('card_id'):row for row in rows if isinstance(row,dict)}
    for frame in (temporal or {}).get("event_time_bounds", []):
        statement = frame.get("statement", "")
        combined = str(frame.get("subject_context") or "")+" "+statement
        topic = "missing" if re.search(r"실종|사라|목격|행방", combined) else "water" if re.search(TOPIC["water"], combined) else None
        for claim in period_claims(statement, fallback_topic=topic, aliases=people):
            if claim["topic"] in TOPIC:
                original = source_by_id.get(frame.get('source_id'), {})
                metadata = original.get('metadata') if isinstance(original.get('metadata'),dict) else {}
                metadata = {**metadata,'kind':original.get('kind') or metadata.get('kind')}
                certainty, polarity = modality(claim['clause'], metadata=metadata)
                add("event:"+claim["topic"], "event_period", claim["normalized_value"],
                    certainty="source_statement" if certainty == "asserted" else certainty,
                    polarity=polarity,source_id=frame.get("source_id"),statement=claim["clause"],literal=claim["value"])
    for index, source in enumerate(rows):
        if not isinstance(source, dict) or not isinstance(source.get("text"), str): continue
        if source.get("source") not in (None, "scenario"): continue
        raw_metadata = source.get("metadata") if isinstance(source.get("metadata"), dict) else {}
        metadata = {**raw_metadata, "kind": source.get("kind") or raw_metadata.get("kind")}
        for claim in status_claims(source["text"], entities, metadata=metadata, aliases=aliases):
            if claim["predicate"] == "search_completed": continue  # 완료는 세계 설명이 아니라 실행 상태다.
            predicate, value = canonical_status(claim["predicate"])
            add(claim["subject_id"],predicate,value,polarity=claim["polarity"],
                certainty="source_statement" if claim["certainty"] == "asserted" else claim["certainty"],
                source_id=source.get("label") or source.get("card_id") or "source:"+str(index),statement=claim["clause"])
    confirmed = engine_result if isinstance(engine_result, dict) else payload.get("engine_result") or {}
    if confirmed.get("confirmed") is True:
        for row in confirmed.get("public_event_records", []):
            for claim in status_claims(row.get("text", ""), entities, aliases=aliases):
                if claim["certainty"] == "asserted":
                    predicate, value = canonical_status(claim["predicate"])
                    add(claim["subject_id"],predicate,value,polarity=claim["polarity"],certainty="confirmed",
                        source_id=confirmed.get("event_id"),statement=claim["clause"],authority="engine_event")
    for report in reports:
        add(speaker,"received_report",report.get("report_id"),certainty="confirmed",source_id=report.get("report_id"),statement=report["public_text"],authority="received_report")
        for person in report["facts"].get("deaths_confirmed", []):
            add(person,"life_state","dead",certainty="confirmed",source_id=report.get("report_id"),statement=report["public_text"],authority="received_report")
        if report["facts"].get("family_search_completed") is True:
            add("quest:family","search_completed",True,certainty="confirmed",source_id=report.get("report_id"),statement=report["public_text"],authority="received_report")
    reported = any(row.get("status") in {"reported","completed"} for row in requests)
    if reported:
        add("quest:family","search_completed",True,certainty="confirmed",source_id="quest:family",authority="recorded_quest")
    return {"schema":"public_fact_view.v1","speaker_id":speaker,"people":entities,"entity_aliases":aliases,"people_active":active,
            "epistemic_sources": epistemic_source_view(payload, rows),
            "reported_family_search":reported,"atoms":atoms,"confirmed_reports":reports,
            "scope":"event_periods_missing_people_status_and_received_reports_only",
            "global_semantic_accuracy_evaluated":False}


def people_authority(view):
    """요약 allowed_claims는 호환용이며 검사는 반드시 인물별 원자로 한다."""
    by_person = {}
    for person in view["people"]:
        fields = []
        for field in STATUS:
            predicate, value = canonical_status(field)
            values = authoritative_values(view, person, predicate)
            if values and all(x == value for x in values): fields.append(field)
        by_person[person] = sorted(fields)
    allowed = set.intersection(*(set(x) for x in by_person.values())) if by_person else set()
    if any(a["subject_id"] == "quest:family" and a["predicate"] == "search_completed" and a["certainty"] == "confirmed" for a in view["atoms"]): allowed.add("search_completed")
    return {"active":view["people_active"],"subject_aliases":[x for x in view["people"] if not x.startswith("group:")],
            "allowed_claims":sorted(allowed),"unconfirmed_claims":sorted(set(STATUS)-allowed),
            "per_person_allowed_claims":by_person,"reported_family_search":view["reported_family_search"],
            "authority":"canonical_public_fact_atoms_not_global_status_union"}


# ── question_coverage ──
"""독립된 복수 질문의 검색 범위를 보존하는 출력 어댑터입니다.

답이나 카드 ID를 정하지 않습니다. 분명하게 나뉘는 두 질문만 기존 I2/I3
연결을 각각 사용하며, 단일/불명확한 질문은 원래 호출 그대로 둡니다.
"""
from copy import deepcopy
import hashlib
import json
import re


_QUESTION_WORD = r"(?:언제|어디|누구|누가|무엇|뭘|얼마|어떤|몇)"


def question_facets(message):
    """명시적 연결부와 각각의 질문 대상이 있는 두 정보 초점만 분리합니다."""
    text = message.strip().strip("*").strip()
    if len(re.findall(_QUESTION_WORD, text)) < 2:
        return []
    separated = re.sub(r"(" + _QUESTION_WORD + r")(?:이고|고|이며|며)\s*[,，]?\s*", r"\1?\n", text)
    parts = re.split(r"[,，;；\n]|\s+(?:그리고|또한|또)\s+|(?<=[가-힣])고\s+(?=[^?？]{0,60}" + _QUESTION_WORD + r")", separated)
    parts = [part.strip(" .!?？。！") for part in parts if part.strip(" .!?？。！")]
    if len(parts) != 2 or any(not re.search(_QUESTION_WORD, part) for part in parts):
        return []
    # '왜 그래, 어떤 뜻이야' 같은 대화 자체의 반문을 두 세계 사건으로 만들지 않습니다.
    # 주어가 생략된 관계를 임의로 채우는 대신 원래 검색 한 번을 유지합니다.
    prefixes = [re.split(_QUESTION_WORD, part, maxsplit=1)[0].strip() for part in parts]
    if any(len(re.sub(r"\s+", "", prefix)) < 2 for prefix in prefixes):
        return []
    return [part + "?" for part in parts]


def _row_key(row, group):
    meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    value = lambda key: row.get(key, meta.get(key))
    scope = {key: value(key) for key in ("owner", "room", "room_id", "scene", "scene_id", "reveal_after", "req_flag", "visibility")
             if value(key) is not None}
    identity = value("card_id") or value("id") or value("title") or value("path")
    digest = hashlib.sha256(str(row.get("text", "")).encode("utf-8")).hexdigest()
    # 알지 못하는 새 팀 메타데이터도 같아야 중복으로 간주합니다. 같은 ID여도
    # 접근 조건/본문이 다르면 하나로 덮어쓰지 않습니다.
    metadata = {key: value for key, value in meta.items() if key not in {"score", "rank"}}
    return (group, str(identity), json.dumps([scope, metadata], ensure_ascii=False, sort_keys=True), digest), identity, scope, digest


def covered_handoff(get_handoff, message, state, *, npc_name="", history=None, enabled=True):
    """원래 검색 API만 사용합니다. 추가 호출은 복합 질문에서 최대 한 번입니다."""
    facets = question_facets(message) if enabled else []
    if not facets:
        return get_handoff(message, state, npc_name=npc_name, history=history)
    payloads, attempts = [], []
    for index, facet in enumerate(facets):
        attempt = {"facet_index": index, "question": facet, "status": "pending"}
        attempts.append(attempt)
        try:
            payload = get_handoff(facet, deepcopy(state), npc_name=npc_name, history=deepcopy(history))
            if not isinstance(payload, dict):
                raise TypeError("팀 검색 연결의 반환값은 dict여야 합니다.")
            payloads.append(deepcopy(payload))
            attempt.update(status="completed", input_trace=deepcopy(payload.get("input_trace")),
                upstream_handoff=deepcopy(payload.get("upstream_handoff")),
                input_metrics=deepcopy(payload.get("input_metrics")))
        except Exception as error:
            attempt.update(status="error", error={"type": type(error).__name__, "message": str(error)})
            if not payloads:
                raise
            break
    result = deepcopy(payloads[0])
    retrieval = deepcopy(result.get("retrieval") or {})
    provenance = []
    for group in ("rule_results", "scenario_results"):
        joined, positions = [], {}
        for facet_index, payload in enumerate(payloads):
            trace = payload.get("input_trace") or {}
            for rank, row in enumerate((payload.get("retrieval") or {}).get(group, []), 1):
                if not isinstance(row, dict) or not isinstance(row.get("text"), str):
                    continue
                key, identity, scope, digest = _row_key(row, group)
                hit = {"facet_index": facet_index, "rank": rank, "retrieval_query": trace.get("retrieval_query")}
                if key in positions:
                    provenance[positions[key]]["hits"].append(hit)
                    continue
                positions[key] = len(provenance)
                provenance.append({"group": group, "source_id": identity, "scope": scope,
                                   "text_sha256": digest, "hits": [hit]})
                joined.append(deepcopy(row))
        retrieval[group] = joined
    result["retrieval"] = retrieval
    # 원본 I3 객체는 각 facet의 upstream_handoff에 그대로 보존합니다. 표시용
    # retrieved_context도 같은 합집합으로 맞춰 진단과 실제 모델 자료가 어긋나지 않게 합니다.
    if any(isinstance(payload.get("retrieved_context"), dict) for payload in payloads):
        context = deepcopy(result.get("retrieved_context") or {})
        for original, normalized in (("rules", "rule_results"), ("scenarios", "scenario_results")):
            context[original] = [{**deepcopy(row.get("metadata") or {}),
                **{key: deepcopy(row[key]) for key in ("source", "text", "score", "card_id", "title", "page") if key in row}}
                for row in retrieval[normalized]]
        result["retrieved_context"] = context
    metrics = {}
    for key in ("search_seconds", "handoff_seconds", "total_seconds"):
        values = [(payload.get("input_metrics") or {}).get(key) for payload in payloads]
        metrics[key] = sum(values) if len(payloads) == len(attempts) and values and all(type(value) in (int, float) for value in values) else None
    coverage = {"schema": "query_coverage.v1", "original_player_input": message,
        "method": "two_explicit_question_facets", "call_count": len(attempts),
        "successful_calls": len(payloads), "extra_calls": len(attempts) - 1,
        "facets": attempts, "source_provenance": provenance, "input_metrics": metrics,
        "semantic_coverage_evaluated": False}
    result["player_input"] = message
    trace = deepcopy(result.get("input_trace") or {})
    trace["original_player_input"] = message
    trace["query_coverage"] = deepcopy(coverage)
    result["input_trace"] = trace
    result["query_coverage"] = coverage
    result["input_metrics"] = metrics
    return result


# ── answer_facts ──
"""단일 공개 사실 보기와 응답 주장을 비교하는 제한된 보호 계약.

출처 정규화는 public_facts 한 곳에서 수행한다. 문맥·검사·안전 대체는 같은
원자를 사용하며, 전체 자연어 의미 정확도나 근거의 진실 자체를 보장하지 않는다.
"""
from copy import deepcopy
import re
_SPAN = SPAN; _TOPIC = TOPIC; _STATUS = STATUS; _UNKNOWN = UNKNOWN; _clauses = clauses; _period_key = period_key

_WHEN = re.compile(r"언제|몇\s*(?:년|개월|달|주|일)|시점|기간|얼마나\s*(?:됐|되었|지났)")
_RELATION = re.compile(r"같은\s*날|동시에|한날|함께\s*사라|같이\s*사라")
_MEMORY_LOSS = re.compile(r"기억.{0,12}(?:안\s*나|못|나지\s*않|없)|잊(?:었|어버|고\s*말)")
_REPORT_DENIAL = re.compile(
    r"(?:들은|들어\s*본|들어본|전달\s*받은|전달받은|보고\s*받은|보고받은).{0,8}적.{0,6}없|"
    r"(?:듣지|들어\s*보지|전달\s*받지|보고\s*받지).{0,5}(?:못|않)|"
    r"(?:처음|처음으로)\s*(?:듣|들은|들어)|(?:못|안)\s*(?:들었|들어)|"
    r"(?:전해|전달|보고).{0,12}(?:바|적|일).{0,8}없|"
    r"(?:소식|사망|생사|행방|그런\s*(?:소리|말)|그\s*사실).{0,18}(?:모르|모릅|알지\s*못|알\s*수\s*없)")


def _uncertain_claim(clause, match):
    after = clause[match.end():]
    before = clause[max(0, match.start()-20):match.start()]
    return bool(re.search(r"는지|인지|였는지|었는지|일지|을지", after) and _UNKNOWN.search(after)
        or re.search(r"(?:가능성|말|증거).{0,12}(?:확인되지|없|모르|알\s*수\s*없)", after)
        or re.search(r"(?:확인|확실|단정).{0,10}(?:없|않|못|어렵)", after)
        or re.search(r"(?:혹시|만약).{0,12}$", before)
        or re.search(r"^(?:으면|다면|는다면|기를|길\s*바라|을\s*수도|을지도)", after))


def _report_denial_targets_receipt(clause, denial, report):
    names = report['facts'].get('deaths_confirmed') or []
    target = (_TOPIC['missing'] + r"|사망|생사|두\s*분|그분|"
              r"그(?:런)?\s*(?:말|소리|소식|보고|사실|이야기)|전해|보고|알려")
    if re.search(target, clause) or any(name in clause for name in names): return True
    prefix = re.sub(r"저는|나는|제가|내가|저도|나도|아니요|아뇨|네|아직|전혀|정말|솔직히|[\s,…]", '', clause[:denial.start()])
    return report['question_relevant'] and not prefix


def answer_contract(payload, meaning, disclosures=None):
    question = str(payload.get('player_input') or '')
    temporal = (meaning or {}).get('temporal_facts') or {}
    view = deepcopy((meaning or {}).get('canonical_facts'))
    if not isinstance(view, dict) or view.get('schema') != 'public_fact_view.v1':
        view = build_public_fact_view(payload, temporal=temporal)
    requested = set()
    if _WHEN.search(question):
        if re.search(r'우물|마르|말랐|물.*끊', question): requested.add('water')
        if re.search(r'실종|사라|가족|남편|따님|딸|목격', question): requested.add('missing')
    periods, seen = [], set()
    for atom in view['atoms']:
        topic = atom['subject_id'].removeprefix('event:')
        if (atom['predicate'] != 'event_period' or topic not in requested or atom['polarity'] != 'affirmed'
                or atom['certainty'] not in {'confirmed','source_statement'}): continue
        key = (topic, tuple(atom['value']))
        if key in seen: continue
        periods.append({'topic':topic,'value':atom['literal'],'normalized_value':atom['value'],
            'source_id':atom['source_ref']['id'],'statement':atom['statement'],'fact_id':atom['fact_id']})
        seen.add(key)
    relation_unknown = bool(not temporal.get('explicit_event_relations')
        and (temporal.get('not_established_by_provided_sources') or {}).get('simultaneous_events'))
    quotes = []
    for row in disclosures if disclosures is not None else payload.get('disclosure_obligations', []):
        if row.get('status', 'pending') != 'pending': continue
        for value in re.findall(r'[“"]([^“”"]{8,})[”"]', row.get('public_text','')):
            quotes.append({'disclosure_id':row.get('id'),'text':value})
    profile = payload.get('speaker_profile') or {}
    known = [str(x) for x in (profile.get('knowledge') or {}).get('direct', [])]
    offer = payload.get('confirmed_offer')
    offer = offer if isinstance(offer, dict) else {}
    return {'schema':'protected_answer_facts.v3','required_periods':periods,'required_public_quotes':quotes,
      'protected_event_topics':sorted(requested),
      'unestablished_simultaneity':relation_unknown,
      'unestablished_simultaneity_question':bool(_RELATION.search(question) and relation_unknown),
      'missing_people_status':people_authority(view),'confirmed_report_receipts':view['confirmed_reports'],
      'question_mentions_missing_people':bool(re.search(_TOPIC['missing'],question)),
      'speaker_perspective':{'name':profile.get('name') or payload.get('npc_name') or '',
        'directly_known_topics':[x for x in known if re.search(r'가사|노래|이야기|기억',x)],'failure_is_not_knowledge_loss':True},
      'canonical_facts':view,'scope':'bounded_canonical_event_period_people_state_report_receipt_and_npc_role',
      'epistemic_sources':deepcopy(view.get('epistemic_sources') or {}),
      'request_roles':deepcopy((meaning or {}).get('request_roles') or {}),
      'request_purpose':str(offer.get('purpose') or ''),
      'global_semantic_accuracy_evaluated':False}


def inspect_answer(blocks, contract):
    body = '\n'.join(row.get('text','') for row in blocks)
    flattened, issues = compact(body), []
    people = contract.get('missing_people_status') or {}
    view = contract.get('canonical_facts') or {'atoms':[],'people':[]}
    topics = set(contract.get('protected_event_topics', [])) | {x['topic'] for x in contract.get('required_periods', [])}
    fallback_topic = next(iter(topics)) if len(topics)==1 else None
    observed = period_claims(body, aliases=people.get('subject_aliases', []), fallback_topic=fallback_topic)
    for fact in contract.get('required_periods', []):
        candidates = [row for row in observed if _period_key(row['value'])==_period_key(fact['value'])]
        if not any(row['topic']==fact['topic'] and row['polarity']=='affirmed' and row['certainty']=='asserted' for row in candidates):
            issues.append({'code':'event_period_mismatch' if candidates else 'missing_source_period',
               'message':'질문한 사건·대상·기간의 긍정 사실을 같은 묶음으로 유지해야 합니다.',
               'required_value':fact['value'],'topic':fact['topic'],'source_id':fact.get('source_id')})
    # 필수 사실의 존재는 다른 문장에 추가한 모순을 허가하지 않는다.
    for claim in observed:
        if claim['topic'] not in topics: continue
        allowed = [a['value'] for a in view['atoms'] if a['subject_id']=='event:'+str(claim['topic'])
                   and a['predicate']=='event_period' and a['polarity']=='affirmed'
                   and a['certainty'] in {'confirmed','source_statement'}]
        value = claim['normalized_value']
        if claim['certainty']=='asserted' and (claim['polarity']!='affirmed' or not any(tuple(a)==tuple(value) for a in allowed)):
            issues.append({'code':'contradictory_event_period','message':'제공된 사건 시점을 부정하거나 상충 시점을 덧붙이지 마세요.',
                           'topic':claim['topic'],'clause':claim['clause']})
    for quote in contract.get('required_public_quotes', []):
        if compact(quote['text']) not in flattened:
            issues.append({'code':'missing_public_quote','message':'노래·인용 단서는 공개된 원문 본문을 보존해야 합니다.',
                           'disclosure_id':quote['disclosure_id'],'required_quote':quote['text']})
    unquoted = body
    for quote in contract.get('required_public_quotes', []): unquoted=unquoted.replace(quote['text'],' ')
    relation_seen=False
    for clause in _clauses(unquoted, people.get('subject_aliases', [])):
        if contract.get('unestablished_simultaneity'):
            for hit in _RELATION.finditer(clause):
                relation_seen=True
                if not _uncertain_claim(clause,hit):
                    issues.append({'code':'unestablished_event_relation','message':'동시성의 미정값을 확정하지 마세요.','clause':clause})
    if people.get('active'):
        for claim in status_claims(unquoted,view.get('people', []),question_relevant=contract.get('question_mentions_missing_people',False),aliases=view.get('entity_aliases')):
            if claim['certainty'] in {'hypothetical','unknown'}: continue
            predicate,value=canonical_status(claim['predicate'])
            values=authoritative_values(view,claim['subject_id'],predicate)
            if claim['polarity']=='negated' and predicate=='life_state': value='dead' if value=='alive' else 'alive'
            supported=bool(values) and all(x==value for x in values)
            if claim['certainty']=='hearsay':
                supported=supported or any(a['subject_id']==claim['subject_id'] and a['predicate']==predicate
                    and a['value']==value and a['certainty']=='hearsay' for a in view['atoms'])
            if not supported:
                issues.append({'code':'unconfirmed_missing_person_status','field':claim['predicate'],
                   'subject_id':claim['subject_id'],'message':'이 인물·상태·확실성에 대한 공개 근거가 없습니다.','clause':claim['clause']})
    if contract.get('unestablished_simultaneity_question') and not relation_seen:
        issues.append({'code':'unestablished_event_relation','message':'질문한 동시성의 미정 관계를 구분해 답해야 합니다.'})
    perspective=contract.get('speaker_perspective') or {}
    memory_scope=bool(contract.get('required_periods') or contract.get('unestablished_simultaneity_question'))
    memory_scope|=any(any(term in unquoted for term in re.findall(r'가사|노래|이야기',topic)) for topic in perspective.get('directly_known_topics', []))
    if memory_scope and _MEMORY_LOSS.search(unquoted_text(unquoted)):
        issues.append({'code':'invented_memory_loss','message':'미정 날짜나 행동 실패를 화자가 아는 지식의 상실로 바꾸지 마세요.'})
    for block in blocks:
        if block.get('kind') not in (None,'speech'): continue
        direct=unquoted_text(block.get('text',''))
        name=block.get('speaker') or perspective.get('name')
        if name and re.search(re.escape(name)+r'(?:은|는|이|가)\s',direct):
            issues.append({'code':'npc_self_third_person','message':'NPC 자기 설명은 직접 대사와 GM 서술을 구분해야 합니다.'})
        if re.search(r'플레이어|사용자|유저|\bNPC\b',direct,re.I):
            issues.append({'code':'internal_role_in_npc_speech','message':'NPC 대사에서 내부 역할 이름을 노출하지 마세요.'})
        for report in contract.get('confirmed_report_receipts', []):
            for clause in _clauses(direct,people.get('subject_aliases', [])):
                denial=_REPORT_DENIAL.search(clause)
                if denial and _report_denial_targets_receipt(clause,denial,report):
                    issues.append({'code':'confirmed_report_knowledge_denial','report_id':report['report_id'],
                       'message':'이 화자가 전달받은 확정 보고를 미청취·미인지로 되돌리지 마세요.','clause':clause})
    issues.extend(inspect_epistemic_upgrade(blocks, contract.get('epistemic_sources')))
    issues.extend(inspect_source_bound_events(blocks, contract))
    return {'status':'rejected' if issues else 'passed','issues':issues,'observed_period_bindings':observed,
        'epistemic_validation_scope':(contract.get('epistemic_sources') or {}).get('scope'),
        'protected_fields_checked':len(contract.get('required_periods', []))+len(contract.get('required_public_quotes', []))
           +int(bool(contract.get('unestablished_simultaneity')))+int(bool(people.get('active')))
           +int(bool(perspective.get('name')))+len(contract.get('confirmed_report_receipts', [])),
        'contract':deepcopy(contract),'global_semantic_accuracy_evaluated':False}


def fact_only_text(contract):
    lines=[]
    for report in contract.get('confirmed_report_receipts', []):
        if not report['question_relevant']: continue
        names=report['facts'].get('deaths_confirmed') or []
        if names: lines.append('·'.join(names)+'의 사망 소식은 전해 들었습니다.')
        elif report['facts'].get('family_search_completed') is True: lines.append('가족 수색 결과는 전해 들었습니다.')
    for fact in contract.get('required_periods', []):
        line=('우물물이 끊긴 시점은 ' if fact['topic']=='water' else '실종자들이 마지막으로 목격된 시점은 ')+fact['value']+'입니다.'
        if line not in lines: lines.append(line)
    if contract.get('unestablished_simultaneity_question'):
        lines.append('각각 정확히 언제 사라졌는지, 같은 날이었는지는 확인되지 않았습니다.')
    if contract.get('protected_event_topics') and not contract.get('required_periods') and not lines:
        lines.append('현재 제공된 자료만으로는 그 시점을 확정할 수 없습니다.')
    people=contract.get('missing_people_status') or {}
    if people.get('active') and contract.get('question_mentions_missing_people') and not lines:
        state=people.get('per_person_allowed_claims',{})
        named=[(name,fields) for name,fields in state.items() if not name.startswith('group:')]
        if named and any('alive' in fields or 'dead' in fields for name,fields in named):
            for name,fields in named:
                lines.append(name+('의 사망은 확인됐습니다.' if 'dead' in fields else '의 생존은 확인됐습니다.' if 'alive' in fields else '의 생사는 아직 확인되지 않았습니다.'))
        else: lines.append('그분들의 생사와 현재 행방은 아직 확인되지 않았습니다.')
    return ' '.join(lines) or None
