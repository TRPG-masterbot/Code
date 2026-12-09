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
