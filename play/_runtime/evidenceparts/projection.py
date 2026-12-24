"""시나리오 카드의 공개 범위를 계산해 모델에 넘길 자료로 투영하고 그 진단을 남긴다."""
from copy import copy, deepcopy
import hashlib
import json
import math
import re
from copy import deepcopy
from evidenceparts.observations import (
    _CURRENT_VIEW_TITLES, _EngineScenarioState, _canonical_scenario_content, _observation_sha,
    _room_entry_public_text_supported, _scenario_disclosure_content, choice_say_definitions,
    scenario_disclosure_state,
)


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


# 원래 모듈이 밑줄 이름까지 그대로 다시 내보내도록
__all__ = [name for name in dir() if not name.startswith("__")]
