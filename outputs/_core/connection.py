# 출력 — 배준호 · 마지막 수정: 2026-12-10 10:07 (한국시간)
# 기준 출력의 함수 본문을 같은 실행 컨텍스트에서 사용합니다.
# 직접 import하지 않고 outputs._context에서 한 번 구성합니다.

# O2. 팀 I2 검색과 I3 JSON을 그대로 연결합니다.
# 실제 발언과 검색용 문장을 구분하고, 원본 검색 결과를 출력 자료로 받습니다.

# 출력 실행 보조 함수: 노트북과 같은 전역 공간에서 원본 본문을 실행합니다.
from diagnostic_export import current_stage

def diagnostics_metadata():
    """복사·비교 기록에 필요한 실행 정보만 반환합니다. 주소·환경 변수는 포함하지 않습니다."""
    backend = output_model
    return {"backend": "Gemini" if LLM == "gemini" else "Ollama", "output_version": OUTPUT_VERSION, "model": getattr(backend, "model", MODEL_NAME),
        "model_digest": getattr(backend, "digest", None),
        "model_details": deepcopy(getattr(backend, "details", {})),
        "quantization": (getattr(backend, "details", {}) or {}).get("quantization_level"),
        "num_ctx": getattr(backend, "num_ctx", OLLAMA_NUM_CTX),
        "runtime_info": deepcopy(_OUTPUT_RUNTIME_INFO),
        "source_sha256": _SOURCE_SHA256,
        "system_prompt_sha256": hashlib.sha256(OUTPUT_SYSTEM.encode("utf-8")).hexdigest(),
        "conversation_prompt_sha256": hashlib.sha256((NPC_CONVERSATION_SYSTEM + NPC_CONVERSATION_FIRST_PASS + NPC_CONVERSATION_REFERENCE_PASS).encode("utf-8")).hexdigest(),
        "opening_lines_sha256": hashlib.sha256(_json_text(OPENING_LINES).encode("utf-8")).hexdigest(),
        "output_policy_sha256": hashlib.sha256(_json_text(OUTPUT_POLICY).encode("utf-8")).hexdigest()}


def _version_metadata():
    return {"output_code_sha256": _SOURCE_SHA256, "output_version": OUTPUT_VERSION,
            "system_prompt_sha256": hashlib.sha256(OUTPUT_SYSTEM.encode("utf-8")).hexdigest(),
            "conversation_prompt_sha256": hashlib.sha256((NPC_CONVERSATION_SYSTEM + NPC_CONVERSATION_FIRST_PASS + NPC_CONVERSATION_REFERENCE_PASS).encode("utf-8")).hexdigest(),
            "opening_lines_sha256": hashlib.sha256(_json_text(OPENING_LINES).encode("utf-8")).hexdigest(),
            "output_policy_sha256": hashlib.sha256(_json_text(OUTPUT_POLICY).encode("utf-8")).hexdigest()}


def canonical_npc_name(value):
    return value.strip() if isinstance(value, str) else ""


def _output_state_authority(payload):
    """실제 엔진 보기와 호출자가 제공한 검색용 상태를 구분합니다.

    engine_snapshot 필드 이름이나 JSON의 권한 표시는 신뢰 증명이 아닙니다.
    공개 카드 필터에 사용한 기본 장소도 현재 관측으로 승격하지 않습니다.
    """
    from evidence import _EngineScenarioState
    snapshot = payload.get("scenario_disclosure_state")
    trusted = isinstance(snapshot, _EngineScenarioState) and snapshot.get("schema") == "engine_scenario_disclosure_1"
    scene = payload.get("scene_context")
    scene = scene if isinstance(scene, dict) else {}
    room = snapshot.get("room") if trusted else None
    current_room = isinstance(room, str) and bool(room) and scene.get("room_id") == room
    current_speakers = bool(current_room and isinstance(payload.get("allowed_speakers"), list))
    return {"schema": "output_state_authority.v1",
        "origin": "engine_runtime" if trusted else "caller_supplied_state", "engine_bound": trusted,
        "provided_state_fields": {key: sorted(str(field) for field in value) for key in
            ("game_state", "engine_snapshot", "model_state", "scene_context")
            if isinstance((value := payload.get(key)), dict)},
        "current_location_authoritative": bool(current_room),
        "current_people_authoritative": current_speakers,
        "current_people_scope": "declared_current_speakers_only" if current_speakers else "not_provided",
        "current_people_complete": False,
        "current_time_authoritative": False}


