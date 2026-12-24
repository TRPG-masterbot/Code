def _gm_information_turn(payload, speaker, task):
    """현재 NPC나 실행·상태·서비스 질문을 일반 정보 선택 경로로 옮기지 않습니다."""
    dialogue = payload.get("dialogue_state") or {}
    if (payload.get("needs_information") is not True or payload.get("response_mode") != "scene_dialogue"
            or dialogue.get("phase") != "continue" or dialogue.get("last_input_kind") != "speech"
            or task["mode"] != "scene_dialogue" or speaker or payload.get("npc_name") or payload.get("speaker_id")
            or payload.get("needs_state") is True or payload.get("needs_services") is True
            or payload.get("fact_scope", "world") != "world" or pending_disclosures(payload)):
        return False
    for actor in (payload.get("actor_context") or {}, dialogue.get("current_speaker") or {}):
        if actor.get("kind") in (None, "npc") and any(actor.get(key) for key in ("name", "card_id", "speaker_id")):
            return False
    return True


def _bare_scenario_information_turn(payload, speaker, task, engine_result=None):
    """엔진 턴 계약이 없는 명시적 시나리오 정보 질문만 구분합니다.

    NPC·실행·규칙·상태·서비스 경로는 기존 처리를 유지합니다. 질문의 문장이나
    특정 등장인물 이름으로 답을 정하지 않고 입력 의도와 실제 계약을 검사합니다.
    """
    if (payload.get("user_intent") != "scenario_question" or payload.get("intent") != "scenario"
            or task["mode"] != "scene_dialogue" or speaker or engine_result is not None
            or payload.get("engine_result") is not None
            or _output_state_authority(payload)["engine_bound"]
            or payload.get("response_contract") == "game_turn" or payload.get("state_snapshot_complete") is True
            or payload.get("npc_name") or payload.get("speaker_id") or payload.get("allowed_speakers")
            or payload.get("needs_state") is True or payload.get("needs_services") is True
            or payload.get("fact_scope", "world") != "world" or pending_disclosures(payload)
            or (payload.get("retrieval") or {}).get("rule_results")):
        return False
    dialogue = payload.get("dialogue_state") or {}
    if (dialogue.get("phase") not in (None, "continue")
            or dialogue.get("last_input_kind") not in (None, "speech")
            or payload.get("actor_context") or dialogue.get("current_speaker")
            or any(payload.get(key) for key in ("action_kind", "action_subject", "executed_action_ids",
                                                "item_handovers", "available_actions", "available_checks"))):
        return False
    return True


def _gm_evidence_spans(text):
    """공개 원문의 완전한 문장 offset만 읽습니다. 제목은 문장 내용과 분리합니다."""
    from game.engine import SENTENCE_SPLIT
    spans = []
    for line in re.finditer(r"[^\n]+", text):
        header = re.match(r"\s*\[([^\]\n]+)\]\s*", line.group())
        begin = line.start() + (header.end() if header else 0)
        cursor = begin
        for sentence in SENTENCE_SPLIT.split(text[begin:line.end()]):
            sentence = sentence.strip()
            if not sentence:
                continue
            start = text.find(sentence, cursor, line.end())
            if start < 0:
                continue
            end = start + len(sentence)
            spans.append({"start": start, "end": end, "quote": text[start:end],
                          "section": header.group(1) if header else None,
                          "paragraph": line.start()})
            cursor = end
    return spans


