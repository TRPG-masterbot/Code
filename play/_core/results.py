def _result(blocks, generated, first, stages, report, messages, payload, speaker, sources, requested):
    """화자별 본문과 기존 API용 문자열, 실제 생성·요청 진단을 함께 반환합니다."""
    seconds = round(sum(row["seconds"] for row in stages), 3)
    trace = generated.get("_output_review") or {}
    meaning_seconds = sum(row["seconds"] for row in stages if row.get("stage") == "semantic_review")
    repair_seconds = sum(row["seconds"] for row in stages if row.get("stage") in {"source_rebuild", "format_repair"})
    text = _blocks_text(blocks)
    result = {"text": text, "blocks": deepcopy(blocks),
        "speech": "\n".join(row["text"] for row in blocks if row["kind"] == "speech"),
        "narration": "\n".join(row["text"] for row in blocks if row["kind"] == "narration"),
        "payload": payload, "player_input": payload.get("player_input", ""),
        "suggestions": [], "response_format": "blocks", "unstructured_text": text,
        "model_generated": bool(stages) and not report.get("neutral_conversation_recovery", False),
        "engine_state_topics": [], "state_claim_topics": [],
        "response_origin": ("neutral_conversation_recovery" if report.get("neutral_conversation_recovery")
                            else trace.get("response_origin", "model_grounded_generation")),
        "meaning_review": deepcopy(trace.get("meaning_review")),
        "raw_text": generated["text"], "draft_text": first["text"], "response_guard": report,
        "source_ids": [], "selected_source_ids": [], "sources": [], "provided_sources": sources,
        "warnings": [issue["message"] for issue in report.get("warnings", [])],
        "status": "format_valid_with_warnings" if report.get("warnings") else "format_valid",
        "seconds": seconds, "generation_seconds": seconds,
        "input_tokens": sum(row["input_tokens"] for row in stages),
        "output_tokens": sum(row["output_tokens"] for row in stages), "stage_metrics": stages,
        "messages": deepcopy(requested), "context_messages": deepcopy(messages),
        "request_trace": deepcopy(trace.get("request_trace", [])),
        "draft_messages": deepcopy(trace.get("draft_messages", [])),
        "reply_to": payload["player_input"],
        "retrieval_query": (payload.get("input_trace") or {}).get("retrieval_query", payload["player_input"]),
        "history_messages": max(0, len(messages) - 4),
        # 기존 review_*에는 실제 후속 요청 비용을 보존하고, 두 종류의 비용도 분리합니다.
        "review_enabled": any(row.get("stage") == "semantic_review" for row in stages),
        "review_seconds": meaning_seconds + repair_seconds,
        "meaning_review_seconds": meaning_seconds, "format_repair_seconds": repair_seconds,
        "review_messages": deepcopy(trace.get("review_messages", [])), "state_reasoning": False,
        "actual_model_calls": len(stages),
        "generation_token_limit": generated.get("generation_limit", MAX_NEW_TOKENS),
        "backend": {**diagnostics_metadata(), "options": deepcopy(first.get("request_options"))},
        "request_options": deepcopy(generated.get("request_options")),
        "versions": _version_metadata()}
    if trace.get("prepared_context") is not None:
        result["prepared_context"] = deepcopy(trace["prepared_context"])
    # 권한 경계와 근거 전달 여부를 기록합니다. 자유 본문의 의미 검증 결과가 아닙니다.
    current = payload.get("engine_result")
    coverage = None
    if (isinstance(current, dict) and current.get("confirmed") is True
            and (payload.get("dialogue_state") or {}).get("phase") == "action_result"):
        _, coverage = _revealed_public_references(payload, current)
    state_authority = _output_state_authority(payload)
    result["output_state_authority"] = deepcopy(state_authority)
    result["authority_boundary"] = {"state_authority": "engine" if state_authority["engine_bound"] else "caller_supplied_state",
        "dialogue_committed_effects": False,
        "public_request": _current_interaction_contract(payload)["public_request"],
        "knowledge_reference_coverage": coverage,
        "scope": "구조화 실행 권한과 자료 전달 범위이며, 대사 내용의 사실 정확도 판정은 아님"}
    # 실제 입력의 사건·시간·전달 방향을 진단에서 다시 볼 수 있게 남깁니다.
    # 이 자료를 주었다는 사실과, 모델의 한국어가 그 의미를 지켰다는 평가는 별개입니다.
    result["meaning_contract"] = _meaning_preservation_context(payload, _utterance_task(payload), sources, current)
    result["source_flow"] = disclosure_source_flow(payload, sources, requested, report)
    result["displayed_disclosures"] = deepcopy(report.get("displayed_disclosures") or [])
    result["displayed_disclosure_ids"] = [row["id"] for row in result["displayed_disclosures"]]
    result["semantic_accuracy_evaluated"] = False
    result["protected_fact_fallback"] = bool(report.get("protected_fact_fallback", False))
    if report.get("protected_fact_fallback"):
        result["response_origin"] = "source_bound_fact_fallback"
    if "protected_fact_validation" in report:
        result["protected_fact_validation"] = deepcopy(report["protected_fact_validation"])
    if isinstance(report.get("npc_evidence_selection"), dict):
        selection = report["npc_evidence_selection"]
        catalog = generated.get("provided_sources") or []
        result.update(response_origin="source_bound_npc_evidence", provided_sources=deepcopy(catalog),
            evidence_selection=deepcopy(selection),
            source_ids=list(dict.fromkeys(row["source_id"] for row in selection["selected"])),
            selected_source_ids=list(dict.fromkeys(row["source_id"] for row in selection["selected"])),
            sources=[{**deepcopy(next(source for source in catalog if source["label"] == row["source_id"])),
                      "quote": row["quote"], "span": {"start": row["start"], "end": row["end"]}}
                     for row in selection["selected"]])
        result["source_flow"] = disclosure_source_flow(payload, catalog, requested, report)
    return result