def read_handoff(value):
    """원본 I3 JSON과 기존 retrieval 형식을 받으며 필드 이름만 변환합니다."""
    if isinstance(value, str):
        value = json.loads(value)
    if not isinstance(value, dict):
        raise TypeError("전달 자료는 JSON 객체 또는 dict여야 합니다.")
    payload = deepcopy(value)
    if not isinstance(payload.get("player_input"), str) or not payload["player_input"].strip():
        raise ValueError("player_input에는 플레이어 원문이 필요합니다.")
    if not isinstance(payload.get("game_state"), dict):
        raise ValueError("game_state에는 현재 상태 dict가 필요합니다.")
    if "retrieval" not in payload:
        context = payload.get("retrieved_context")
        if not isinstance(context, dict):
            raise ValueError("원본 retrieved_context 또는 retrieval이 필요합니다.")
        retrieval = {"rule_results": [], "scenario_results": [], "memory_results": []}
        for original, target in (("rules", "rule_results"), ("scenarios", "scenario_results")):
            records = context.get(original, [])
            if not isinstance(records, list):
                raise ValueError("검색 결과는 list여야 합니다.")
            for row in records:
                if not isinstance(row, dict):
                    raise ValueError("검색 결과 항목은 dict여야 합니다.")
                meta = {key: deepcopy(item) for key, item in row.items()
                        if key not in {"source", "text", "score"}}
                retrieval[target].append({"source": row.get("source", "rule" if original == "rules" else "scenario"),
                    "text": row.get("text"), "score": row.get("score"), "metadata": meta})
        payload["retrieval"] = retrieval
        payload["upstream_handoff"] = deepcopy(value)
    if not isinstance(payload["retrieval"], dict):
        raise ValueError("retrieval은 dict여야 합니다.")
    for key in ("rule_results", "scenario_results"):
        rows = payload["retrieval"].setdefault(key, [])
        if not isinstance(rows, list) or any(not isinstance(row, dict) or not isinstance(row.get("text"), str) for row in rows):
            raise ValueError("검색 결과에는 문자열 text가 필요합니다: " + key)
        if any(not isinstance(row.get("metadata", {}), dict) for row in rows):
            raise ValueError("검색 결과 metadata는 dict여야 합니다.")
    payload["retrieval"].setdefault("memory_results", [])
    payload.setdefault("schema_version", "1.0")
    payload["output_state_authority"] = _output_state_authority(payload)
    return payload


def validate_engine_result(result):
    if not isinstance(result, dict) or result.get("confirmed") is not True:
        raise ValueError("엔진이 확정한 행동 결과만 전달하세요.")
    return deepcopy(result)


def normalize_history(history):
    """실제 사용자·AI 발언만 복사합니다. 역할이 없는 임의 자료는 대화로 취급하지 않습니다."""
    return [deepcopy(row) for row in history or [] if isinstance(row, dict)
            and row.get("role") in {"user", "assistant"} and isinstance(row.get("content"), str)]


def bind_team_backend(search_rag, handoff_builder, scenario_cards=None, can_search=None,
                      *, settings=None, gen_model=None, ollama_url=None, num_ctx=None):
    """준비된 팀 I2·I3 함수와 공통 설정을 연결합니다. 여기서는 검색·모델 준비를 실행하지 않습니다.

    settings=globals()로 전달하면 GEN_MODEL·OLLAMA_URL·NUM_CTX만 읽습니다.
    scenario_cards와 can_search는 UI 연결용 원본 참조이며 지식 보충에 쓰지 않습니다.
    """
    global input_namespace, MODEL_NAME, OLLAMA_BASE_URL, OLLAMA_NUM_CTX
    if not callable(search_rag) or not callable(handoff_builder):
        raise TypeError("팀 검색 함수와 handoff 생성 함수가 필요합니다.")
    if can_search is not None and not callable(can_search):
        raise TypeError("can_search는 원본 공개 조건 함수여야 합니다.")
    config = settings or {}
    model = str(gen_model or config.get("GEN_MODEL", MODEL_NAME)).strip()
    url = str(ollama_url or config.get("OLLAMA_URL", OLLAMA_BASE_URL)).rstrip("/")
    context = num_ctx if num_ctx is not None else config.get("NUM_CTX", OLLAMA_NUM_CTX)
    if not model or not url.startswith(("http://", "https://")) or type(context) is not int or context <= MAX_NEW_TOKENS:
        raise ValueError("팀의 모델 이름·Ollama 주소·문맥 한도를 확인하세요.")
    with generation_lock:
        if output_model is not None and (getattr(output_model, "model", None) != model
                or str(getattr(output_model, "base_url", "")).rstrip("/") != url
                or getattr(output_model, "num_ctx", None) != context):
            raise ValueError("이미 준비한 출력 연결과 팀 설정이 다릅니다. 새 런타임에서 연결하세요.")
        MODEL_NAME, OLLAMA_BASE_URL, OLLAMA_NUM_CTX = model, url, context
        input_namespace = {"search_rag": search_rag, "handoff_builder": handoff_builder,
            "scenario_cards": scenario_cards, "can_search": can_search,
            "memory_embedding_model": None, "input_version": "team"}
    return get_handoff