def _gm_information_sources(payload, *, source_answer=False):
    """이미 투영된 공개 자료만 작은 후보로 복사합니다. 재검색·원문 로그는 사용하지 않습니다."""
    from evidence import (_EngineScenarioState, _scenario_view_engine, _disclosure_scope_intersection,
                          room_entry_observation_sources)
    from actions import present_world_observation
    viewer = _scenario_view_engine(payload)
    snapshot = payload.get("scenario_disclosure_state")
    trusted = isinstance(snapshot, _EngineScenarioState) and snapshot.get("schema") == "engine_scenario_disclosure_1"
    sources = []

    def add(label, text, kind, **metadata):
        if isinstance(text, str) and text.strip():
            spans = _gm_evidence_spans(text)
            if spans:
                sources.append({"label": label, "text": text, "metadata": {"kind": kind, **metadata},
                                "spans": spans})

    for index, row in enumerate((payload.get("retrieval") or {}).get("scenario_results", []), 1):
        add("S" + str(index), row.get("text"), "provided_public_rag",
            **{key: value for key, value in (row.get("metadata") or {}).items()
               if key in {"card_id", "retrieved_card_id", "public_card_id", "authority"}})
    if source_answer:
        # 직접 정보 API의 검색 상태·필터용 viewer는 현재 장면의 관측이 아닙니다.
        return sources
    scene = payload.get("scene_context") or {}
    if trusted and viewer is not None and scene.get("room_id") == viewer.s.room:
        room = viewer.c.rooms.get(viewer.s.room, {})
        public = present_world_observation(viewer, room.get("look_text", ""), source_kind="room")
        observation = _disclosure_scope_intersection(scene.get("observation"), public)
        add("O1", observation, "current_public_observation", room_id=viewer.s.room,
            room_name=scene.get("room_name") if scene.get("room_name") == viewer.c.room_name(viewer.s.room) else None)
    for index, row in enumerate(room_entry_observation_sources(payload, include_choice_says=True), 1):
        metadata = deepcopy(row["metadata"])
        kind = metadata.pop("kind")
        add("E" + str(index), "[확인 당시 관찰] " + row["text"], kind, **metadata)
    recent = disclosure_writing_context(payload).get("최근 공개된 대화 근거", [])
    for index, row in enumerate(recent, 1):
        metadata = {key: row[key] for key in ("source_card_id", "source_action_id") if key in row}
        if metadata.get("source_card_id"):
            metadata["card_id"] = metadata["source_card_id"]
        identifier = row.get("source_action_id")
        if trusted and viewer is not None and identifier in viewer.s.done:
            definition = viewer.c.choices.get(identifier, {})
            if isinstance(definition.get("label"), str):
                metadata["source_action_label"] = definition["label"]
        add("D" + str(index), row.get("public_text"), "recent_public_disclosure", **metadata)
    if trusted and viewer is not None:
        records = viewer.s.vars.get("request_disclosures", {})
        records = records if isinstance(records, dict) else {}
        disclosed = [(row["title"], viewer.c.choices[identifier]) for identifier, row in records.items()
                     if isinstance(row, dict) and isinstance(row.get("title"), str)
                     and viewer.c.choices.get(identifier, {}).get("interaction") == "accept"]

        def condition_variables(value):
            if isinstance(value, dict):
                return ({value["var"]} if isinstance(value.get("var"), str) else set()) | set().union(
                    *(condition_variables(child) for child in value.values()))
            if isinstance(value, list):
                return set().union(*(condition_variables(child) for child in value))
            return set()

        for definition in viewer.c.scenes:
            if definition["scene"] > viewer.s.scene:
                continue
            for identifier, quest in definition.get("quest_log", {}).items():
                accepted = bool(quest.get("accepted_when")) and viewer.cond(quest["accepted_when"])
                done = bool(quest.get("completed_when")) and viewer.cond(quest["completed_when"])
                visible = quest.get("visible_when")
                acceptance = condition_variables(quest.get("accepted_when"))
                published = any(title == quest.get("title") and acceptance & {
                    effect["var"] for effect in action.get("effects", []) if isinstance(effect.get("var"), str)}
                    for title, action in disclosed)
                if (not published
                        or visible is not None and not viewer.cond(visible)
                        or visible is None and not (accepted or done)):
                    continue
                for index, step in enumerate(quest.get("steps", []), 1):
                    if step.get("when") and viewer.cond(step["when"]):
                        add("Q" + str(len(sources) + 1), step.get("label"), "completed_public_quest_step",
                            quest_id=identifier, quest_title=quest["title"], step_index=index,
                            scene=definition["scene"], authority="engine_confirmed_public_quest")
    player = payload.get("player_snapshot") or {}
    state = payload.get("engine_snapshot") or payload.get("model_state") or payload.get("game_state") or {}
    inventory = player.get("inventory", state.get("inventory", []))
    if isinstance(inventory, list):
        for index, row in enumerate(inventory, 1):
            if (isinstance(row, dict) and isinstance(row.get("item_name"), str)
                    and type(row.get("quantity")) is int and row["quantity"] >= 0):
                add("I" + str(index), row["item_name"] + ": " + str(row["quantity"]),
                    "current_inventory_name_quantity", item_id=row.get("item_id"))
    return sources


