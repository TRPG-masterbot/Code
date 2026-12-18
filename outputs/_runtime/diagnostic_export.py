# 출력 — 배준호 · 마지막 수정: 2026-12-14 18:09 (한국시간)
"""요청 진행 상태와 대화·행동 진단을 수집하고 내보냅니다."""


# ── diagnostics_live ──
"""진행 중 요청을 게임 잠금과 분리해 기록하고 마지막 확정 사본을 보관합니다.

원본 세션·게임 상태를 읽거나 잠그지 않습니다. 호출자가 capture로 넘긴 공개
사본만 보관하며, 모든 반환값은 내부 기록과 분리된 사본입니다.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from datetime import datetime, timezone
import math
import re
from threading import RLock
import time
from uuid import uuid4
from state_projection import current_equipped_items


_CURRENT = ContextVar("trpg_live_request_diagnostics", default=None)
_PRIVATE_KEY = re.compile(
    r"(?i)(?:authorization|cookie|password|secret|credential|api[_-]?key|"
    r"access[_-]?token|refresh[_-]?token|session[_-]?(?:id|token)|"
    r"^token$|(?:base[_-]?)?url$|endpoint|(?:^|_)path$|^host$)")
_LOCATION = re.compile(
    r"(?i)(?:\b(?:https?|wss?|ftp)://[^\s\"'<>]+|"
    r"[a-z]:[\\/][^\s\"'<>]+|\\\\[^\s\"'<>]+|"
    r"/(?:content|home|users|tmp|var)/[^\s\"'<>]+)")
_AUTH_TEXT = re.compile(r"(?i)(?:\bbearer\s+[^\s,;]+|"
                        r"\b(?:api[_-]?key|access[_-]?token|authorization|password|secret)\s*[:=]\s*[^\s,;]+)")


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _public(value, session=None, depth=0):
    """호출자가 전달한 진단 필드에서 인증값·주소·경로만 제거합니다."""
    if depth > 24:
        return "[depth_limit]"
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, str):
        result = _AUTH_TEXT.sub("[private]", _LOCATION.sub("[location]", value))
        if isinstance(session, str) and session:
            result = result.replace(session, "[session]")
        return result
    if isinstance(value, (int, float)):
        return value if math.isfinite(value) else None
    if isinstance(value, BaseException):
        return {"code": type(value).__name__, "message": _public(str(value), session, depth + 1)}
    if isinstance(value, dict):
        return {key: _public(item, session, depth + 1) for key, item in value.items()
                if isinstance(key, str) and not _PRIVATE_KEY.search(key)}
    if isinstance(value, (list, tuple)):
        return [_public(item, session, depth + 1) for item in value]
    return None


class RequestDiagnostics:
    """세션별 큐·현재 단계·완료 기록을 짧은 자체 잠금으로 관리합니다."""

    def __init__(self, max_requests=128, max_events=96):
        self.max_requests = max(1, int(max_requests))
        self.max_events = max(2, int(max_events))
        self._lock = RLock()
        self._sessions = {}
        self._requests = {}

    def _session(self, session):
        return self._sessions.setdefault(session, {"requests": [], "cache": None,
                                                   "dropped_count": 0})

    def _event(self, record, stage, details=None):
        event = {"stage": stage, "status": record["status"], "at": _now(),
                 "elapsed_seconds": round(record.get("_ended", time.monotonic()) - record["_started"], 6),
                 "details": details or {}}
        record["stage"] = stage
        record["updated_at"] = event["at"]
        record["_stage_started"] = time.monotonic()
        record["timeline"].append(event)
        if len(record["timeline"]) > self.max_events:
            # 접수 시각은 남겨 두고 오래된 중간 단계부터 줄입니다.
            del record["timeline"][1]
            record["dropped_events"] += 1

    def register(self, session, kind, input_text=None):
        if session is None:
            return None
        clean_kind = _public(str(kind), session)
        clean_input = _public(input_text, session) if isinstance(input_text, str) else None
        request_id = "rq_" + uuid4().hex
        with self._lock:
            state = self._session(session)
            while len(state["requests"]) >= self.max_requests:
                old = next((item for item in state["requests"] if item["_finished"]),
                           state["requests"][0])
                state["requests"].remove(old)
                self._requests.pop(old["request_id"], None)
                state["dropped_count"] += 1
            record = {"request_id": request_id, "kind": clean_kind,
                      "input_text": clean_input, "status": "queued", "stage": "queued",
                      "registered_at": _now(), "finished_at": None, "error": None,
                      "timeline": [], "dropped_events": 0,
                      "_started": time.monotonic(), "_finished": False}
            self._event(record, "queued")
            state["requests"].append(record)
            self._requests[request_id] = (session, record)
        return request_id

    def claim(self, session, kind):
        """동일 종류의 대기 요청 중 가장 먼저 등록된 요청을 가져옵니다."""
        if session is None:
            return None
        clean_kind = _public(str(kind), session)
        with self._lock:
            state = self._session(session)
            record = next((row for row in state["requests"]
                           if row["kind"] == clean_kind and row["status"] == "queued"), None)
            if record is None:
                request_id = self.register(session, kind)
                record = self._requests[request_id][1]
            record["status"] = "running"
            self._event(record, "claimed")
            return record["request_id"]

    @contextmanager
    def bind(self, request_id):
        token = _CURRENT.set((self, request_id))
        try:
            yield request_id
        finally:
            _CURRENT.reset(token)

    def stage(self, request_id, stage, **details):
        if request_id is None:
            return False
        with self._lock:
            entry = self._requests.get(request_id)
            if entry is None or entry[1]["_finished"]:
                return False
            session, record = entry
        # 중첩 메타데이터 복사·정리는 자체 잠금 밖에서 합니다.
        clean_stage = _public(str(stage), session)
        clean_details = _public(details, session)
        with self._lock:
            if self._requests.get(request_id) is not entry or record["_finished"]:
                return False
            self._event(record, clean_stage, clean_details)
        return True

    def finish(self, request_id, status="completed", error=None):
        if request_id is None:
            return False
        with self._lock:
            entry = self._requests.get(request_id)
            if entry is None or entry[1]["_finished"]:
                return False
            session, record = entry
        clean_error = _public(error, session)
        clean_status = _public(str(status), session)
        with self._lock:
            if self._requests.get(request_id) is not entry or record["_finished"]:
                return False
            record["status"] = clean_status
            record["error"] = clean_error
            record["finished_at"] = _now()
            record["_finished"] = True
            record["_ended"] = time.monotonic()
            self._event(record, clean_status, {"error": clean_error} if clean_error else {})
        return True

    def capture(self, session, messages, turn_records, session_meta, current_state):
        """호출 시점에 이미 확보한 공개 상태를 불변 사본으로 교체합니다."""
        if session is None:
            return False
        data = _public(deepcopy({"messages": messages, "turn_records": turn_records,
                                 "session_meta": session_meta, "current_state": current_state}), session)
        data["captured_at"] = _now()
        data["_captured_monotonic"] = time.monotonic()
        with self._lock:
            self._session(session)["cache"] = data
        return True

    def snapshot(self, session):
        """게임 잠금 없이 마지막 확정 사본과 현재 요청 단계의 사본을 줍니다."""
        with self._lock:
            state = self._sessions.get(session) if session is not None else None
            cached = state["cache"] if state else None
            requests = []
            for row in state["requests"] if state else []:
                # 이벤트·details는 생성 뒤 변경하지 않으므로 참조 목록만 짧게 복사합니다.
                item = {key: value for key, value in row.items() if not key.startswith("_")}
                item["timeline"] = list(row["timeline"])
                item["pending"] = not row["_finished"]
                item["elapsed_seconds"] = round((row.get("_ended", time.monotonic())
                                                  - row["_started"]), 6)
                item["stage_elapsed_seconds"] = round(max(0.0, row.get("_ended", time.monotonic())
                                                          - row["_stage_started"]), 6)
                requests.append(item)
            dropped = state["dropped_count"] if state else 0
        result = deepcopy(cached) if cached else {"messages": [], "turn_records": [],
                                                 "session_meta": {}, "current_state": {},
                                                 "captured_at": None}
        captured = result.pop("_captured_monotonic", None)
        result.update(cache_available=cached is not None,
                      cache_age_seconds=round(time.monotonic() - captured, 6) if captured is not None else None,
                      live_requests=deepcopy(requests), dropped_count=dropped,
                      history_count=len(requests), snapshot_at=_now())
        return result

    def close(self, session):
        """접속을 닫으면 해당 사용자의 사본·요청 기록만 비웁니다."""
        with self._lock:
            state = self._sessions.pop(session, None)
            if state:
                for request in state["requests"]:
                    self._requests.pop(request["request_id"], None)

    def progress(self, session):
        """화면의 짧은 진행 표시용이며 확정 대화·상태를 복사하지 않습니다."""
        with self._lock:
            state = self._sessions.get(session) if session is not None else None
            active = [row for row in state["requests"] if not row["_finished"]] if state else []
            if not active:
                return {"request_id": None, "kind": None, "status": "idle", "stage": "idle",
                        "elapsed_seconds": 0.0, "stage_elapsed_seconds": 0.0,
                        "registered_at": None, "updated_at": None, "pending_count": 0}
            row = active[-1]
            now = time.monotonic()
            return {"request_id": row["request_id"], "kind": row["kind"], "status": row["status"],
                    "stage": row["stage"], "elapsed_seconds": round(now - row["_started"], 6),
                    "stage_elapsed_seconds": round(now - row["_stage_started"], 6),
                    "registered_at": row["registered_at"], "updated_at": row["updated_at"],
                    "pending_count": len(active)}


def current_stage(stage, **details):
    """현재 요청에 묶인 계측에만 전달합니다. 요청 밖 호출은 안전한 무동작입니다."""
    current = _CURRENT.get()
    return current[0].stage(current[1], stage, **details) if current is not None else False


def current_request_id():
    current = _CURRENT.get()
    return current[1] if current is not None else None


def public_diagnostics(value):
    """직접 내보내는 실행 메타데이터에서도 인증값·주소·경로를 제거합니다."""
    return _public(value)


# ── diagnostic_capture ──
"""한 번의 복사로 입력 해석·실행·근거 전달을 비교할 공개 진단을 만듭니다.

