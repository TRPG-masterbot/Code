def _reject_full_source_exposition_copy(text, payload):
    """원문 설명 전체의 단순 복사만 찾습니다. 뜻이나 재작성의 정확도는 판정하지 않습니다.

    인용문만으로 구성된 원문은 그대로 허용합니다. GM 서술에는 적용하지 않으며,
    개별 인물의 이름·금지 표현·노래 가사를 비교하는 별도 규칙은 만들지 않습니다.
    """
    sources = [row.get("text") for row in (payload.get("retrieval") or {}).get("scenario_results", [])
               if isinstance(row, dict)]
    sources += [row.get("public_text") or row.get("source_text") for row in payload.get("disclosure_obligations", [])
                if isinstance(row, dict)]
    profile = payload.get("speaker_profile") or {}
    if isinstance(profile, dict):
        sources.append(profile.get("public_text"))
    normalize = lambda value: re.sub(r"[\W_]+", "", value)
    actual = normalize(text)
    for source in sources:
        if not isinstance(source, str) or not source.strip():
            continue
        value = source.strip()
        quoted_only = ((value[0], value[-1]) in {('"', '"'), ("'", "'"), ("“", "”"), ("‘", "’")}
                       and value.count(value[0]) <= (2 if value[0] == value[-1] else 1))
        if not quoted_only and actual == normalize(value):
            error = _rejected_response("source_exposition_copy",
                "근거의 설명문 전체를 복사했습니다. 인용 본문은 유지하고 현재 화자의 실제 발언으로 재구성하세요.")
            error.guard_report["scope"] = "response_structure_and_full_source_copy_only"
            raise error


# 출력 실행 보조 함수: 노트북과 같은 전역 공간에서 원본 본문을 실행합니다.
# 출력 — 배준호 · 마지막 수정: 2026-12-18 09:58 (한국시간)

"""현재 확인된 사실을 근거로 대사와 장면을 생성합니다.

첫 인사는 원본과 연결된 준비 문구를 유지합니다. 게임 화면의 확정 수락·검증된 물품 전달·결제는
컨트롤러가 영수증을 직접 표시하며 본문 모델을 부르지 않습니다. 이 저수준 생성 API를
직접 호출하면 모델이 답할 수 있습니다. 일반 대화와 새 지식 설명은 모델이 생성합니다. 실행 사실은 엔진에서 읽고
이전 생성 문장을 현재 사건의 근거로 재사용하지 않습니다. 형식 검사와 실제
생성 비용은 기록하며, 그 검사를 사실 정확도 점수로 표시하지 않습니다.
"""


def _prompt_characters(messages):
    """요청 크기 제한용 문자 수입니다. 실제 입력 토큰 수는 Ollama 응답에서 받습니다."""
    return len(_json_text(messages))


def generate_answer(messages, max_new_tokens=MAX_NEW_TOKENS, sample=True):
    """짧은 분류·매핑 등 문자열이 필요한 기존 호출의 연결 함수입니다."""
    return run_generation(messages, max_new_tokens=max_new_tokens, sample=sample)["text"]


OUTPUT_POLICY = {"first_contact": "source_bound_prepared", "confirmed_acceptance_and_handover": "controller_receipt_display",
                 "critical_transaction_model_requests": 0,
                 "critical_transaction_scope": "PlaySession_confirmed_acceptance_and_validated_transfer_payment_receipts",
                 "direct_action_api_may_generate": True, "ordinary_dialogue": "model_generated",
                 "free_dialogue": "explicit_information_route_then_optional_reference", "automatic_semantic_judge": False,
                 "ordinary_npc_max_model_requests": 2}


class OutputFormatError(ValueError):
    def __init__(self, message, raw_response="", guard_report=None):
        super().__init__(message)
        self.raw_response = raw_response
        self.guard_report = deepcopy(guard_report)


def _validation_failure_report(error):
    """예외가 된 검사 이유도 정상 응답의 검사 기록과 같은 모양으로 보관합니다."""
    report = getattr(error, "guard_report", None)
    if isinstance(report, dict):
        return deepcopy(report)
    issue = {"code": "invalid_response", "message": str(error), "severity": "error"}
    return {"status": "rejected", "issues": [issue], "warnings": [], "hard_issues": [issue],
            "scope": "format_and_language_only"}


