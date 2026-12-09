# 출력 — 배준호 · 마지막 수정: 2026-12-09 11:20 (한국시간)
# 기준 출력의 함수 본문을 같은 실행 컨텍스트에서 사용합니다.
# 직접 import하지 않고 outputs._context에서 한 번 구성합니다.

# O4. Ollama에 생성 요청을 보내고 NPC 대사와 행동 결과를 만듭니다.
# 스트리밍·형식 검사·오류 정리는 보조 함수가 담당합니다.
_bae_load_output_support("response_validation.py")
_bae_load_output_support("generation_helpers.py")

def load_output_model(pull=False):
    """설치된 Ollama 모델을 확인합니다. pull=True일 때만 내려받습니다."""
    global output_model
    from ollama_backend import OllamaBackend
    started = time.perf_counter()
    current_stage("lock_wait", detail="모델 연결 잠금 대기", model=MODEL_NAME)
    with generation_lock:
        if output_model is None:
            backend = OllamaBackend(MODEL_NAME, OLLAMA_BASE_URL,
                keep_alive=OLLAMA_KEEP_ALIVE, num_ctx=OLLAMA_NUM_CTX)
            current_stage("model_loading", detail="설치된 모델 정보 확인", model=MODEL_NAME, pull=pull)
            try:
                backend.prepare(pull=pull)
                current_stage("model_loading", detail="첫 답변을 위한 모델 사전 준비", model=MODEL_NAME)
                if callable(getattr(backend, "warmup", None)):
                    backend.warmup_info = backend.warmup()
            except BaseException as error:
                current_stage("model_loading", status="error", elapsed_seconds=time.perf_counter() - started,
                              error={"code": type(error).__name__, "message": str(error)})
                raise
            output_model = backend
    current_stage("model_ready", detail="출력 모델 연결 확인 완료", backend=diagnostics_metadata(),
                  elapsed_seconds=time.perf_counter() - started)
    return output_model


def run_generation(messages, max_new_tokens=MAX_NEW_TOKENS, sample=None, thinking=False,
                   temperature=None, top_p=None, top_k=None, on_text=None, cancel_event=None,
                   response_format=None):
    """한 요청을 실행하고 실제 토큰·시간·적용 옵션을 함께 반환합니다.

    sample이 없으면 공통 출력 설정을 따릅니다. 실패 시에도 시도한 옵션을
    예외에 붙여 다음 진단 단계가 추정값을 기록하지 않도록 합니다.
    """
    # 블록이 완성되기 전에도 UI 종료·추천 취소를 같은 경로에서 확인합니다.
    inherited_events = _output_stream_cancel_events.get()
    check_cancel = lambda: _raise_if_cancelled(cancel_event, inherited_events=inherited_events)
    check_cancel()
    if output_model is None:
        raise RuntimeError("출력 모델을 먼저 준비하세요.")
    if _prompt_characters(messages) > MAX_INPUT_CHARACTERS:
        raise ValueError("전달 자료가 너무 깁니다. 팀 검색 개수나 입력 분량을 확인하세요.")
    if type(max_new_tokens) is not int or not 0 < max_new_tokens < OLLAMA_NUM_CTX:
        raise ValueError("생성 한도는 Ollama 문맥 한도보다 작은 양의 정수여야 합니다.")
    format_options = {"response_format": response_format} if response_format is not None else {}
    sampled = DO_SAMPLE if sample is None else sample
    options = {"num_ctx": OLLAMA_NUM_CTX, "num_predict": max_new_tokens,
        "sample": sampled, "temperature": (TEMPERATURE if temperature is None else temperature) if sampled else 0,
        "top_p": (TOP_P if top_p is None else top_p) if sampled else None,
        "top_k": (TOP_K if top_k is None else top_k) if sampled else None,
        "thinking": thinking, "structured_response": response_format is not None}
    # 적용할 설정과 실제 요청을 먼저 남겨 응답이 오지 않은 호출도 확인합니다.
    started = time.perf_counter()
    current_stage("model_wait", backend=diagnostics_metadata(), request_options=deepcopy(options),
                  request_messages=deepcopy(messages))
    first_text = False
    active_stage = "model_wait"
    def traced_text(text):
        nonlocal first_text
        if not first_text:
            first_text = True
            current_stage("generating", detail="첫 본문 도착",
                          first_text_seconds=time.perf_counter() - request_started)
        if on_text is not None:
            return on_text(text)
    try:
        with _generation_slot(cancel_event):
            active_stage = "generating"
            request_started = time.perf_counter()
            current_stage("generating", detail="Ollama 본문 요청", backend=diagnostics_metadata(),
                          request_options=deepcopy(options))
            result = output_model.generate(messages, max_new_tokens=max_new_tokens,
                sample=sampled, thinking=thinking,
                temperature=TEMPERATURE if temperature is None else temperature,
                top_p=TOP_P if top_p is None else top_p, top_k=TOP_K if top_k is None else top_k,
                on_text=traced_text, check_cancel=check_cancel, **format_options)
            check_cancel()
    except BaseException as error:
        error.request_options = deepcopy(options)
        current_stage(active_stage, status="error", elapsed_seconds=time.perf_counter() - started,
                      error={"code": type(error).__name__, "message": str(error)})
        raise
    result["generation_limit"] = max_new_tokens
    result["request_options"] = options
    current_stage("validation", detail="모델 응답 수신 완료", backend=diagnostics_metadata(),
                  request_options=deepcopy(options),
                  model_metrics={key: result[key] for key in ("seconds", "load_seconds", "prompt_seconds",
                      "decode_seconds", "input_tokens", "output_tokens", "done_reason") if key in result})
    return result