원본 상태는 수정하지 않습니다. 기록이 없는 값은 추측하지 않으며, 문자열
일치나 필수 출력 슬롯의 충족을 답변의 사실 정확도 점수로 바꾸지 않습니다.
"""
from copy import deepcopy
import hashlib

# 같은 모듈에 정의된 함수를 사용합니다.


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
    result["equipped_items"] = current_equipped_items(engine)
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
    record["fact_contract"] = public_diagnostics(result.get("meaning_contract"))
    handoff = payload.get("input_handoff", payload)
    from evidence import scenario_projection_diagnostics
    projection = scenario_projection_diagnostics(handoff)
    if projection is not None:
        flow = {**flow, "scenario_projection": projection}
    record["source_flow"] = public_diagnostics(flow)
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


# ── diagnostic_export ──
"""공개 대화와 측정된 턴 진단을 사람용 보고서·단일 JSON으로 복사합니다.

저장된 입력을 변경하지 않습니다. 환경·인증 정보, 내부 상태 사전, GM 자료나
임의의 중첩 객체는 내보내지 않고 정해진 공개 필드만 사용합니다.
"""
from collections import Counter
from copy import deepcopy
import hashlib
import json
import math
import re

# 같은 모듈에 정의된 함수를 사용합니다.


SCHEMA = "output_diagnostics.v1"
COPY_SCHEMA = "output_diagnostics.v2"
_TIMINGS = ("search_seconds", "handoff_seconds", "input_seconds", "input_pipeline_seconds", "classification_seconds",
            "scope_seconds", "mapper_seconds", "modelgen_seconds", "generation_seconds",
            "repair_seconds", "meaning_review_seconds", "followup_seconds", "followup_wall_seconds", "total_seconds")
_OPTIONS = ("temperature", "top_p", "top_k", "seed", "num_ctx", "num_predict", "max_new_tokens",
            "repeat_penalty", "repetition_penalty", "presence_penalty", "frequency_penalty",
            "sample", "do_sample", "think", "thinking", "structured_response")
_PATH = re.compile(r"(?i)(?:[a-z]:[\\/][^\s\"'<>]+|/(?:content|home|users|tmp|var)/[^\s\"'<>]+)")


def _dict(value):
    return value if isinstance(value, dict) else {}


def _string(value):
    return value if isinstance(value, str) else None


def _number(value, integer=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        return None
    return value if not integer or isinstance(value, int) else None


def _scalars(value, keys):
    result = {}
    for key in keys:
        item = _dict(value).get(key)
        if item is None or isinstance(item, (str, bool)):
            result[key] = item
        elif isinstance(item, (int, float)) and math.isfinite(item):
            result[key] = item
        else:
            result[key] = None
    return result


def _numeric_map(value):
    """수량·사용 자원 등 공개 숫자 사전만 복사합니다."""
    if not isinstance(value, dict):
        return None
    result = {}
    for key, item in value.items():
        if not isinstance(key, str):
            continue
        if isinstance(item, (int, float)) and not isinstance(item, bool) and math.isfinite(item):
            result[key] = item
        elif isinstance(item, bool):
            result[key] = item
        elif isinstance(item, dict):
            nested = _numeric_map(item)
            if nested:
                result[key] = nested
    return result


def _strings(value):
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else None


def _rows(value):
    return value if isinstance(value, list) else []


def _blocks(value):
    if not isinstance(value, list):
        return None
    return [_scalars(row, ("kind", "speaker_id", "speaker", "text")) for row in value
            if isinstance(row, dict) and isinstance(row.get("text"), str)]


def _inventory(value):
    if isinstance(value, dict):
        return _numeric_map(value)
    if isinstance(value, list):
        return [_scalars(row, ("item_id", "item_name", "name", "quantity")) for row in value if isinstance(row, dict)]
    return None


def _state(value):
    if not isinstance(value, dict):
        return None
    result = _scalars(value, ("scene", "cls", "current_room", "room", "room_name", "minutes", "gold_cp", "money"))
    result["inventory"] = _inventory(value.get("inventory"))
    for key in ("place", "people_present", "active_npc", "equipped_items", "item_uses", "light_state",
                "quests", "requests", "known_locations", "pending", "action_plan", "ended"):
        result[key] = public_diagnostics(value.get(key))
    hero = value.get("hero")
    if isinstance(hero, dict):
        result["hero"] = _scalars(hero, ("id", "name", "hp", "max_hp", "ac", "level", "proficiency_bonus"))
        result["hero"].update(conditions=_strings(hero.get("conditions")),
                              abilities=_numeric_map(hero.get("abilities")),
                              resources=_numeric_map(hero.get("resources")),
                              hit_dice=_numeric_map(hero.get("hit_dice")))
    else:
        result["hero"] = None
    result["combat"] = _scalars(value["combat"], ("encounter", "round")) if isinstance(value.get("combat"), dict) else None
    if result["combat"] is not None:
        result["combat"]["turn"] = _numeric_map(value["combat"].get("turn"))
    return result


def _error(value):
    def message(text):
        return _PATH.sub("[local_path]", text) if isinstance(text, str) else None
    if isinstance(value, str):
        return {"type": None, "code": None, "stage": None, "message": message(value)}
    if isinstance(value, dict):
        result = _scalars(value, ("type", "code", "stage", "message"))
        result["message"] = message(result["message"])
        # 본문 거절의 실제 이유를 일반 오류 이름과 함께 남깁니다.
        for key in ("validation", "guard_report", "validation_attempts", "cause", "attempts"):
            if isinstance(value.get(key), (dict, list, str)):
                result[key] = public_diagnostics(value[key])
        return result
    return None


def _guard(value):
    if not isinstance(value, dict):
        return None
    result = _scalars(value, ("status", "scope", "valid", "repaired", "reason"))
    result["protected_fact_fallback"] = (value["protected_fact_fallback"]
        if type(value.get("protected_fact_fallback")) is bool else None)
    result["protected_fact_validation"] = (public_diagnostics(value["protected_fact_validation"])
        if isinstance(value.get("protected_fact_validation"), dict) else None)
    for key in ("issues", "hard_issues"):
        rows = value.get(key)
        result[key] = [public_diagnostics(row) for row in rows if isinstance(row, dict)] if isinstance(rows, list) else None
    for key in ("errors", "warnings"):
        result[key] = [public_diagnostics(row) if isinstance(row, dict) else row
                       for row in value[key] if isinstance(row, (dict, str))] if isinstance(value.get(key), list) else None
    return result


def _sources(record):
    rows = record.get("sources_public")
    if rows is None:
        context = _dict(record.get("provided_context"))
        retrieval = _dict(context.get("retrieval"))
        original = _dict(context.get("retrieved_context"))
        if retrieval:
            rows = [*_rows(retrieval.get("rule_results")), *_rows(retrieval.get("scenario_results"))]
        elif original:
            rows = [*_rows(original.get("rules")), *_rows(original.get("scenarios"))]
    if not isinstance(rows, list):
        return None
    result = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        metadata = _dict(row.get("metadata"))
        keys = ("source", "card_id", "title", "page", "score", "text")
        result.append(_scalars({key: row.get(key, metadata.get(key)) for key in keys}, keys))
    return result


def _outcome(value):
    return _scalars(value, ("status", "success", "result", "total", "roll", "dc", "modifier", "hit",
                            "critical", "damage", "damage_type", "healed", "defeated", "action_id")) if isinstance(value, dict) else _string(value)


def _delta(value):
    if not isinstance(value, dict):
        return None
    result = _scalars(value, ("action_id", "executed_action_id", "actor_id", "room_before", "room_after",
        "gold_cp_before", "gold_cp_after", "gold_cp_delta", "gold_cp_change", "hp_before", "hp_after", "hp_delta", "hp_change", "success"))
    result["executed_action_ids"] = _strings(value.get("executed_action_ids"))
    for key in ("inventory_before", "inventory_after", "inventory_delta"):
        result[key] = _inventory(value.get(key))
    result["outcome"] = _outcome(value.get("outcome"))
    result["inventory_changes"] = [_scalars(row, ("item_id", "item_name", "quantity_change"))
                                   for row in _rows(value.get("inventory_changes")) if isinstance(row, dict)] if isinstance(value.get("inventory_changes"), list) else None
    return result


def _stages(value):
    if not isinstance(value, list):
        return None
    rows = []
    for row in value:
        if not isinstance(row, dict):
            continue
        copied = _scalars(row, ("stage", "name", "seconds", "load_seconds", "prompt_seconds", "decode_seconds",
                               "input_tokens", "output_tokens", "generation_limit", "done_reason", "model", "model_digest"))
        copied["request_options"] = _scalars(row["request_options"], _OPTIONS) if isinstance(row.get("request_options"), dict) else None
        # 단계별 실제 요청·답변·참고자료를 보존합니다. 환경이나 내부 상태는 내보내지 않습니다.
        copied["text"] = _string(row.get("text"))
        copied["messages"] = _request_messages(row.get("messages"))
        copied["provided_sources"] = _sources({"sources_public": row.get("provided_sources")})
        if isinstance(row.get("validation"), dict):
            copied["validation"] = public_diagnostics(row["validation"])
        rows.append(copied)
    return rows


def _rolls(value):
    if not isinstance(value, list):
        return None
    result = []
    for row in value:
        if not isinstance(row, dict):
            continue
        copied = _scalars(row, ("kind", "actor", "char", "side", "roll", "mod", "modifier", "bonus",
            "dc", "ac", "total", "success", "hit", "crit", "critical", "ability", "skill", "tool",
            "method_index", "mode", "developer_override", "forced_outcome", "developer_forced_outcome", "natural_success"))
        copied["rolls"] = [_number(number, integer=True) for number in row["rolls"]] if isinstance(row.get("rolls"), list) else None
        result.append(copied)
    return result


def _request_messages(value):
    """출력 모듈이 실제 전송한 공개 메시지의 역할과 본문만 보존합니다."""
    if not isinstance(value, list):
        return None
    return [{"role": row["role"], "content": row["content"]} for row in value
            if isinstance(row, dict) and row.get("role") in {"system", "developer", "user", "assistant"}
            and isinstance(row.get("content"), str)]


def _prompt_trace(value):
    if not isinstance(value, dict):
        return None
    result = _scalars(value, ("reply_to", "retrieval_query", "phase", "model"))
    result["messages"] = _request_messages(value.get("messages"))
    result["context_messages"] = _request_messages(value.get("context_messages"))
    result["draft_messages"] = _request_messages(value.get("draft_messages"))
    result["review_messages"] = _request_messages(value.get("review_messages"))
    actor = value.get("active_npc")
    result["active_npc"] = (_scalars(actor, ("name", "card_id", "speaker_id"))
                            if isinstance(actor, dict) else _string(actor))
    result["options"] = _scalars(value["options"], _OPTIONS) if isinstance(value.get("options"), dict) else None
    result["history_roles"] = _strings(value.get("history_roles"))
    return result


def _turn(record):
    record = _dict(record)
    input_data, output, engine = (_dict(record.get(key)) for key in ("input", "output", "engine"))
    sources = _sources(record)
    timing = _dict(record.get("timing"))
    tokens = _dict(record.get("tokens"))
    return {"turn_id": record.get("turn_id") if isinstance(record.get("turn_id"), (str, int)) else None,
        "request_id": _string(record.get("request_id")),
        "kind": _string(record.get("kind")), "status": _string(record.get("status")),
        "input": _scalars(input_data, ("text", "request", "kind", "npc_name", "original_player_input",
                                      "retrieval_query", "upstream_player_input", "retry_of_turn_id")),
        "prompt_trace": _prompt_trace(record.get("prompt_trace")),
        "timing": {key: _number(timing.get(key)) for key in _TIMINGS},
        "tokens": {key: _number(tokens.get(key), integer=True) for key in ("input", "output")},
        "sources_public": sources, "public_source_count": len(sources) if sources is not None else None,
        "sources_count": {key: _number(_dict(record.get("sources_count")).get(key), integer=True)
                          for key in ("rules", "scenarios")},
        "versions": _scalars(record.get("versions"), ("output_code_sha256", "system_prompt_sha256", "output_version",
                                                     "opening_lines_sha256", "output_policy_sha256", "conversation_prompt_sha256")),
        "output": {"raw": _string(output.get("raw")), "draft": _string(output.get("draft")),
            "shown": _string(output.get("shown")), "blocks": _blocks(output.get("blocks")),
            "guard": _guard(output.get("guard")), "response_origin": _string(output.get("response_origin")),
            "model_generated": output["model_generated"] if type(output.get("model_generated")) is bool else None,
            "protected_fact_validation": (public_diagnostics(output["protected_fact_validation"])
                if isinstance(output.get("protected_fact_validation"), dict) else None),
            "protected_fact_fallback": (output["protected_fact_fallback"]
                if type(output.get("protected_fact_fallback")) is bool else None),
            "meaning_review": _meaning_review(output.get("meaning_review")), "error": _error(output.get("error"))},
        "stage_metrics": _stages(record.get("stage_metrics", output.get("stage_metrics"))),
        "recommendations": _recommendations(record.get("recommendations")),
        "interpretation": public_diagnostics(record.get("interpretation")),
        "progress": public_diagnostics(record.get("progress")),
        "source_flow": public_diagnostics(record.get("source_flow")),
        "fact_contract": public_diagnostics(record.get("fact_contract")),
        "query_coverage": public_diagnostics(record.get("query_coverage")),
        "available_actions": public_diagnostics(record.get("available_actions")),
        "ui_evidence": public_diagnostics(record.get("ui_evidence")),
        "diagnostics_error": _error(record.get("diagnostics_error")),
        "engine": {"event_id": _string(engine.get("event_id")),
            "executed_action_ids": _strings(engine.get("executed_action_ids")),
            "rolls": _rolls(engine.get("rolls")),
            "before": _state(engine.get("before", engine.get("state_before"))),
            "after": _state(engine.get("after", engine.get("state_after"))),
            "delta": _delta(engine.get("delta")), "outcome": _outcome(engine.get("outcome"))}}


def _meaning_review(value):
    """모델의 근거 대조 기록이며 정답·정확도 판정으로 바꾸지 않습니다."""
    if not isinstance(value, dict):
        return None
    result = _scalars(value, ("verdict", "scope", "draft_format_error", "model_assisted"))
    result["issues"] = [_scalars(row, ("kind", "source_id", "note"))
                        for row in _rows(value.get("issues")) if isinstance(row, dict)]
    return result


def _recommendations(value):
    if not isinstance(value, dict):
        return None
    result = _scalars(value, ("called", "reason", "text", "input_tokens", "output_tokens"))
    result["suggestions"] = _strings(value.get("suggestions"))
    result["recommendation_options"] = [_scalars(row, ("kind", "text", "action_id"))
        for row in _rows(value.get("recommendation_options")) if isinstance(row, dict)] if isinstance(value.get("recommendation_options"), list) else None
    result["error"] = _error(value.get("error"))
    return result


def _meta(value):
    value = _dict(value)
    result = _scalars(value, ("schema", "model", "model_digest", "quantization", "version_hash", "backend_version", "output_version"))
    if result["model"] is None:
        result["model"] = _string(value.get("model_name"))
    if result["model_digest"] is None:
        result["model_digest"] = _string(value.get("digest"))
    for key in ("model", "backend_version", "quantization"):
        if isinstance(result[key], str):
            result[key] = _PATH.sub("[local_path]", result[key])
    if not isinstance(result["version_hash"], str) or not re.fullmatch(r"[0-9a-fA-F]{40,64}", result["version_hash"]):
        result["version_hash"] = None
    code = value.get("code_sha256")
    if isinstance(code, str):
        result["code_sha256"] = code if re.fullmatch(r"[0-9a-fA-F]{40,64}", code) else None
    elif isinstance(code, dict):
        result["code_sha256"] = {name: digest for name, digest in code.items()
            if name in {"output_code.py", "ollama_backend.py", "response_guard.py", "gameplay.py", "game_ui.py", "portrait_view.py"}
            and isinstance(digest, str) and re.fullmatch(r"[0-9a-fA-F]{40,64}", digest)}
    else:
        result["code_sha256"] = None
    result["options"] = _scalars(value["options"], _OPTIONS) if isinstance(value.get("options"), dict) else None
    # GPU와 캐시 준비 시간은 모델 이름·해시만으로는 알 수 없는 지연 단서입니다.
    for key in ("runtime_info", "model_details", "runtime_package"):
        result[key] = public_diagnostics(value[key]) if isinstance(value.get(key), dict) else None
    for key in ("gpu", "num_ctx", "backend", "device", "load_seconds", "prompt_seconds", "decode_seconds"):
        if key in value:
            result[key] = public_diagnostics(value[key])
    return public_diagnostics(result)


def _conversation(messages):
    result = []
    for message in messages if isinstance(messages, list) else []:
        if not isinstance(message, dict) or message.get("role") not in {"user", "assistant", "system"}:
            continue
        content = message.get("content")
        if isinstance(content, list):
            content = "\n".join(row["text"] for row in content if isinstance(row, dict)
                                and row.get("type") == "text" and isinstance(row.get("text"), str))
        if not isinstance(content, str):
            continue
        row = _scalars(message, ("role", "speaker", "speaker_id", "kind"))
        if row["role"] == "user":
            row["kind"] = message.get("input_kind") or row["kind"] or (
                "action" if content.strip().startswith("**") and content.strip().endswith("**") else "speech")
        row.update(content=content, blocks=_blocks(message.get("blocks")))
        result.append(row)
    return result


def _text_block(value):
    if value is None:
        return "    미제공"
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)
    return "\n".join("    " + line for line in text.splitlines()) if text else "    (빈 문자열)"


def _value(value, suffix=""):
    return "미측정" if value is None else str(value) + suffix


def _inline(value):
    return " ".join(str(value).splitlines())


def build_plain_conversation(messages):
    """진단 정보 없이 공개 대화 전체만 복사합니다."""
    lines = []
    for message in _conversation(messages):
        name = ("플레이어 · 행동" if message.get("kind") == "action" else "플레이어 · 말하기") if message["role"] == "user" else message.get("speaker") or "게임 마스터"
        lines.append(_inline(name) + "\n" + message["content"])
    return "\n\n".join(lines)


def build_diagnostics_document(messages, turn_records, session_meta, current_state, live_diagnostics=None):
    """기존 v1 공개 필드만 구성합니다. 복사 형식이 바뀌어도 원문 계약은 유지합니다."""
    records = turn_records if isinstance(turn_records, list) else []
    document = {"schema": SCHEMA, "diagnostic_features": {"revision": 3,
        "interpretation": True, "state_before_after": True, "source_delivery": True,
        "browser_feedback_separate": True, "semantic_accuracy_evaluated": False}, "session": _meta(session_meta),
        "conversation": _conversation(messages), "turns": [_turn(row) for row in records if isinstance(row, dict)],
        "current_state": _state(current_state)}
    live = _dict(live_diagnostics)
    if live_diagnostics is not None:
        document["live_requests"] = public_diagnostics(_rows(live.get("live_requests")))
        document["diagnostic_snapshot"] = public_diagnostics({key: live.get(key) for key in
            ("cache_available", "captured_at", "cache_age_seconds", "snapshot_at", "dropped_count", "history_count")})
    return document


def _canonical(value):
    """무손실 복원 확인에만 사용하는 일정한 JSON 표현입니다."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"),
                      sort_keys=True, allow_nan=False)