def _npc_conversation_schema(payload):
    """잡담 답변과 원문 확인 요청을 같은 첫 요청 안에서 구분합니다.

    이 선택은 사실 검증 결과가 아닙니다. 본문이 있으면 기존 화자·언어·블록 검사를
    그대로 적용하고, 원문 확인을 고르면 아직 사용자에게 보여 줄 본문은 없습니다.
    """
    from response_guard import response_blocks_schema
    body = deepcopy(response_blocks_schema(payload)["properties"]["blocks"])
    body["minItems"] = 0  # consult_reference의 빈 목록만 검사 함수에서 허용합니다.
    return {"type": "object", "properties": {
        "mode": {"type": "string", "enum": ["reply", "consult_reference"]}, "blocks": body},
        "required": ["mode", "blocks"], "additionalProperties": False}


def _inspect_npc_conversation(generated, payload, engine_result=None, *, envelope=True):
    """완결·화자와 제한된 사실 계약을 검사합니다. 전체 사실 정확도 평가는 아닙니다."""
    from response_guard import parse_response_blocks, unique_json_keys
    try:
        limit = generated.get("generation_limit", MAX_NEW_TOKENS)
        if generated.get("done_reason") == "length" or generated.get("output_tokens", 0) >= limit:
            raise ValueError("응답이 생성 한도에 도달했습니다.")
        raw = generated["text"]
        if not envelope:
            blocks, report = parse_response_blocks(raw, payload, engine_result)
            blocks, report = _inspect_protected_answer(blocks, report, _protected_answer_contract(payload, engine_result))
            generated["validation"] = deepcopy(report)
            return "reply", blocks, report
        value = json.loads(raw, object_pairs_hook=unique_json_keys)
        if not isinstance(value, dict) or set(value) != {"mode", "blocks"}:
            raise ValueError("대화 응답은 mode와 blocks로 구성해야 합니다.")
        mode = value["mode"]
        if mode == "consult_reference":
            if value["blocks"] != []:
                raise ValueError("원문 확인 요청에는 공개할 대사를 넣지 않습니다.")
            generated["validation"] = {"status": "passed", "issues": [], "warnings": [],
                "hard_issues": [], "scope": "reference_request_envelope_only", "body_generated": False}
            return mode, None, None
        if mode != "reply":
            raise ValueError("대화 응답 mode를 확인할 수 없습니다.")
        blocks, report = parse_response_blocks(_json_text({"blocks": value["blocks"]}), payload, engine_result)
        blocks, report = _inspect_protected_answer(blocks, report, _protected_answer_contract(payload, engine_result))
    except (ValueError, TypeError) as error:
        generated["validation"] = _validation_failure_report(error)
        raise
    generated["validation"] = deepcopy(report)
    return mode, blocks, report