def _format_repair_instruction(error):
    """오류 본문을 설정으로 재사용하지 않고, 블록 위치와 검사 이유만 알립니다."""
    report = _validation_failure_report(error)
    # 잘못 생성된 문장 자체를 새 근거처럼 다시 주지 않습니다.
    fields = {"code", "message", "topic", "required_value", "field", "source_id", "path"}
    issues = [{key: value for key, value in row.items() if key in fields}
              for row in report["hard_issues"]]
    return ("같은 원문과 허용 화자를 유지하고 아래 응답 계약의 실패 항목을 한 번 고쳐 주세요. "
            "사건·대상·기간의 연결과 미확인 상태를 유지하세요. 행동 실패는 인물 지식의 상실이 아닙니다. "
            "NPC 직접 대사와 GM의 3인칭 관찰을 구분하고 완결된 한국어 blocks JSON을 반환하세요. "
            "검사 결과: " + _json_text(issues))


def _format_repair_messages(messages, error):
    """원래 근거·질문은 보존하고 추가 교정 안내만 입력 한도에 맞춥니다."""
    original = _prompt_characters(messages)
    budget = {"original_characters": original, "max_characters": MAX_INPUT_CHARACTERS}
    if original > MAX_INPUT_CHARACTERS:
        failure = ValueError("교정에 필요한 원문 자료가 입력 한도를 넘었습니다. "
                             f"원문 {original}자 / 한도 {MAX_INPUT_CHARACTERS}자")
        failure.repair_prompt_budget = budget
        raise failure from error
    instructions = [
        ("full", _format_repair_instruction(error)),
        ("compact", "기존 공개 근거·허용 화자·현재 질문을 유지하고 설명을 줄여 "
                    "생성 한도 안에 완결된 한국어 blocks JSON을 반환하세요."),
        ("minimal", "같은 근거로 짧고 완결된 한국어 blocks JSON을 반환하세요."),
    ]
    for mode, content in instructions:
        repair = deepcopy(messages)
        repair.insert(max(0, len(repair) - 1), {"role": "system", "content": content})
        size = _prompt_characters(repair)
        if mode == "full":
            budget["full_repair_characters"] = size
        if size <= MAX_INPUT_CHARACTERS:
            break
    else:
        # 원문 자체가 한도에 맞으면 근거를 지우거나 JSON을 자르지 않고
        # 같은 응답 계약으로 한 번만 재생성합니다.
        repair, size, mode = deepcopy(messages), original, "original"
    budget.update(mode=mode, requested_characters=size,
        reason=("전체 교정 안내가 입력 한도 안에 있습니다." if mode == "full" else
                "추가 안내 공간이 없어 원문 요청과 응답 계약으로 다시 생성합니다." if mode == "original" else
                "전체 교정 안내가 입력 한도를 넘어 추가 안내만 줄였습니다."))
    current_stage("format_repair", detail=budget["reason"], repair_prompt_budget=deepcopy(budget))
    return repair, budget


def _blocks_text(blocks):
    """기존 문자열 소비자를 위한 표시 집계이며 구조화 원본은 blocks에 남습니다."""
    return "\n\n".join(("**" + row["speaker"] + "**\n" if row["kind"] == "speech" else "")
                        + row["text"] for row in blocks)