def compact_diagnostics_document(document):
    """반복되는 긴 공개 문자열을 한 번 저장합니다. 내용이나 필드는 생략하지 않습니다."""
    counts, singleton_keys = Counter(), set()

    def count(value):
        if isinstance(value, str):
            if len(value) >= 96:
                counts[value] += 1
        elif isinstance(value, list):
            for item in value:
                count(item)
        elif isinstance(value, dict):
            if len(value) == 1:
                singleton_keys.update(value)
            for item in value.values():
                count(item)

    count(document)
    # 실제 입력이 우연히 참조와 같은 모양이어도 원문 객체로 정확히 복원합니다.
    reference_key = "$text"
    while reference_key in singleton_keys:
        reference_key += "_"
    shared = {}
    identifiers = {text: hashlib.sha256(text.encode("utf-8")).hexdigest()
                   for text, times in counts.items() if times > 1}

    def encode(value):
        if isinstance(value, str) and value in identifiers:
            identifier = identifiers[value]
            shared[identifier] = value
            return {reference_key: identifier}
        if isinstance(value, list):
            return [encode(item) for item in value]
        if isinstance(value, dict):
            return {key: encode(item) for key, item in value.items()}
        return value

    encoded = encode(document)
    return {"schema": COPY_SCHEMA, "expanded_schema": SCHEMA,
            "encoding": {"kind": "shared_text.v1", "reference_key": reference_key,
                "restore": "document 안에서 reference_key 하나만 가진 객체를 shared_text의 해당 값으로 재귀 치환합니다. 문자열의 내용은 다시 해석하지 않습니다.",
                "python": "from diagnostic_export import expand_diagnostics_document; expanded = expand_diagnostics_document(data)"},
            "document_sha256": hashlib.sha256(_canonical(document).encode("utf-8")).hexdigest(),
            "shared_text": shared, "document": encoded}