def generate_from_handoff(value, history=None, npc_name=None, engine_result=None):
    """원본 I3 JSON을 직접 받아 검색 결과와 최근 대화로 본문을 생성합니다."""
    payload = _with_speaker_whitelist(read_handoff(value), npc_name)
    speaker = output_speaker(payload, npc_name)
    engine_result = engine_result if engine_result is not None else payload.get("engine_result")
    if isinstance(engine_result, dict) and (payload.get("dialogue_state") or {}).get("phase") == "action_result":
        payload["engine_result"] = validate_engine_result(engine_result)
    payload = _with_action_speaker_scope(payload, engine_result)
    task = _utterance_task(payload)
    if task["mode"] == "npc_dialogue" and task["phase"] == "continue" and task["input_kind"] == "speech":
        # 이 경로는 별도 대화 프롬프트를 만듭니다. 사용하지 않을 일반 프롬프트는
        # 구성하지 않되, 기존 현재 상태·확정 사건의 입력 형식 검사는 유지합니다.
        state = payload.get("engine_snapshot") or payload.get("model_state") or payload["game_state"]
        if not isinstance(state, dict):
            raise ValueError("현재 모델용 상태는 dict여야 합니다.")
        if engine_result is not None and (not isinstance(engine_result, dict)
                or engine_result.get("confirmed") is not True):
            raise ValueError("엔진이 확정한 행동 결과만 전달하세요.")
        return _generate_npc_conversation(payload, history, speaker, engine_result=engine_result)
    messages, sources = build_messages(payload, history, speaker, engine_result)
    prepared = _prepared_opening(payload, speaker, sources, engine_result=engine_result)
    if prepared is not None:
        return prepared
    outcome = _prepared_confirmed_interaction(payload, speaker, sources, engine_result=engine_result)
    if outcome is not None:
        return outcome
    return _generate_main_result(messages, payload, speaker, sources, engine_result)


def generate_action_result(payload, *, handoff=None, engine_result=None):
    """팀 I3 근거와 별도 확정 사건으로 행동 뒤의 표현을 생성합니다.

    handoff 또는 payload.input_handoff에 이미 검색한 팀 JSON을 전달합니다.
    출력은 재검색하지 않습니다. handoff 없는 호출은 엔진 결과만으로
    처리하며 public_narratives의 직접 카드 본문은 생성 입력에 넣지 않습니다.
    """
    caller, prepared, speaker, evidence_status = _prepare_action_result_payload(
        payload, handoff=handoff, engine_result=engine_result)
    confirmed = prepared["engine_result"]
    messages, sources = build_messages(prepared, caller.get("recent_conversation"), speaker, confirmed)
    opening = _prepared_opening(prepared, speaker, sources, engine_result=confirmed)
    if opening is not None:
        opening["evidence_status"] = evidence_status
        return opening
    outcome = _prepared_confirmed_interaction(prepared, speaker, sources, engine_result=confirmed)
    if outcome is not None:
        outcome["evidence_status"] = evidence_status
        return outcome
    result = _generate_main_result(messages, prepared, speaker, sources, confirmed)
    result["evidence_status"] = evidence_status
    if evidence_status != "team_handoff":
        result["warnings"].append("팀 입력 근거가 없어 엔진 확정 결과만 사용했습니다.")
    return result
