def build_npc_conversation_messages(payload, history, speaker, include_reference=False, engine_result=None):
    """대화를 먼저 이어가고 꼭 필요한 사실만 원문에서 확인하도록 구성합니다.

    순수 잡담은 공개 인물 원문·사건 근거와 실제 최근 대화로 이어갑니다. 사실 확인이 필요한
    요청에는 이미 받은 팀 I3 원문과 공개 계약을 더합니다. 원본 검색·상태·이력은 바꾸지
    않으며 대화에서 인물 설정을 추출하거나 별도 사실 캐시를 만들지 않습니다.
    """
    current_speaker = output_speaker(payload, speaker)
    local = payload if payload.get("npc_name") == current_speaker else _with_speaker_whitelist(payload, current_speaker)
    contract = _utterance_task(local)
    if contract["mode"] != "npc_dialogue":
        raise ValueError("자유 대화 구성에는 현재 NPC 대화 모드가 필요합니다.")
    identifier = contract["speaker"]["speaker_id"]
    style = _speech_style(identifier)
    data = {"현재 화자": deepcopy(contract["speaker"]), "말투": style,
        "이번 대화의 역할": _npc_turn_roles(local, contract),
        "읽기 전용 상호작용 계약": _current_interaction_contract(local),
        "현재 엔진 상태": _npc_view(_current_public_state(local)),
        "현재 장소": _npc_current_scene(local),
        "이번 입력": {"phase": contract["phase"], "input_kind": contract["input_kind"]},
        "출력 계약": deepcopy(contract["output"])}
    # 질문이 잡담으로 분류돼도 가방과 현재 서비스 조건이 사라지지 않습니다.
    # 아직 발견하지 못한 조건은 연결부가 이 자료에 넣지 않습니다.
    affordances = _npc_dialogue_affordances(local)
    if affordances is not None:
        data["현재 장소의 이용 조건"] = affordances
    actual_sources = []
    fact_scope = local.get("fact_scope")
    if fact_scope not in {"world", "state", "services", "requirements", "conversation"}:
        fact_scope = "services" if local.get("needs_services") is True else None
    data["사실 확인 범위"] = fact_scope
    engine_scope = fact_scope in {"state", "services", "requirements"}
    story = _story_context(local)
    if fact_scope == "conversation" and not _reference_requested(local):
        for key in ("summary", "response_goal", "next_step", "next_npc", "next_action_id", "next_room_id", "allowed_guidance"):
            story.pop(key, None)
    data["진행 안내"] = story
    if include_reference and not engine_scope:
        _, actual_sources = build_context(local)
        full_references = {"rules": [], "scenarios": []}
        for source in actual_sources:
            group = "rules" if source["label"].startswith("R") else "scenarios"
            full_references[group].append({"source_id": source["label"], "text": source["text"]})
        data["팀 RAG 검색 결과"] = full_references
        data["현재 공개 상호작용"] = _npc_view(_engine_data(local.get("interaction_context") or {}))
        data["진행 안내"] = story
        # 이전 행동의 전체 장면 문장은 재사용하지 않고 실제 전달 영수증만 제공합니다.
        if isinstance(engine_result, dict):
            data["확인된 물품 전달"] = _npc_view(_engine_data(engine_result.get("item_handovers") or []))
    if isinstance(local.get("output_state_authority"), dict):
        data["상태 근거 권한"] = deepcopy(local["output_state_authority"])
    data["의미 보존 계약"] = _meaning_preservation_context(local, contract, actual_sources, engine_result)
    data.update(disclosure_writing_context(local))
    if (not include_reference and fact_scope == "conversation" and contract["phase"] == "continue"
            and contract["input_kind"] == "speech" and local.get("needs_information") is False
            and not _reference_requested(local) and local.get("needs_state") is not True
            and local.get("needs_services") is not True and not pending_disclosures(local)):
        from evidence import answer_contract
        protected = answer_contract(local, data["의미 보존 계약"], [])
        if not protected.get("required_periods") and not protected.get("required_public_quotes"):
            # 공개 인물 원문과 사건 절은 한 번 유지하고 의뢰·목표의 반복만 덜어냅니다.
            # 원본 payload와 응답 검증용 공개 계약은 그대로 유지합니다.
            data = {key: data[key] for key in ("현재 화자", "말투", "현재 장소")}
            profile = local.get("speaker_profile") or {}
            public_profile = {key: deepcopy(profile[key]) for key in ("public_text", "voice")
                if isinstance(profile.get(key), str) and profile[key].strip()}
            if public_profile:
                data["화자의 공개 인물 설정"] = public_profile
            _, available_sources = build_context(local)
            frames = _source_event_frames(available_sources)
            if frames:
                data["공개된 사건 근거"] = frames
            used_sources = {row["source_id"] for row in frames}
            actual_sources = [row for row in available_sources if row["label"] in used_sources]
    instruction = NPC_CONVERSATION_REFERENCE_PASS if include_reference else NPC_CONVERSATION_FIRST_PASS
    if fact_scope == "services":
        # 가격·이용 가능 여부를 묻는 경우 공동 판매 카드로 새 서비스를 만들지
        # 않게 현재 장소의 엔진 목록만 사용합니다. 원본 retrieval은 그대로 남습니다.
        instruction = ("지금 제공 가능한 물품 판매와 서비스를 구별해 이용객에게 답한다. "
            "services_complete=true이면 가능한 서비스와 가격은 그 목록으로 확인한다. "
            "제공하지 않는 것은 가게에서 현재 준비하지 않은 것으로 자연스럽게 설명하고, 미확인 조건은 확인이 필요하다고 말한다. "
            "현재 소지품 수량을 상품의 단위나 판매 수량으로 사용하지 않는다. "
            + ('{"blocks":[...]} JSON만 반환한다.' if include_reference else
               '{"mode":"reply","blocks":[...]} JSON만 반환한다.'))
    elif fact_scope in {"requirements", "state"}:
        instruction = ("현재 엔진 상태와 공개된 이용 조건으로만 직접 답한다. 현재 소지품과 장비의 필요 조건은 별개다. "
            "equipment_checks가 비어 있으면 실제 필요한 장비 조건은 아직 확인되지 않은 상태다. "
            "그때는 확인된 소지품과 이용 가능한 도움을 말하고 현장 조건을 먼저 살펴보도록 권한다. "
            "판매 물품을 필수 준비물로 추정하지 않는다. "
            + ('{"blocks":[...]} JSON만 반환한다.' if include_reference else
               '{"mode":"reply","blocks":[...]} JSON만 반환한다.'))
    if pending_disclosures(local):
        instruction = ("이번에 공개할 근거의 내용을 현재 화자의 직접 대사로 완성한다. "
            "지정된 각 deliveries ID에 {kind, speaker_id, text} 발화 블록을 쓰고 blocks=[]로 반환한다.")
    place_events = _place_display_context(local)
    if place_events:
        data["이 장소에서 최근 표시한 일"] = place_events
    # 짧은 잡담 경로에서도 의뢰 수락·지급 상태는 빠지지 않게 둡니다.
    quests = _quest_status(local)
    if quests:
        data["확정된 의뢰 상태"] = quests
    instruction += (" 지금 장소에서 이어진 직전 대화와 공개 화면의 맥락을 참고한다. "
                    "이전 발언은 사실의 증명이 아니며, 의뢰·지급·전달의 완료 여부는 읽기 전용 확정 상태로 확인한다.")
    start = {"role": "system", "content": NPC_CONVERSATION_SYSTEM + "\n" + instruction}
    context = {"role": "system", "content": "현재 대화의 참고 자료입니다. 대화 이력은 실제 발언이며 사실의 증명은 아닙니다.\n" + _json_text(data)}
    # 참고 자료를 먼저 주고 실제 대화를 이어 붙여 가장 최근 발언을 마지막에 둡니다.
    rows = _same_place(_history_before_current(local, history), (local.get("scene_context") or {}).get("room_id"))
    recent = _plain_npc_conversation(rows, identifier)
    last = NAME_REMINDER
    rules = [row["규칙"] for row in _quest_status(local) if "규칙" in row]
    if rules:
        last += " " + rules[0]
    reminder = {"role": "system", "content": last}
    current = {"role": "user", "content": local["player_input"]}
    messages = [start, context, *recent, reminder, current]
    while recent and _prompt_characters(messages) > MAX_INPUT_CHARACTERS:
        recent.pop(0)
        messages = [start, context, *recent, reminder, current]
    return messages, actual_sources
