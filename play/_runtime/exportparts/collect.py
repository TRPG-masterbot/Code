"""턴별 진단 수집(RequestDiagnostics)과 공개 사본에 넣을 값 정리."""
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
import hashlib


# ── diagnostics_live ──
"""진행 중 요청을 게임 잠금과 분리해 기록하고 마지막 확정 사본을 보관합니다.

원본 세션·게임 상태를 읽거나 잠그지 않습니다. 호출자가 capture로 넘긴 공개
사본만 보관하며, 모든 반환값은 내부 기록과 분리된 사본입니다.
"""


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


# 원래 모듈이 밑줄 이름까지 그대로 다시 내보내도록
__all__ = [name for name in dir() if not name.startswith("__")]