class _ResponseStream:
    """닫힌 블록의 구조·화자를 확인한 뒤 누적 목록을 화면으로 보냅니다.

    미완성 JSON은 숨기며 chunk에는 지금까지 확인한 blocks 전체가 들어갑니다.
    블록 내부의 글자 스트림이나 문장별 사실 검증을 뜻하지 않습니다.
    """
    def __init__(self, payload, engine_result=None):
        from response_guard import allowed_speaker_map, response_requirements
        self.payload, self.engine_result = payload, engine_result
        self.allowed = allowed_speaker_map(payload)
        self.max_blocks = response_requirements(payload)["max_blocks"]
        self.turn_id = secrets.token_urlsafe(12)
        self.enabled = _output_stream_sink.get() is not None
        self.restart()

    def packet(self, event, blocks=None, block_id=None):
        rows = self.blocks if blocks is None else blocks
        return {"event": event, "turn_id": self.turn_id, "blocks": deepcopy(rows),
                "block_id": block_id, "text": _blocks_text(rows),
                "speaker": "", "kind": "structured_blocks"}

    def restart(self):
        self.blocks, self.hold = [], False
        _emit_output_stream(self.packet("start"))

    def update(self, text):
        if not self.enabled or self.hold:
            return
        # JSON 본문이나 미완성 문자열은 보내지 않고 닫힌 블록만 읽습니다.
        prefix = re.match(r'\s*\{\s*"blocks"\s*:\s*\[', text)
        if prefix is None:
            return
        from response_guard import validate_response_block, unique_json_keys
        decoder, position, index = json.JSONDecoder(object_pairs_hook=unique_json_keys), prefix.end(), 0
        while index < self.max_blocks:
            while position < len(text) and text[position].isspace():
                position += 1
            if position >= len(text) or text[position] == "]":
                return
            try:
                row, position = decoder.raw_decode(text, position)
            except ValueError:
                return  # 다음 조각에서 블록이 완성될 수 있습니다.
            if index >= len(self.blocks):
                try:
                    block = validate_response_block(row, self.allowed, self.payload, self.engine_result)
                except ValueError:
                    self.hold = True
                    return
                self.blocks.append(block)
                _emit_output_stream(self.packet("chunk", block_id=index))
            index += 1
            while position < len(text) and text[position].isspace():
                position += 1
            if position >= len(text) or text[position] != ",":
                return
            position += 1

    def finish(self, blocks):
        self.blocks = deepcopy(blocks)
        _emit_output_stream(self.packet("end", block_id=len(blocks) - 1))

    def fail(self):
        self.blocks = []
        _emit_output_stream(self.packet("error"))


def _attach_output_error(error, requested, messages, payload, stages, trace):
    """오류·취소에서도 완료된 요청과 실제 미완료 단계를 구분해 보존합니다."""
    error.messages = deepcopy(requested)
    error.context_messages = deepcopy(messages)
    error.draft_messages = deepcopy(trace.get("draft_messages", []))
    error.review_messages = deepcopy(trace.get("review_messages", []))
    error.meaning_review = deepcopy(getattr(error, "meaning_review", trace.get("meaning_review")))
    error.reply_to = payload["player_input"]
    error.retrieval_query = (payload.get("input_trace") or {}).get("retrieval_query", payload["player_input"])
    error.stage_metrics = deepcopy(stages)
    error.validation_attempts = [deepcopy(row["validation"]) for row in stages if "validation" in row]
    if not isinstance(getattr(error, "guard_report", None), dict) and error.validation_attempts:
        error.guard_report = deepcopy(error.validation_attempts[-1])
    error.active_stage = trace.get("active_stage")
    error.backend = diagnostics_metadata()
    if stages:
        error.backend["options"] = deepcopy(stages[0].get("request_options"))
        error.raw_response = stages[-1].get("text", "")
        error.draft_response = stages[0].get("text", "")
    error.versions = _version_metadata()


def _protected_answer_contract(payload, engine_result=None, sources=None):
    """같은 현재 공개 자료로 모든 생성 경로의 제한된 사실 계약을 만듭니다."""
    from evidence import answer_contract
    if sources is None:
        _, sources = build_context(payload)
    meaning = _meaning_preservation_context(payload, _utterance_task(payload), sources, engine_result)
    return answer_contract(payload, meaning, pending_disclosures(payload))


def _inspect_protected_answer(blocks, report, protected):
    """구조 검사와 별개로 명시한 보호 항목만 검사합니다. 전체 의미 평가는 아닙니다."""
    from evidence import inspect_answer
    from response_guard import ResponseValidationError
    checked = inspect_answer(blocks, protected)
    report["protected_fact_validation"] = checked
    if checked["issues"]:
        issues = [{**row, "severity": "error"} for row in checked["issues"]]
        raise ResponseValidationError({"status": "rejected", "issues": issues,
            "hard_issues": issues, "warnings": [], "scope": protected["scope"],
            "protected_fact_validation": checked, "semantic_accuracy_evaluated": False})
    return blocks, report