def expand_diagnostics_document(value):
    """예전 v1 문서와 새 v2 복사를 모두 읽고 기존 공개 필드를 복원합니다."""
    if not isinstance(value, dict):
        raise ValueError("진단 JSON은 객체여야 합니다.")
    if value.get("schema") == SCHEMA:
        return deepcopy(value)
    encoding = _dict(value.get("encoding"))
    if (value.get("schema") != COPY_SCHEMA or value.get("expanded_schema") != SCHEMA
            or encoding.get("kind") != "shared_text.v1"):
        raise ValueError("지원하지 않는 진단 복사 형식입니다.")
    reference_key = encoding.get("reference_key")
    shared = value.get("shared_text")
    if not isinstance(reference_key, str) or not isinstance(shared, dict):
        raise ValueError("진단 문자열 참조 정보가 없습니다.")
    for identifier, text in shared.items():
        if (not isinstance(identifier, str) or not isinstance(text, str)
                or hashlib.sha256(text.encode("utf-8")).hexdigest() != identifier):
            raise ValueError("진단 문자열의 내용 확인값이 일치하지 않습니다.")

    def decode(item):
        if isinstance(item, dict):
            if set(item) == {reference_key}:
                identifier = item[reference_key]
                if not isinstance(identifier, str) or identifier not in shared:
                    raise ValueError("진단 문자열 참조가 끊어졌습니다.")
                return shared[identifier]
            return {key: decode(child) for key, child in item.items()}
        if isinstance(item, list):
            return [decode(child) for child in item]
        return item

    restored = decode(value.get("document"))
    digest = hashlib.sha256(_canonical(restored).encode("utf-8")).hexdigest()
    if (not isinstance(restored, dict) or restored.get("schema") != SCHEMA
            or digest != value.get("document_sha256")):
        raise ValueError("진단 문서를 완전히 복원하지 못했습니다.")
    return restored