def _generate_npc_conversation(payload, history, speaker, *, engine_result=None, cancel_event=None):
    """현재 대화에 먼저 답하고, 필요할 때만 전달받은 원문을 확인합니다.

    새로운 검색·분류 모델이나 의미 검토 모델은 호출하지 않습니다. 사실 질문은
    첫 요청부터 팀 RAG 원문을 확인하고 잡담은 실제 대화로 먼저 답합니다. 형식 복구도 같은
    두 요청 예산에 포함하므로 세 번째 자동 요청은 없습니다. 중간 선택·실패 본문은
    화면에 보내지 않으며, 실제 요청별 입력·출처·비용은 진단 사본으로 보존합니다.
    """
    from response_guard import response_blocks_schema
    # 연결부에서 사실 질문이나 진행 설명으로 정한 입력은 원문 확인을 생략할 수 없습니다.
    # 분류 결과가 없는 외부 직접 호출도 원문을 먼저 제시하는 쪽으로 처리합니다.
    required = _reference_requested(payload)
    if required:
        messages, sources = build_npc_conversation_messages(payload, history, speaker,
            include_reference=True, engine_result=engine_result)
        blocks, generated, first, stages, report, requested = _generate_public(
            messages, payload, speaker, engine_result=engine_result, cancel_event=cancel_event,
            provided_sources=sources)
        stages[0]["stage"] = "reference_answer"
        generated["_output_review"] = {"response_origin": "model_required_reference",
            "draft_messages": deepcopy(messages), "review_messages": [],
            "request_trace": [{"stage": row["stage"], "messages": deepcopy(row.get("messages", [])),
                "provided_sources": deepcopy(row.get("provided_sources", [])), "completed": True}
                for row in stages]}
        result = _result(blocks, generated, first, stages, report, messages,
            payload, speaker, sources, requested)
        result["history_messages"] = max(0, len(messages) - 3)
        return result
    messages, sources = build_npc_conversation_messages(payload, history, speaker,
        include_reference=False, engine_result=engine_result)
    first_messages = deepcopy(messages)
    requested, actual_sources, stages, stream = messages, sources, [], None
    trace = {"response_origin": "model_conversation", "draft_messages": deepcopy(messages),
        "review_messages": [], "request_trace": [], "active_stage": None,
        "meaning_review": {"verdict": "not_performed", "issues": [], "model_assisted": False,
            "scope": "conversation_reference_selection_and_format_only", "draft_format_error": None}}

    def request(stage, sent, provided, schema, *, repair=False, sample=False):
        nonlocal requested, actual_sources
        if len(trace["request_trace"]) >= 2:
            raise OutputFormatError("자동 대화 요청 한도에 도달했습니다.")
        requested, actual_sources = sent, provided
        trace["active_stage"] = stage
        row = {"stage": stage, "messages": deepcopy(sent), "provided_sources": deepcopy(provided),
               "completed": False}
        trace["request_trace"].append(row)
        options = {"on_text": None, "cancel_event": cancel_event, "response_format": schema}
        if repair:
            options["sample"] = sample
        generated = run_generation(sent, **options)
        generated["stage"] = stage
        generated["messages"] = deepcopy(sent)
        generated["provided_sources"] = deepcopy(provided)
        stages.append(generated)
        row["completed"] = True
        trace["active_stage"] = None
        return generated

    try:
        stream = _ResponseStream(payload, engine_result)
        first = generated = request("conversation", messages, sources, _npc_conversation_schema(payload))
        try:
            mode, blocks, report = _inspect_npc_conversation(generated, payload, engine_result)
            if mode == "reply":
                _reject_repeat(blocks, payload, history)   # 첫 초안만 검사합니다.
        except (ValueError, TypeError) as error:
            # 잘못된 초안이나 그 오류 문장을 사실로 다시 주입하지 않습니다. 기존 원문과
            # 최신 실제 입력으로 한 번만 다시 작성하고 남은 확인 요청은 허용하지 않습니다.
            trace["meaning_review"]["draft_format_error"] = str(error)
            protected = _protected_answer_contract(payload, engine_result)
            repair_reference = bool(payload.get("fact_scope") != "conversation" or required
                or pending_disclosures(payload) or payload.get("needs_state") is True
                or payload.get("needs_services") is True or protected.get("required_periods")
                or protected.get("required_public_quotes"))
            messages, sources = build_npc_conversation_messages(payload, history, speaker,
                include_reference=repair_reference, engine_result=engine_result)
            repair, repair_budget = _format_repair_messages(messages, error)
            first["validation"]["repair_prompt_budget"] = deepcopy(repair_budget)
            trace["response_origin"] = "model_conversation_format_repair"
            generated = request("format_repair", repair, sources, response_blocks_schema(payload), repair=True,
                sample=_repeated(error))
            try:
                _, blocks, report = _inspect_npc_conversation(generated, payload, engine_result, envelope=False)
                if _repeated(error):
                    blocks = _drop_repeat(blocks, payload, history)
            except (ValueError, TypeError) as error:
                _raise_if_cancelled(cancel_event, inherited_events=_output_stream_cancel_events.get())
                fallback = _protected_answer_fallback(payload, _protected_answer_contract(payload, engine_result),
                    engine_result)
                if fallback is None:
                    raise OutputFormatError("응답의 블록·화자·언어와 보호 사실을 확인할 수 없습니다.",
                        generated["text"], _validation_failure_report(error)) from error
                blocks, report = fallback
        else:
            if mode == "consult_reference":
                messages, sources = build_npc_conversation_messages(payload, history, speaker,
                    include_reference=True, engine_result=engine_result)
                trace["response_origin"] = "model_reference_answer"
                generated = request("reference_answer", messages, sources, response_blocks_schema(payload))
                try:
                    _, blocks, report = _inspect_npc_conversation(generated, payload, engine_result, envelope=False)
                except (ValueError, TypeError) as error:
                    fallback = _protected_answer_fallback(payload, _protected_answer_contract(payload, engine_result), engine_result)
                    if fallback is None:
                        raise OutputFormatError("원문 확인 뒤 응답의 블록·화자·언어와 보호 사실을 확인할 수 없습니다.",
                            generated["text"], _validation_failure_report(error)) from error
                    blocks, report = fallback
        generated["_output_review"] = trace
        stream.finish(blocks)
        result = _result(blocks, generated, first, stages, report, first_messages,
            payload, speaker, actual_sources, requested)
        # 이 경로는 공통·참고 system 2개와 현재 user 1개를 사용합니다.
        result["history_messages"] = max(0, len(first_messages) - 3)
        return result
    except BaseException as error:
        _attach_output_error(error, requested, first_messages, payload, stages, trace)
        error.request_trace = deepcopy(trace["request_trace"])
        error.provided_sources = deepcopy(actual_sources)
        error.response_origin = trace["response_origin"]
        if stream is not None:
            try:
                stream.fail()
            except BaseException:
                pass  # 후속 화면 알림 실패보다 원래 오류·취소를 보존합니다.
        raise