def _flat(text):
    """문장 사이 공백·줄바꿈 차이만 없앤 비교용 문자열입니다. 글자는 그대로 둡니다."""
    return " ".join(text.split())


def _gm_evidence_selection(raw, sources):
    """존재하는 출처의 완전한 문장 span만 승인하며 새 문장을 보완하지 않습니다."""
    from response_guard import unique_json_keys
    accepted, rejected, seen = [], [], set()
    by_id = {row["label"]: row for row in sources}
    try:
        value = json.loads(raw, object_pairs_hook=unique_json_keys)
        if (not isinstance(value, dict) or set(value) != {"evidence"}
                or not isinstance(value["evidence"], list) or len(value["evidence"]) > 4):
            raise ValueError("invalid_evidence_envelope")
        for row in value["evidence"]:
            if (not isinstance(row, dict) or set(row) != {"source_id", "quote"}
                    or not isinstance(row["source_id"], str) or not isinstance(row["quote"], str)):
                rejected.append({"reason": "invalid_evidence_row"})
                continue
            source, quote = by_id.get(row["source_id"]), row["quote"]
            match = None
            if source is not None and quote and len(quote) <= 1200:
                for first in source["spans"]:
                    for last in source["spans"]:
                        if (first["start"] <= last["start"] and first["section"] == last["section"]
                                and first["paragraph"] == last["paragraph"]
                                and _flat(source["text"][first["start"]:last["end"]]) == _flat(quote)):
                            match = (first["start"], last["end"], first["section"])
                            break
                    if match:
                        break
            if match is None:
                rejected.append({"source_id": row["source_id"], "reason": "unknown_source_or_not_complete_exact_span"})
                continue
            key = (row["source_id"], *match)
            if key not in seen:
                accepted.append({"source_id": row["source_id"], "start": match[0], "end": match[1],
                                 "quote": source["text"][match[0]:match[1]], "section": match[2]})
                seen.add(key)
    except (ValueError, TypeError) as error:
        rejected.append({"reason": "invalid_evidence_json", "error_type": type(error).__name__})
    return accepted, rejected


