# 출력 — 배준호 · 마지막 수정: 2026-12-09 11:20 (한국시간)
# 기준 출력의 함수 본문을 같은 실행 컨텍스트에서 사용합니다.
# 직접 import하지 않고 outputs._context에서 한 번 구성합니다.

# O2. 팀 I2 검색과 I3 JSON을 그대로 연결합니다.
# 실제 발언과 검색용 문장을 구분하고, 원본 검색 결과를 출력 자료로 받습니다.
_bae_load_output_support("input_helpers.py")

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
    # 엔진의 추가 상태는 원본 handoff와 별도 필드로 둡니다.
    payload["engine_snapshot"] = deepcopy(state)
    payload["input_metrics"] = {"search_seconds": searched - started,
        "handoff_seconds": built - searched, "total_seconds": built - started}
    current_stage("handoff", detail="팀 전달 자료 준비 완료", status="completed",
                  input_metrics=deepcopy(payload["input_metrics"]),
                  input_trace=deepcopy(payload["input_trace"]))
    return payload