def _prepared_opening(payload, speaker, sources, *, engine_result=None, cancel_event=None, force_prepared=False):
    """첫 인사의 원본 연결을 확인하고 짧은 준비 문구를 표시합니다.

    카드 ID·공개 이름·원문 해시가 모두 일치해야 합니다. 다음 안내는 화면의
    현재 목표와 선택지로 연결하고, 첫 인사에는 모델 요청·토큰·생성 시간이 0입니다.
    """
    from response_guard import parse_response_blocks
    if pending_disclosures(payload):
        # 동시에 새 지식이 공개됐다면 인사 문구로 대신 끝내지 않습니다.
        # 필수 본문 슬롯을 가진 일반 생성 경로가 인사와 실제 내용을 함께 씁니다.
        return None
    task = _utterance_task(payload)
    if not (task["mode"] == "npc_dialogue" and task["phase"] == "first_contact"
            and task["input_kind"] == "action"):
        return None
    # 준비된 인사는 마을의 첫 장면 문구입니다. 후반에서 처음 말을 건다면
    # 실제 현재 장면과 검색 근거로 대화를 만들고 옛 의뢰 인사를 재생하지 않습니다.
    scene = (payload.get("game_state") or {}).get("scene")
    if type(scene) is int and scene > 1:
        return None
    stream = None
    trace = {"response_origin": "prepared_opening", "draft_messages": [], "review_messages": [],
        "active_stage": "prepared_opening", "meaning_review": {"verdict": "not_performed", "issues": [],
            "scope": "prepared_opening_source_identity_and_format_only", "model_assisted": False,
            "draft_format_error": None}}
    try:
        _raise_if_cancelled(cancel_event)
        identifier, name = task["speaker"]["speaker_id"], task["speaker"]["name"]
        registry = globals().get("OPENING_LINES")
        prepared = registry.get(identifier) if isinstance(registry, dict) else None
        rows = [row for row in payload["retrieval"].get("scenario_results", [])
            if (row.get("card_id") or (row.get("metadata") or {}).get("card_id")) == identifier]
        texts = {row.get("text") for row in rows if isinstance(row.get("text"), str)}
        profile = payload.get("speaker_profile") or {}
        if not texts and profile.get("speaker_id") == identifier and isinstance(profile.get("public_text"), str):
            # 행동 문구에 이름이 없어 검색에 인물 카드가 안 걸려도, 함께 넘어온 화자 원문으로 확인합니다.
            texts = {profile["public_text"]}
        if not identifier or len(texts) != 1 or not isinstance(prepared, dict):
            raise OutputFormatError("현재 NPC의 원본 카드와 연결된 첫 인사 문구가 필요합니다.")
        source_hash = hashlib.sha256(next(iter(texts)).encode("utf-8")).hexdigest()
        if (prepared.get("name") != name or prepared.get("source_text_sha256") != source_hash
                or not isinstance(prepared.get("text"), str) or not prepared["text"].strip()):
            raise OutputFormatError("현재 NPC의 카드 원문이 준비된 첫 인사와 다릅니다. 첫 인사를 확인해 주세요.")
        # 첫 인사는 모두 원본에 연결해 준비한 문구를 씁니다. 다음 대상 안내는
        # 현재 해금 상태의 UI가 맡고, 이후 실제 질문과 수락 반응은 모델이 생성합니다.
        stream = _ResponseStream(payload, engine_result)
        raw = _json_text({"blocks": [{"kind": "speech", "speaker_id": identifier, "text": prepared["text"]}]})
        try:
            blocks, report = parse_response_blocks(raw, payload, engine_result)
        except (ValueError, TypeError) as error:
            raise OutputFormatError("준비된 첫 인사의 화자·본문 형식을 확인할 수 없습니다.") from error
        _raise_if_cancelled(cancel_event)
        stream.finish(blocks)
        trace["active_stage"] = None
        trace["prepared_context"] = {"speaker_id": identifier, "source_text_sha256": source_hash}
        empty_generation = {"text": "", "seconds": 0, "input_tokens": 0, "output_tokens": 0,
            "generation_limit": 0, "request_options": None, "_output_review": trace}
        return _result(blocks, empty_generation, empty_generation, [], report, [], payload,
            speaker, sources, [])
    except BaseException as error:
        _attach_output_error(error, [], [], payload, [], trace)
        if stream is not None:
            try:
                stream.fail()
            except BaseException:
                pass
        raise