def _generate_gm_information(payload, speaker, *, engine_result=None, source_answer=False):
    """한 번의 선택 요청 뒤 검증된 원문만 기존 블록·진단·취소 경로에 연결합니다."""
    from response_guard import parse_response_blocks
    sources = _gm_information_sources(payload, source_answer=source_answer)
    information_contract = {"scope": "source_answer" if source_answer else "current_public_information",
        "state_authority": _output_state_authority(payload),
        "provided_source_kinds": list(dict.fromkeys(row["metadata"]["kind"] for row in sources)),
        "source_mentions_are_current_presence": False,
        "past_or_conditional_time_is_current_time": False,
        "semantic_relevance_evaluated": False}
    candidates = [{"source_id": row["label"], **deepcopy(row["metadata"]),
                   "sentences": [{"quote": span["quote"], "section": span["section"]} for span in row["spans"]]}
                  for row in sources]
    scope_instruction = (
        " 이번 요청은 실제 엔진 장면이 없는 자료 기반 정보 질문이다. 현재 장소·현장 인물·현재 시각은 확정되지 않았다. "
        "방문 기록·장면 번호·공개 카드 필터용 기본 장소는 현재 관측 근거가 아니다. "
        "자료에 인물이 언급되거나 과거·소문·조건부 설명에 밤이 나와도 현재 그곳에 있거나 지금 밤이라는 뜻이 아니다. "
        "질문이 요구한 관계를 직접 밝히는 문장만 고른다. 인물 소개는 그 인물이 질문한 장소에 지금 있다는 근거가 아니다."
        if source_answer else "")
    model_context = {"sources": candidates}
    if source_answer:
        model_context["answer_contract"] = information_contract
    messages = [{"role": "system", "content": (
        "게임 진행자의 정보 질문에 직접 답하는 공개 근거 문장만 고른다. source_id와 quote만 반환한다. "
        "quote는 한 출처의 sentences에 있는 완전한 문장 하나 또는 같은 section의 연속 문장을 "
        "원문 공백까지 그대로 복사한다. 이름·실행 label·장소는 지시 대상을 이해하는 메타데이터이며 인용할 본문이 아니다. "
        "질문이 넓으면 실제 확인한 구체 관찰을 선택한다. 질문에 없는 원인·목적·과거 사용 이력을 추론하지 않는다. "
        "직접 답할 공개 문장이 없으면 evidence를 빈 배열로 둔다. 새 설명문이나 대사·행동을 만들지 않는다." + scope_instruction)},
        {"role": "system", "content": "이번 정보 질문의 공개 근거\n" + _json_text(model_context)},
        {"role": "user", "content": payload["player_input"]}]
    schema = {"type": "object", "additionalProperties": False, "required": ["evidence"], "properties": {
        "evidence": {"type": "array", "maxItems": 4, "items": {"type": "object", "additionalProperties": False,
            "required": ["source_id", "quote"], "properties": {
                "source_id": {"type": "string", "enum": [row["label"] for row in sources]} if sources else {"type": "string"},
                "quote": {"type": "string", "minLength": 1, "maxLength": 1200}}}}}}
    stages, stream = [], None
    trace = {"response_origin": "model_selected_public_spans", "active_stage": "evidence_selection"}
    try:
        stream = _ResponseStream(payload, engine_result)
        generated = run_generation(messages, max_new_tokens=MAX_NEW_TOKENS, on_text=None, response_format=schema)
        generated.update(stage="evidence_selection", messages=deepcopy(messages), provided_sources=deepcopy(sources))
        stages.append(generated)
        selected, rejected = _gm_evidence_selection(generated["text"], sources)
        if generated.get("done_reason") == "length" or generated.get("output_tokens", 0) >= generated["generation_limit"]:
            selected, rejected = [], rejected + [{"reason": "generation_limit"}]
        empty_text = ("제공된 공개 자료에는 이 질문에 직접 답할 근거가 없습니다." if source_answer
                      else "현재 확인한 내용만으로는 단정하기 어렵다.")
        text_rows = [("[" + row["section"] + "] " if row["section"] else "") + row["quote"]
                     for row in selected] or [empty_text]
        blocks, report = parse_response_blocks(_json_text({"blocks": [
            {"kind": "narration", "speaker_id": None, "text": text} for text in text_rows]}), payload)
        report["public_evidence_selection"] = {"selected": deepcopy(selected), "rejected": rejected,
            "empty": not selected, "authority": "exact_public_sentence_spans", "semantic_relevance_evaluated": False}
        report["information_answer_contract"] = deepcopy(information_contract)
        generated["validation"] = deepcopy(report)
        _raise_if_cancelled(None, inherited_events=_output_stream_cancel_events.get())
        stream.finish(blocks)
        trace["request_trace"] = [{"stage": "evidence_selection", "messages": deepcopy(messages),
                                   "provided_sources": deepcopy(sources), "completed": True}]
        generated["_output_review"] = trace
        result = _result(blocks, generated, generated, stages, report, messages, payload, speaker, sources, messages)
        result.update(source_ids=list(dict.fromkeys(row["source_id"] for row in selected)),
                      selected_source_ids=list(dict.fromkeys(row["source_id"] for row in selected)),
                      sources=[{**deepcopy(next(source for source in sources if source["label"] == row["source_id"])),
                                "quote": row["quote"], "span": {"start": row["start"], "end": row["end"]}} for row in selected],
                      evidence_selection=deepcopy(report["public_evidence_selection"]),
                      information_answer_contract=deepcopy(information_contract))
        return result
    except BaseException as error:
        _attach_output_error(error, messages, messages, payload, stages, trace)
        if stream is not None:
            try:
                stream.fail()
            except BaseException:
                pass
        raise


