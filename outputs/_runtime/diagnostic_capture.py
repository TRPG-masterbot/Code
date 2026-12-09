"""한 번의 복사로 입력 해석·실행·근거 전달을 비교할 공개 진단을 만듭니다.

원본 상태는 수정하지 않습니다. 기록이 없는 값은 추측하지 않으며, 문자열
일치나 필수 출력 슬롯의 충족을 답변의 사실 정확도 점수로 바꾸지 않습니다.
"""
from copy import deepcopy
import hashlib

from diagnostics_live import public_diagnostics


def public_snapshot(session):
    """위치·실제 주변 인물·가방·장착·사용 횟수·공개 의뢰를 실행 전에 복사합니다."""
    engine = session.engine
    state = session.rag_state()
    result = {key: deepcopy(state.get(key)) for key in
              ("scene", "cls", "current_room", "room", "minutes", "inventory", "gold_cp", "money", "hero", "combat")}
    result["minutes"] = getattr(engine.s, "minutes", state.get("minutes"))
    result["place"] = deepcopy(session.current_place())
    result["people_present"] = deepcopy(session.visible_people())
    result["active_npc"] = session.npc
    setup = engine.s.vars.get("setup", {})
    result["equipped_items"] = deepcopy(setup.get("equipped_items", {}))
    result["item_uses"] = deepcopy(engine.s.vars.get("item_uses", {}))
    if "healers_kit_uses" in engine.s.vars:
        result["item_uses"]["healers_kit"] = engine.s.vars["healers_kit_uses"]
    # 보유와 점등은 다른 사실입니다. 원본에 점등 상태가 없으면 미구현으로 남깁니다.
    result["light_state"] = {"status": "unsupported", "active_source": None}
    if isinstance(engine.s.vars.get("active_light"), (str, dict)):
        result["light_state"] = {"status": "recorded", "active_source": deepcopy(engine.s.vars["active_light"])}
    result["quests"] = deepcopy(session.quest_journal())
    result["requests"] = deepcopy(session.request_view())
    result["known_locations"] = [{"id": row.get("id"), "name": row.get("name"),
        "reachable": row.get("reachable"), "current": row.get("current"),
        "can_travel": bool(row["reachable"] and not row["current"]) if
            isinstance(row.get("reachable"), bool) and isinstance(row.get("current"), bool) else None,
        "npcs": deepcopy(row.get("npcs", []))}
        for row in session.map_locations()]
    result["pending"] = deepcopy(session.pending)
    result["action_plan"] = deepcopy(getattr(session, "action_plan", None))
    result["ended"] = bool(engine.s.ended)
    return public_diagnostics(result)


def _refs(rows):
    result = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        metadata = row.get("metadata") or {}
        text = row.get("text", "")
        result.append({"card_id": row.get("card_id", metadata.get("card_id")),
                       "source": row.get("source", metadata.get("source")),
                       "title": row.get("title", metadata.get("title")),
                       "text_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest() if isinstance(text, str) else None})
    return result


def enrich_turn(session, record, payload=None, route=None, event=None, result=None):
    """생성·검색·실행을 별도 필드로 기록합니다. 실패도 게임 진행을 막지 않습니다."""
    payload, route, event, result = [value if isinstance(value, dict) else {}
                                    for value in (payload, route, event, result)]
    before = event.get("state_before") or event.get("before") or route.get("input_before")
    engine_record = record.setdefault("engine", {})
    engine_record["before"] = deepcopy(before) if isinstance(before, dict) else None
    engine_record["after"] = public_snapshot(session)
    record["interpretation"] = public_diagnostics({key: deepcopy(value) for key, value in route.items()
        if key not in {"_turn_started", "input_before"}})
    plan = getattr(session, "action_plan", None)
    record["progress"] = public_diagnostics({
        "planned": deepcopy(plan), "pending": deepcopy(session.pending),
        "executed_action_ids": deepcopy(engine_record.get("executed_action_ids", [])),
        "disclosure_obligations": deepcopy(payload.get("disclosure_obligations", [])),
        "disclosure_state": deepcopy(getattr(session, "disclosure_state", None)),
        "engine_completed": bool(event.get("confirmed")),
        "dialogue_completed": record.get("status") == "completed",
        "semantic_accuracy_evaluated": False})
    flow = result.get("source_flow")
    if not isinstance(flow, dict):
        stages = record.get("stage_metrics", [])
        flow = {"retrieved": _refs(record.get("sources_public")),
                "passed_by_stage": [{"stage": row.get("stage"), "sources": _refs(row.get("provided_sources"))}
                                    for row in stages if isinstance(row, dict)],
                "must_disclose": deepcopy(payload.get("disclosure_obligations", [])),
                "displayed_disclosures": None, "omitted_disclosure_ids": None,
                "semantic_verified": False}
    record["source_flow"] = public_diagnostics(flow)
    record["fact_contract"] = public_diagnostics(result.get("meaning_contract"))
    handoff = payload.get("input_handoff", payload)
    trace = handoff.get("input_trace", {}) if isinstance(handoff, dict) else {}
    trace = trace if isinstance(trace, dict) else {}
    coverage = handoff.get("query_coverage") if isinstance(handoff, dict) else None
    record["query_coverage"] = public_diagnostics(coverage or trace.get("query_coverage"))
    record["available_actions"] = [{"id": choice.id, "label": choice.label}
                                   for choice in session.choices()]
    # 효과 생성과 브라우저 표시 여부는 다릅니다. 후자는 클라이언트 진단으로 확인합니다.
    record["ui_evidence"] = {"server_revision": session.revision,
        "browser_confirmation": "see_browser_diagnostics", "viewport": None}
    return record