def _prepared_confirmed_interaction(payload, speaker, sources, *, engine_result=None, emit_stream=True):
    """GM의 확정 관찰·전투 결과는 이미 공개된 사건 그대로 표시합니다.

    대사나 사건을 새로 만들지 않으며 엔진 효과도 실행하지 않습니다. NPC의
    직접 대사·노래는 생성 경로를 유지합니다. 확정된 결과를 다시 쓰다가 생기는
    죽음/도주 모순과 플레이어의 임의 독백, 단순 기록의 생성 대기를 줄입니다.
    """
    if not isinstance(engine_result, dict) or engine_result.get("confirmed") is not True:
        return None
    task = _utterance_task(payload)
    if task["phase"] != "action_result":
        return None
    obligations = pending_disclosures(payload)
    if not obligations:
        return None
    if task["mode"] == "npc_dialogue" and all(row.get("kind") == "executed_outcome" for row in obligations):
        # 침묵·거절 등 이미 실행된 관찰을 NPC의 새 자기 설명으로 바꾸지 않습니다.
        # 화면의 화자 형식만 전환하며 원본 입력과 엔진 상태는 수정하지 않습니다.
        payload = deepcopy(payload)
        payload["response_mode"] = "scene_dialogue"
    elif task["mode"] != "scene_dialogue":
        return None
    from response_guard import parse_response_blocks
    raw = _json_text({"deliveries": {row["id"]: {"kind": "narration", "speaker_id": None,
                          "text": row["public_text"]} for row in obligations}, "blocks": []})
    blocks, report = parse_response_blocks(raw, payload, engine_result)
    for row in report.get("displayed_disclosures", []):
        row["verification"] = "exact_public_source_or_confirmed_event"
    report["scope"] = "exact_public_observation_and_confirmed_outcome_display"
    unique, seen = [], set()
    for block in blocks:
        if block["text"] not in seen:
            unique.append(block); seen.add(block["text"])
    trace = {"response_origin": "engine_confirmed_observation", "draft_messages": [],
             "review_messages": [], "request_trace": []}
    empty = {"text": raw, "seconds": 0, "input_tokens": 0, "output_tokens": 0,
             "generation_limit": 0, "request_options": None, "_output_review": trace}
    if emit_stream:
        stream = _ResponseStream(payload, engine_result)
        stream.finish(unique)
    return _result(unique, empty, empty, [], report, [], payload, speaker, sources, [])