def _protected_answer_fallback(payload, protected, engine_result=None, *, conversation_recovery=False):
    """교정 실패 뒤 실제 원문 사실·인용만 복구합니다. 전달할 내용이 없으면 실패를 유지합니다."""
    from evidence import fact_only_text
    from response_guard import parse_response_blocks, response_requirements
    requirements, obligations = response_requirements(payload), pending_disclosures(payload)
    if requirements["mode"] != "npc_dialogue":
        return None
    quote_map = {}
    for quote in protected.get("required_public_quotes", []):
        quote_map.setdefault(quote["disclosure_id"], []).append(quote["text"])
    if obligations and all(row["id"] in quote_map for row in obligations):
        value = {"deliveries": {row["id"]: {"kind": "speech", "speaker_id": requirements["target_speaker_id"],
            "text": "\n".join('“' + quote + '”' for quote in quote_map[row["id"]])}
            for row in obligations}, "blocks": []}
    elif not obligations and (text := fact_only_text(protected)):
        value = {"blocks": [{"kind": "speech", "speaker_id": requirements["target_speaker_id"], "text": text}]}
    else:
        return None
    blocks, report = parse_response_blocks(_json_text(value), payload, engine_result)
    blocks, report = _inspect_protected_answer(blocks, report, protected)
    report["protected_fact_fallback"] = True
    return blocks, report


def _npc_epistemic_selection_allowed(payload, error, protected):
    """계속되는 NPC 사실 대화의 제한된 출처·사건·역할 보호 오류를 두 번째 선택으로 보낸다."""
    task = _utterance_task(payload)
    codes = {row.get("code") for row in _validation_failure_report(error).get("issues", [])}
    return (task["mode"] == "npc_dialogue" and task["phase"] == "continue" and task["input_kind"] == "speech"
        and payload.get("fact_scope") == "world" and not pending_disclosures(payload)
        and payload.get("needs_state") is not True and payload.get("needs_services") is not True
        and not protected.get("required_periods") and not protected.get("required_public_quotes")
        and not protected.get("unestablished_simultaneity_question")
        and bool(codes) and codes <= {"unsupported_first_person_witness", "unsupported_missing_event_overlap",
            "unsupported_event_causation", "unsupported_objective_limit", "unsupported_personal_event",
            "request_performer_reversal"})


def _npc_epistemic_selection_request(payload, sources, protected, engine_result=None):
    """이번에 제공한 RAG와 별도 프로필 원문만 선택 후보로 구성한다."""
    catalog = []
    for source in sources or []:
        if isinstance(source.get("text"), str):
            metadata = source.get("metadata") or {}
            catalog.append({"label": source["label"], "text": source["text"],
                "metadata": {key: deepcopy(metadata[key]) for key in ("card_id", "authority", "kind") if key in metadata}})
    meaning = _meaning_preservation_context(payload, _utterance_task(payload), sources or [], engine_result)
    for profile in meaning.get("profile_sources", []):
        catalog.append({"label": profile["source_id"], "text": profile["text"],
            "metadata": {"kind": "speaker_profile", "authority": "speaker_profile",
                         "card_id": profile.get("card_id"), "text_sha256": profile.get("text_sha256")}})
    catalog = [{**source, "spans": _gm_evidence_spans(source["text"])} for source in catalog]
    catalog = [source for source in catalog if source["spans"]]
    units = (protected.get("epistemic_sources") or {}).get("units") or []
    candidates = [{"source_id": source["label"], **deepcopy(source["metadata"]),
        "sentences": [{"quote": span["quote"], "section": span["section"]} for span in source["spans"]],
        "knowledge": [deepcopy(unit) for unit in units if unit.get("source_id") == source["label"]]}
        for source in catalog]
    messages = [{"role": "system", "content": (
        "현재 NPC가 전할 수 있는 원문 가운데 이번 질문에 관련된 문장만 고른다. "
        "support와 evidence를 반환한다. support는 direct(질문한 관계를 원문이 직접 명시), "
        "related(관련된 기억·전언만 있음), unavailable(관련 원문 없음) 중 하나다. "
        "evidence의 각 항목에는 source_id와 quote만 쓴다. quote는 한 출처의 완전한 문장 또는 같은 문단·section의 연속 문장을 "
        "공백까지 원문 그대로 복사한다. 직접 답을 확인할 수 없더라도 질문에 관련된 기억·전언이 있으면 "
        "그 한정된 원문을 선택할 수 있다. 기억·전언을 목격·마지막 목격 장소·동시 사건으로 바꾸지 않는다. "
        "같은 장소·시점이 나와도 원문이 연결하지 않은 서로 다른 주체·사건·관계를 연결하지 않는다. 관련 사실만 있으면 related로 구분한다. "
        "질문에 없는 인물 관계·시각·행동을 보충하지 않는다. 관련 원문이 없으면 support=unavailable, evidence=[]를 반환한다. "
        "새 대사·해설이나 앞서 생성된 답변은 반환하지 않는다.")},
        {"role": "system", "content": "현재 NPC의 공개 출처\n" + _json_text({"sources": candidates})},
        {"role": "user", "content": payload["player_input"]}]
    schema = {"type": "object", "additionalProperties": False, "required": ["support", "evidence"], "properties": {
        "support": {"type": "string", "enum": ["direct", "related", "unavailable"]},
        "evidence": {"type": "array", "maxItems": 4, "items": {"type": "object", "additionalProperties": False,
            "required": ["source_id", "quote"], "properties": {
                "source_id": {"type": "string", "enum": [source["label"] for source in catalog]} if catalog else {"type": "string"},
                "quote": {"type": "string", "minLength": 1, "maxLength": 1200}}}}}}
    return messages, catalog, schema