def get_handoff(player_input, state, npc_name="", history=None):
    """실제 질문을 검색하고 현재 인물의 문맥은 별도 역할 정보로 연결합니다.

    인물 이름을 모든 질의에 덧붙이지 않습니다. 장소·사건 질문이 인물 소개
    카드에 밀리지 않도록 검색 문장과 화자 문맥의 역할을 구분합니다.
    """
    if input_namespace is None:
        raise RuntimeError("bind_team_backend로 팀 입력 함수를 먼저 연결하세요.")
    if not isinstance(state, dict):
        raise TypeError("게임 상태는 dict여야 합니다.")
    if not isinstance(player_input, str) or not player_input.strip():
        raise ValueError("플레이어 발언이 필요합니다.")
    target = canonical_npc_name(npc_name)
    # 화자의 인적 사항은 speaker_profile·actor_context로 전달합니다.
    # 팀의 검색 함수·공개 조건·순위 계산은 바꾸지 않습니다.
    retrieval_query = player_input
    started = time.perf_counter()
    input_stage = "retrieval"
    current_stage(input_stage, detail="팀 I2 검색 요청", player_input=player_input,
                  retrieval_query=retrieval_query, npc_name=target)
    try:
        raw = input_namespace["search_rag"](query=retrieval_query, state=deepcopy(state), k=3)
        searched = time.perf_counter()
        input_stage = "handoff"
        current_stage(input_stage, detail="팀 I3 전달 자료 구성", player_input=player_input,
            retrieval_query=retrieval_query, npc_name=target,
            route=raw.get("intent") if isinstance(raw, dict) else None,
            user_intent=raw.get("user_intent") if isinstance(raw, dict) else None,
            translated_queries=deepcopy(raw.get("translated_queries", [])) if isinstance(raw, dict) else None,
            sources_count={key: len(raw[key]) if isinstance(raw.get(key), list) else None
                for key in ("rule_results", "scenario_results")} if isinstance(raw, dict) else None,
            search_seconds=searched - started)
        original = input_namespace["handoff_builder"](search_result=raw, game_state=deepcopy(state))
    except Exception as error:
        # 검색 단계에서 실패해도 어떤 원문과 질의로 요청했는지 진단에 남깁니다.
        # 생성되지 않은 모델 메시지나 측정값은 만들어 채우지 않습니다.
        error.reply_to, error.retrieval_query = player_input, retrieval_query
        current_stage(input_stage, status="error", elapsed_seconds=time.perf_counter() - started,
                      error={"code": type(error).__name__, "message": str(error)})
        raise
    built = time.perf_counter()
    payload = read_handoff(original)
    payload["upstream_handoff"] = deepcopy(original)
    payload["player_input"] = player_input  # 검색용 문구를 실제 발언으로 저장하지 않습니다.
    payload["input_trace"] = {"original_player_input": player_input,
        "retrieval_query": retrieval_query, "intent": raw.get("intent"),
        "translated_queries": deepcopy(raw.get("translated_queries", []))}
    # 이름은 기존 연결과 호환시키되, 호출자 상태만으로 엔진 권한을 부여하지 않습니다.
    payload["engine_snapshot"] = deepcopy(state)
    payload["output_state_authority"] = _output_state_authority(payload)
    payload["input_metrics"] = {"search_seconds": searched - started,
        "handoff_seconds": built - searched, "total_seconds": built - started}
    current_stage("handoff", detail="팀 전달 자료 준비 완료", status="completed",
                  input_metrics=deepcopy(payload["input_metrics"]),
                  input_trace=deepcopy(payload["input_trace"]))
    return payload