def _prepare_action_result_payload(payload, *, handoff=None, engine_result=None, use_team_handoff=True):
    """역할·행동·엔진 자료의 공유 읽기 경계. 검색/모델/상태 변경은 하지 않습니다."""
    if not isinstance(payload, dict):
        raise TypeError("행동 결과는 dict여야 합니다.")
    caller = deepcopy(payload)
    confirmed = validate_engine_result(engine_result if engine_result is not None else caller.get("engine_result"))
    original = (handoff if handoff is not None else caller.get("input_handoff")) if use_team_handoff else None
    if use_team_handoff and original is None and ("retrieval" in caller or "retrieved_context" in caller):
        original = caller
    if original is not None:
        prepared = read_handoff(original)
        evidence_status = "team_handoff"
    else:
        state = caller.get("engine_snapshot") or confirmed.get("state_after") or caller.get("game_state") or {}
        prepared = read_handoff({"player_input": caller.get("player_input"), "game_state": _engine_data(state),
            "retrieval": {"rule_results": [], "scenario_results": [], "memory_results": []}})
        evidence_status = "engine_only_no_input_handoff"
    # 실행 시점의 역할·수치만 별도로 연결합니다. 지식·카드 본문은 I3에서만 받습니다.
    for key in ("npc_name", "actor_context", "speaker_id", "allowed_speakers", "dialogue_state",
                "response_mode", "action_kind", "movement_scene", "interaction_context",
                "story_progression", "confirmed_offer", "needs_information", "reference_required", "turn_intent",
                "scene_context", "player_snapshot", "engine_snapshot", "model_state", "available_actions", "dialogue_affordances",
                "progression_options", "participant_roles", "action_subject", "executed_action_ids",
                "engine_delta", "item_handovers", "disclosure_obligations", "speaker_profile", "quest_context", "world_policy",
                "place_events"):
        if key in caller:
            prepared[key] = _engine_data(caller[key])
    phase = deepcopy(prepared.get("dialogue_state") or {})
    if not isinstance(phase, dict):
        raise ValueError("dialogue_state는 객체여야 합니다.")
    phase.setdefault("phase", "action_result")
    prepared["dialogue_state"] = phase
    prepared["engine_result"] = confirmed
    prepared = _with_speaker_whitelist(prepared)
    prepared = _with_action_speaker_scope(prepared, confirmed)
    speaker = output_speaker(prepared)
    if not isinstance(prepared.get("player_input"), str) or not prepared["player_input"].strip():
        raise ValueError("실행한 행동의 문구가 필요합니다.")
    return caller, prepared, speaker, evidence_status