def _npc_epistemic_selection_blocks(generated, payload, sources, protected, engine_result=None):
    """모델의 선택만 검증하고 현재 화자의 명시적 인용으로 표시한다."""
    from response_guard import parse_response_blocks, response_requirements, unique_json_keys
    def reject(reason, rejected=None):
        error = _rejected_response("npc_evidence_selection", "공개 자료의 선택 결과를 확인할 수 없습니다.")
        error.guard_report["npc_evidence_selection"] = {"rejected": rejected or [{"reason": reason}],
            "technical_failure": True, "semantic_relevance_evaluated": False}
        generated["validation"] = deepcopy(error.guard_report)
        raise error
    if (generated.get("done_reason") == "length"
            or generated.get("output_tokens", 0) >= generated.get("generation_limit", MAX_NEW_TOKENS)):
        reject("generation_limit")
    try:
        value = json.loads(generated["text"], object_pairs_hook=unique_json_keys)
        if (not isinstance(value, dict) or set(value) != {"support", "evidence"}
                or value["support"] not in {"direct", "related", "unavailable"}):
            raise ValueError("invalid_selection_envelope")
    except (ValueError, TypeError) as error:
        reject("invalid_selection_json", [{"reason": "invalid_selection_json", "error_type": type(error).__name__}])
    support = value["support"]
    selected, rejected = _gm_evidence_selection(_json_text({"evidence": value["evidence"]}), sources)
    if rejected:
        reject("invalid_evidence", rejected)
    if support == "unavailable" and value["evidence"]:
        reject("inconsistent_support")
    if support != "unavailable" and not selected:
        reject("missing_evidence")
    introduction = ("질문하신 부분은 이 내용만으로 단정할 수 없어요. 관련된 내용은 이렇습니다."
                    if support == "related" else "질문에 관해 전할 수 있는 내용은 이렇습니다.")
    text = (introduction + "\n" + "\n".join(
        ("[" + row["section"] + "] " if row.get("section") else "") + "“" + row["quote"] + "”" for row in selected)
        if selected else "그 질문에 답할 만한 내용은 아직 확인되지 않았어요.")
    target = response_requirements(payload)["target_speaker_id"]
    blocks, report = parse_response_blocks(_json_text({"blocks": [
        {"kind": "speech", "speaker_id": target, "text": text}]}), payload, engine_result)
    blocks, report = _inspect_protected_answer(blocks, report, protected)
    report["npc_evidence_selection"] = {"selected": deepcopy(selected), "rejected": rejected,
        "model_reported_support": support,
        "empty": not selected, "authority": "exact_public_sentence_spans", "semantic_relevance_evaluated": False}
    generated["validation"] = deepcopy(report)
    return blocks, report