def generation_for_display(result):
    """공개 요청과 생성 기록만 JSON으로 정리합니다. 사실 정확도 점수는 만들지 않습니다."""
    keys = ("messages", "context_messages", "draft_messages", "review_messages", "blocks", "raw_text", "draft_text",
            "response_origin", "meaning_review", "response_guard", "stage_metrics", "request_trace", "generation_seconds",
             "meaning_review_seconds", "format_repair_seconds", "input_tokens", "output_tokens",
             "meaning_contract", "semantic_accuracy_evaluated", "protected_fact_validation", "protected_fact_fallback",
             "source_flow", "displayed_disclosures", "displayed_disclosure_ids")
    keys += ("output_state_authority", "information_answer_contract", "evidence_selection")
    return _json_text({key: result.get(key) for key in keys})


def load_output_model(pull=False):
    """본문 모델을 준비합니다. LLM="gemini"면 Gemini(키 확인), 아니면 설치된 Ollama 모델 (pull=True일 때만 내려받음)."""
    global output_model, MODEL_NAME
    from ollama_backend import OllamaBackend
    from gemini_backend import GeminiBackend
    if LLM == "gemini":
        MODEL_NAME = GEMINI_MODEL
    started = time.perf_counter()
    current_stage("lock_wait", detail="모델 연결 잠금 대기", model=MODEL_NAME)
    with generation_lock:
        if output_model is None:
            if LLM == "gemini":
                backend = GeminiBackend(GEMINI_MODEL, think=THINK, num_ctx=OLLAMA_NUM_CTX)
            else:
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
    from evidence import project_scenario_handoff
    payload = _with_speaker_whitelist(project_scenario_handoff(read_handoff(value)), npc_name)
    payload["output_state_authority"] = _output_state_authority(payload)
    speaker = output_speaker(payload, npc_name)
    engine_result = engine_result if engine_result is not None else payload.get("engine_result")
    if isinstance(engine_result, dict):
        engine_result = project_scenario_handoff(engine_result)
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
    if _gm_information_turn(payload, speaker, task):
        # 규칙 원문은 기존 한국어 설명·검사 경로에 전달합니다.
        if ((payload.get("user_intent") == "rule_question" or payload.get("intent") == "rule")
                and any(row["text"].strip() for row in payload["retrieval"].get("rule_results", []))):
            payload = {**payload, "response_mode": "rule_explanation"}
            messages, sources = build_messages(payload, history, speaker, engine_result)
            return _generate_main_result(messages, payload, speaker, sources, engine_result)
        return _generate_gm_information(payload, speaker, engine_result=engine_result)
    if _bare_scenario_information_turn(payload, speaker, task, engine_result):
        return _generate_gm_information(payload, speaker, source_answer=True)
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
    from evidence import project_action_scenario_inputs, project_scenario_handoff
    payload, handoff = project_action_scenario_inputs(payload, handoff)
    if isinstance(engine_result, dict):
        engine_result = project_scenario_handoff(engine_result)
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