def prepare_confirmed_interaction(payload):
    """검색·생성·상태 변경 없이 엔진의 확정 공개 관찰을 표시할 수 있는지 확인한다.

    일반 NPC 대사와 노래는 None을 반환해 원래 검색/생성 경로를 유지한다.
    반환 자료의 근거는 호출자가 준 이번 엔진 사건·공개 의무이며 과거 대사가 아니다.
    """
    if not isinstance(payload, dict):
        raise TypeError("행동 결과는 dict여야 합니다.")
    if not isinstance(payload.get("engine_result"), dict) or payload["engine_result"].get("confirmed") is not True:
        return None
    caller, prepared, speaker, _ = _prepare_action_result_payload(payload, use_team_handoff=False)
    confirmed = prepared["engine_result"]
    if confirmed.get("confirmed") is not True:
        return None
    result = _prepared_confirmed_interaction(prepared, speaker, [],
                                             engine_result=confirmed, emit_stream=False)
    if result is not None:
        result["evidence_status"] = "engine_only_no_search"
        result["retrieval_skipped"] = True
    return result


def _generate_main_result(messages, payload, speaker, sources, engine_result=None):
    """공통 생성·형식 검사와 원문이 확인된 첫 인사의 오류 복구를 연결합니다."""
    try:
        blocks, generated, first, stages, report, requested = _generate_public(messages, payload,
            speaker, engine_result=engine_result, provided_sources=sources)
    except OutputFormatError as error:
        # 안내 대사의 생성 형식이 끝내 잘못돼도 만남 자체를 막지 않습니다.
        # 복구 문구는 기존 첫 인사와 같은 원문 ID·해시 검사를 통과해야 합니다.
        fallback = _prepared_opening(payload, speaker, sources,
            engine_result=engine_result, force_prepared=True)
        if fallback is None:
            raise
        stages = deepcopy(getattr(error, "stage_metrics", []))
        seconds = round(sum(row.get("seconds", 0) for row in stages), 3)
        fallback.update(response_origin="prepared_opening_after_format_error", stage_metrics=stages,
            actual_model_calls=len(stages), seconds=seconds, generation_seconds=seconds,
            input_tokens=sum(row.get("input_tokens", 0) for row in stages),
            output_tokens=sum(row.get("output_tokens", 0) for row in stages),
            messages=deepcopy(getattr(error, "messages", messages)), context_messages=deepcopy(messages),
            raw_text=getattr(error, "raw_response", ""), draft_text=getattr(error, "draft_response", ""),
            warnings=["첫 안내 생성의 형식 오류로 원문이 확인된 소개 문구를 사용했습니다."])
        return fallback
    task = _utterance_task(payload)
    if task["phase"] == "first_contact" and _story_context(payload).get("first_contact_guidance") is True:
        stages[0]["stage"] = "guided_opening"
        origin = "model_guided_opening"
    elif task["phase"] == "action_result" and isinstance(engine_result, dict) and engine_result.get("confirmed"):
        origin = "model_current_confirmed_action"
    else:
        origin = "model_grounded_generation"
    generated["_output_review"] = {"response_origin": origin, "draft_messages": deepcopy(messages),
        "review_messages": [], "request_trace": [{"stage": row["stage"],
            "messages": deepcopy(row["messages"]), "provided_sources": deepcopy(row["provided_sources"]),
            "completed": True} for row in stages]}
    return _result(blocks, generated, first, stages, report, messages, payload,
        speaker, sources, requested)