def _generate_public(messages, payload, speaker, *, engine_result=None, cancel_event=None, kind="dialogue", provided_sources=None):
    """본문 생성과 최대 1회의 형식 교정을 실행하고 실제 요청·비용을 보존합니다.

    일반 오류와 사용자 취소는 모두 원래 예외로 호출자에게 전달합니다.
    취소된 화면에 오류 알림을 보내다 실패해도 원래 예외와 진단을 덮지 않습니다.
    """
    from response_guard import parse_response_blocks, response_blocks_schema
    protected = _protected_answer_contract(payload, engine_result, provided_sources)
    response_format = response_blocks_schema(payload)
    def inspect(generated):
        try:
            limit = generated.get("generation_limit", MAX_NEW_TOKENS)
            if (generated.get("done_reason") == "length"
                    or generated.get("output_tokens", 0) >= limit):
                raise ValueError("응답이 생성 한도에 도달했습니다.")
            blocks, report = parse_response_blocks(generated["text"], payload, engine_result)
            blocks, report = _inspect_protected_answer(blocks, report, protected)
        except (ValueError, TypeError) as error:
            generated["validation"] = _validation_failure_report(error)
            raise
        generated["validation"] = deepcopy(report)
        return blocks, report
    stream = None
    stages = []
    requested = messages
    try:
        # 첫 start 알림에서도 화면이 취소될 수 있으므로 생성과 같은 예외 경계에 둡니다.
        stream = _ResponseStream(payload, engine_result)
        limit = min(768, MAX_NEW_TOKENS + sum(len(row["public_text"]) for row in pending_disclosures(payload)) // 2)
        generated = run_generation(requested, max_new_tokens=limit,
            on_text=None, cancel_event=cancel_event,
            response_format=response_format)
        generated["stage"] = "generation"
        generated["messages"] = deepcopy(requested)
        generated["provided_sources"] = deepcopy(provided_sources or [])
        first = generated
        stages.append(generated)
        try:
            blocks, report = inspect(generated)
            _reject_repeat(blocks, payload)   # 첫 초안만 검사해, 재작성 결과는 반복이어도 에러로 만들지 않습니다.
        except (ValueError, TypeError) as error:
            stream.restart()
            if _npc_epistemic_selection_allowed(payload, error, protected):
                requested, selection_sources, selection_schema = _npc_epistemic_selection_request(
                    payload, provided_sources, protected, engine_result)
                generated = run_generation(requested, max_new_tokens=limit, sample=False,
                    on_text=None, cancel_event=cancel_event, response_format=selection_schema)
                generated.update(stage="epistemic_evidence_selection", messages=deepcopy(requested),
                                 provided_sources=deepcopy(selection_sources))
                stages.append(generated)
                blocks, report = _npc_epistemic_selection_blocks(
                    generated, payload, selection_sources, protected, engine_result)
                _raise_if_cancelled(cancel_event, inherited_events=_output_stream_cancel_events.get())
            else:
                # 실패한 초안은 진단에만 남기고, 실제 질문을 마지막 발언으로 유지합니다.
                requested, repair_budget = _format_repair_messages(messages, error)
                generated["validation"]["repair_prompt_budget"] = deepcopy(repair_budget)
                # 온도 0에서는 같은 대사가 다시 나오므로, 반복 때문에 다시 쓸 때만 샘플링합니다.
                generated = run_generation(requested, max_new_tokens=limit, sample=_repeated(error),
                    on_text=None, cancel_event=cancel_event,
                    response_format=response_format)
                generated["stage"] = "format_repair"
                generated["messages"] = deepcopy(requested)
                generated["provided_sources"] = deepcopy(provided_sources or [])
                stages.append(generated)
                try:
                    blocks, report = inspect(generated)
                    if _repeated(error):
                        blocks = _drop_repeat(blocks, payload)
                except (ValueError, TypeError) as error:
                    fallback = _protected_answer_fallback(payload, protected, engine_result)
                    if fallback is None:
                        failure = OutputFormatError("응답의 블록·화자·언어와 보호 사실을 확인할 수 없습니다.",
                            generated["text"], _validation_failure_report(error))
                        failure.request_options = deepcopy(generated.get("request_options"))
                        raise failure from error
                    blocks, report = fallback
        stream.finish(blocks)
        return blocks, generated, first, stages, report, requested
    except BaseException as error:
        error.messages = deepcopy(requested)
        error.context_messages = deepcopy(messages)
        error.reply_to = payload["player_input"]
        error.retrieval_query = (payload.get("input_trace") or {}).get("retrieval_query", payload["player_input"])
        error.stage_metrics = deepcopy(stages)
        error.validation_attempts = [deepcopy(row["validation"]) for row in stages if "validation" in row]
        if not isinstance(getattr(error, "guard_report", None), dict) and error.validation_attempts:
            error.guard_report = deepcopy(error.validation_attempts[-1])
        error.backend = diagnostics_metadata()
        if stages:
            error.backend["options"] = deepcopy(stages[0].get("request_options"))
        error.versions = _version_metadata()
        if stages:
            error.raw_response = stages[-1].get("text", "")
            error.draft_response = stages[0].get("text", "")
        if stream is not None:
            try:
                stream.fail()
            except BaseException:
                # 닫힌 화면의 후속 알림 실패보다 원래 생성 오류·취소 기록을 우선합니다.
                pass
        raise