def build_copy_report(messages, turn_records, session_meta, current_state, live_diagnostics=None):
    """사람용 대화·측정 요약과 모든 근거를 한 번에 복사합니다."""
    document = build_diagnostics_document(messages, turn_records, session_meta, current_state, live_diagnostics)
    session = document["session"]
    lines = ["TRPG 전체 대화·테스트 기록", "형식: " + COPY_SCHEMA,
        "미측정 값은 null입니다. 형식 검사 결과는 사실 정확도 평가가 아닙니다.",
        "대화와 요약은 아래에, 모든 실제 요청·응답·근거·진행 기록은 마지막 JSON에 보존합니다.",
        "같은 긴 원문은 shared_text에 한 번 저장하고 참조합니다. 누락이나 잘라내기가 아닙니다.",
        "입력 해석·실행 전후 상태·검색과 실제 전달 근거·공개 완료·브라우저 표시 기록을 구분합니다.",
        "", "[실행 정보]",
        "출력 " + _value(session.get("output_version")) + " / 모델 " + _value(session.get("model"))
        + " / 양자화 " + _value(session.get("quantization")),
        "GPU " + _value(session.get("gpu")) + " / 모델 해시 " + _value(session.get("model_digest")),
        "실제 옵션", _text_block(session.get("options"))]
    if live_diagnostics is not None:
        requests = document["live_requests"]
        active = [row for row in requests if isinstance(row, dict) and row.get("pending")]
        lines.extend(["", "[현재 요청·진행 단계]", "진행 중 요청: " + str(len(active)) + "건",
            "대화·게임 상태는 마지막 확정 사본입니다. 진행 중 작업은 요청 기록과 함께 확인합니다.",
            "확정 사본 정보", _text_block(document["diagnostic_snapshot"])])
        for request in requests:
            if not isinstance(request, dict):
                continue
            lines.append("요청 " + _inline(request.get("request_id")) + " · " + _inline(request.get("kind"))
                + " · " + _inline(request.get("status")) + " · 단계 " + _inline(request.get("stage"))
                + " · 경과 " + _value(request.get("elapsed_seconds"), "초"))
            if request.get("error"):
                lines.extend(["오류", _text_block(request["error"])])
    lines.extend(["", "[전체 공개 대화]"])
    for index, message in enumerate(document["conversation"], 1):
        name = "플레이어" if message["role"] == "user" else message.get("speaker") or "게임 마스터"
        lines.extend([f"{index}. {_inline(name)}", _text_block(message["content"])])
    lines.extend(["", "[턴별 진단 요약]"])
    for index, turn in enumerate(document["turns"], 1):
        timing, tokens = turn["timing"], turn["tokens"]
        lines.extend([f"{index}. 턴 {_inline(turn['turn_id'])} · {_inline(turn['kind'])} · {_inline(turn['status'])}",
            "입력: " + _value(turn["input"].get("text")),
            "시간: 분류 " + _value(timing["classification_seconds"], "초")
            + " / 검색 " + _value(timing["search_seconds"], "초")
            + " / 본문 " + _value(timing["modelgen_seconds"], "초")
            + " / 교정 " + _value(timing["repair_seconds"], "초")
            + " / 추천 " + _value(timing["followup_seconds"], "초")
            + " / 전체 " + _value(timing["total_seconds"], "초"),
            "토큰: 입력 " + _value(tokens["input"]) + " / 출력 " + _value(tokens["output"])
            + " · 공개 근거 " + _value(turn["public_source_count"], "개")
            + " · 본문 요청 " + str(len(turn.get("stage_metrics") or [])) + "회"])
        if turn["output"].get("error"):
            lines.extend(["오류", _text_block(turn["output"]["error"])])
        guard = turn["output"].get("guard")
        if guard and (guard.get("hard_issues") or guard.get("errors") or guard.get("warnings")):
            lines.extend(["검사", _text_block(guard)])
    lines.extend(["", "[현재 공개 상태]", _text_block(document["current_state"]),
        "", "[기계 판독용 JSON]", "```json",
        json.dumps(compact_diagnostics_document(document), ensure_ascii=False,
                   separators=(",", ":"), allow_nan=False), "```"])
    return "\n".join(lines)
