def _with_action_speaker_scope(payload, engine_result):
    """행동에 실제 응답할 인물만 발화 권한으로 사용합니다.

    현재 방에 보인다는 이유만으로 새 NPC 대사를 만들지 않습니다. 방의 사람
    목록은 관찰 정보로 유지하고, 엔진이 정한 응답 화자는 기존 허용 목록과
    교집합으로 제한합니다. 원본 payload와 엔진 기록은 바꾸지 않습니다.
    """
    result = deepcopy(payload)
    task = _utterance_task(result)
    if (task["phase"] != "action_result" or task["mode"] != "scene_dialogue"
            or not isinstance(engine_result, dict) or engine_result.get("confirmed") is not True):
        return result
    from response_guard import allowed_speaker_map
    allowed = allowed_speaker_map(result)
    responding = engine_result.get("reply_speakers") or []
    if not isinstance(responding, list):
        raise ValueError("이번 행동의 응답 인물은 목록이어야 합니다.")
    selected = []
    for row in responding:
        if not isinstance(row, dict) or allowed.get(row.get("speaker_id")) != row.get("name"):
            raise ValueError("이번 행동의 응답 인물이 현재 허용 인물과 다릅니다.")
        if row not in selected:
            selected.append({"speaker_id": row["speaker_id"], "name": row["name"]})
    result["allowed_speakers"] = selected
    return result


def _npc_turn_roles(payload, contract):
    """누가 말하고 누가 의뢰를 맡는지, 공개된 역할과 목적만 묶습니다.

    가족 관계 등 인물 설정을 대화에서 다시 추출하지 않습니다. 발언 주인과
    의뢰 수행자는 매번 같은 엔진 역할을 사용하고 설정은 팀 근거로 확인합니다.
    """
    roles = {"speaker": deepcopy(contract["speaker"]), "listener": {"kind": "player"},
             "user_utterance_owner": "listener", "assistant_utterance_owner": "speaker"}
    public = _current_interaction_contract(payload)["public_request"]
    if public is not None:
        roles["request"] = {key: deepcopy(public[key]) for key in
            ("request_id", "issuer", "acceptor", "performer", "status", "purpose") if key in public}
    labels = {"speaker": contract["speaker"].get("name") or "현재 화자", "listener": "지금 말을 건 상대"}
    directions = [labels["speaker"] + "가 지금 대답한다. 지금 말을 건 상대의 말에 답한다."]
    if public is not None:
        requester = _party_in_current_dialogue(public.get("issuer"), contract["speaker"])
        performer = _party_in_current_dialogue(public.get("performer"), contract["speaker"])
        if requester in labels and performer in labels:
            directions.append("이 부탁을 한 쪽은 " + labels[requester] + "이고, 부탁을 수행할 쪽은 " + labels[performer] + "다.")
    roles["한국어 역할 방향"] = directions
    return _npc_view(roles)


def _source_event_frames(sources):
    """제공된 원문의 시간·부정 표현을 그 절에 묶습니다. 새 사실을 추출하지 않습니다.

    검색이나 인물별 규칙 없이 이미 전달한 원문의 짧은 구간만 재배치합니다.
    '지난 두 달 사이, 모두 밤에, ...목격됐다'처럼 술어 앞에 이어지는 시간은
    나누지 않고, '...끊겼고, 밤이면...'처럼 서술어가 끝난 절만 구별합니다.
    이 목록은 읽기 보조용이며 생략된 원문이 거짓이거나 모르는 사실이라는 뜻은 아닙니다.
    """
    temporal = re.compile(
        r"(?:\d{4}년\s*)?\d{1,2}월\s*\d{1,2}일"
        r"|(?:(?:지난|최근|약)\s*)?(?:수백|수십|여러|다섯|여섯|일곱|여덟|아홉|반|몇|한|두|세|네|열|\d+)"
        r"\s*(?:개월|시간|년|달|주|일|분|초)(?:\s*(?:전부터|동안|사이|이내|마다|전|후|째))?"
        r"|그날|그때|당시|밤이면|밤에|\S+(?:한|된|진)\s*날")
    negative = re.compile(r"지\s*않|지\s*못|없|아니|(?:^|\s)안\s")
    boundary = re.compile(r"(?<=[.!?。])\s+|(?<=[고며]),\s+|(?<=지만),\s+|(?<=는데),\s+")
    frames, used = [], 0
    for source in sources:
        text = source.get("text", "")
        if not isinstance(text, str):
            continue
        fragments = [part.strip() for part in boundary.split(text)]
        for number, fragment in enumerate(fragments, 1):
            fragment = fragment.strip()
            times = [match.group().strip() for match in temporal.finditer(fragment)]
            has_negative = bool(negative.search(fragment))
            if not times and not has_negative:
                continue
            # 한 절을 중간에서 잘라 사실의 범위를 바꾸지 않습니다. 원문 전체는
            # 별도 RAG 자료에 그대로 있고 이 보조 틀만 작은 크기로 제한합니다.
            if len(frames) >= 8 or used + len(fragment) > 1400:
                continue
            row = {"source_id": source["label"], "clause": number, "statement": fragment}
            if number > 1 and len(fragments[number - 2]) <= 200:
                # '실종자 셋. 모두 지난 두 달…'처럼 생략된 주어를 임의로
                # 정하지 않고, 바로 앞의 원문 문장을 같은 출처 맥락으로 붙입니다.
                row["subject_context"] = fragments[number - 2]
            if times:
                row["time_expressions"] = list(dict.fromkeys(times))
                row["time_scope"] = "this_statement_only"
            if has_negative:
                row["preserve_negative_and_conditions"] = True
            evidence = (source.get("metadata") or {}).get("evidence")
            if isinstance(evidence, dict):
                # 원문이 제공한 전언·목격 구분만 복사합니다. NPC 이름을 임의의
                # 목격자로 채우거나, 소문을 직접 경험으로 바꾸지 않습니다.
                row["source_attribution"] = deepcopy(evidence)
            frames.append(row)
            used += len(fragment)
    return frames


def _party_in_current_dialogue(party, speaker):
    """원본의 참여자를 현재 화자/상대/제삼자로만 대응합니다."""
    if not isinstance(party, dict):
        return "unspecified"
    if party.get("kind") == "player":
        return "listener"
    identifier = party.get("speaker_id") or party.get("card_id")
    if (identifier and identifier == speaker.get("speaker_id")
            or party.get("name") and party["name"] == speaker.get("name")):
        return "speaker"
    return "other" if party.get("kind") or identifier or party.get("name") else "unspecified"


def _temporal_fact_contract(sources, frames):
    """명시된 사건 시간과 자료가 확정하지 않은 관계를 나눕니다.

    인물·날짜 값을 정해 넣거나 과거 대사를 다시 사실로 읽지 않습니다. 날짜의
    부재는 원문 제공 범위이며 화자의 망각·무지·새로운 사건을 의미하지 않습니다.
    """
    calendar = re.compile(r"\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|(?:\d{4}년\s*)?\d{1,2}월\s*\d{1,2}일")
    relation_patterns = {
        "same_day": re.compile(r"같은\s*날|동일한?\s*날짜|서로\s*다른\s*날"),
        "simultaneous": re.compile(r"동시에|동시[ ]*발생"),
        "sequence": re.compile(r"그\s*(?:이후|이전)|뒤이어|앞서서")}
    dates, relations = [], []
    for source in sources:
        text = source.get("text", "")
        if not isinstance(text, str):
            continue
        dates.extend({"source_id": source["label"], "literal": match.group()} for match in calendar.finditer(text))
        for clause in re.split(r"(?<=[.!?。])\s+", text):
            for kind, pattern in relation_patterns.items():
                if pattern.search(clause):
                    relations.append({"source_id": source["label"], "relation_kind": kind, "statement": clause,
                                      "scope": "literal_relation_with_its_negation_and_conditions"})
    return {"event_time_bounds": [{"source_id": row["source_id"], "statement": row["statement"],
                "time_expressions": deepcopy(row["time_expressions"]), "subject_context": row.get("subject_context"),
                "scope": "this_event_statement_only"}
                for row in frames if row.get("time_expressions")],
            "explicit_calendar_dates": dates, "explicit_event_relations": relations,
            "not_established_by_provided_sources": {
                "exact_calendar_date": not bool(dates),
                "same_day_between_distinct_events": not any(row["relation_kind"] in {"same_day", "simultaneous"} for row in relations),
                "simultaneous_events": not any(row["relation_kind"] == "simultaneous" for row in relations),
                "sequence_between_events": not any(row["relation_kind"] == "sequence" for row in relations)},
            "absence_means": "not_stated_in_supplied_sources_not_a_fact_about_the_speakers_memory",
            "generated_history_can_fill_gaps": False}


def _quest_fact_contract(payload):
    """공개 조건·실제 지급·현재 완료 상태를 같은 의뢰별로 읽습니다."""
    context = payload.get("quest_context") or {}
    if not isinstance(context, dict):
        return {}
    records = []
    for request in context.get("issued_requests") or []:
        if not isinstance(request, dict):
            continue
        records.append({key: deepcopy(request[key]) for key in
            ("request_id", "issuer", "status", "purpose", "on_acceptance", "confirmed_grants", "grant_history_status")
            if key in request})
    grants = deepcopy(context.get("confirmed_grants") or [])
    actor = payload.get("actor_context") or {}
    speaker_id = actor.get("speaker_id") or actor.get("card_id") or (payload.get("speaker_profile") or {}).get("speaker_id")
    reports = [deepcopy(row) for row in context.get("confirmed_reports", [])
               if isinstance(row, dict) and row.get("confirmed") is True
               and row.get("recipient_speaker_id") == speaker_id and speaker_id
               and isinstance(row.get("public_text"), str)]
    return {"request_lifecycle": records, "confirmed_grants": grants,
            "confirmed_reports": reports,
            "knowledge_precedence": "executed_report_to_this_speaker_supersedes_initial_unknown_profile",
            "grant_history_status": context.get("grant_history_status", "verified" if grants else "unverified"),
            "authority": "recorded_execution_not_just_offered_terms",
            "on_acceptance_is": "public_condition_not_a_second_payment",
            "unrecorded_terms": "not_established_by_this_contract"}


def _meaning_preservation_context(payload, contract, sources=(), engine_result=None):
    """원문 절과 확정 영수증을 현재 화자의 입장에 맞춰 읽는 작은 의미 틀입니다.

    물건 이름·등장인물·기간 값을 코드에 정하지 않습니다. 수취인과 요청 주체는
    엔진이 준 구조에서만 읽으며, 과거 생성 문장은 이 틀의 출처가 될 수 없습니다.
    방향을 보여 주는 입력 계약이지 생성된 한국어의 의미 정확도 판정은 아닙니다.
    """
    speaker = contract["speaker"]
    fact_sources = list(sources)
    profile = payload.get("speaker_profile") or {}
    profile_text = profile.get("public_text")
    profile_sources = []
    if isinstance(profile_text, str) and profile_text.strip():
        profile_source = {"label": "P1", "text": profile_text,
            "metadata": {"kind": "npc_profile", "card_id": profile.get("card_id") or profile.get("speaker_id"),
                         "authority": "speaker_profile",
                         "speaker_id": profile.get("speaker_id") or profile.get("card_id")}}
        fact_sources.append(profile_source)
        from hashlib import sha256
        profile_sources.append({"source_id": "P1", "origin": "npc_profile", "authority": "speaker_profile",
            "card_id": profile_source["metadata"]["card_id"], "text": profile_text})
        profile_sources[-1]["text_sha256"] = sha256(profile_text.encode("utf-8")).hexdigest()
    # 프로필의 기억·전언을 RAG의 무조건적인 상태·기간 원자로 승격하지 않습니다.
    # 같은 계약 안에서 출처 유형을 보존하는 별도 사실 보기로 연결합니다.
    frames = _source_event_frames(sources)
    temporal = _temporal_fact_contract(sources, frames)
    from evidence import build_public_fact_view, epistemic_source_view
    canonical = build_public_fact_view(payload, sources=sources, temporal=temporal, engine_result=engine_result)
    canonical["epistemic_sources"] = epistemic_source_view(payload, fact_sources)
    result = {"source_events": frames, "temporal_facts": temporal, "canonical_facts": canonical,
        "profile_sources": profile_sources,
        "history_is_evidence": False, "unprovided_details_are_not_memory_loss": True}
    if payload.get("quest_context"):
        result["quest_facts"] = _quest_fact_contract(payload)
    request = _current_interaction_contract(payload)["public_request"]
    if request is not None:
        result["request_roles"] = {
            "status": request.get("status"),
            "requester": _party_in_current_dialogue(request.get("issuer"), speaker),
            "acceptor": _party_in_current_dialogue(request.get("acceptor"), speaker),
            "performer": _party_in_current_dialogue(request.get("performer"), speaker)}
    confirmed = engine_result if isinstance(engine_result, dict) else payload.get("engine_result")
    transfers = []
    if isinstance(confirmed, dict) and confirmed.get("confirmed") is True:
        for row in confirmed.get("item_handovers") or []:
            if not isinstance(row, dict) or row.get("confirmed") is not True:
                continue
            giver = _party_in_current_dialogue(row.get("from"), speaker)
            recipient = _party_in_current_dialogue(row.get("to"), speaker)
            transfer = {key: deepcopy(row[key]) for key in
                ("action_id", "item_id", "item_name", "quantity") if key in row}
            transfer.update(status="confirmed_completed", giver=giver, recipient=recipient,
                speaker_role="giver" if giver == "speaker" else "recipient" if recipient == "speaker"
                    else "unresolved" if "unspecified" in (giver, recipient) else "not_a_party",
                event_scope="current_action" if contract["phase"] == "action_result" else "previous_confirmed_action")
            transfers.append(transfer)
    if transfers:
        result["confirmed_transfers"] = transfers
    return result


def _npc_current_scene(payload):
    """현재 장소의 공개 관찰·실제 인물만 복사하고 다른 장소는 보충하지 않습니다."""
    scene = payload.get("scene_context") or {}
    if not isinstance(scene, dict):
        raise ValueError("현재 장면 자료는 dict여야 합니다.")
    result = {key: deepcopy(scene[key]) for key in ("room_id", "room_name", "observation") if key in scene}
    result["people"] = [{key: deepcopy(person[key]) for key in ("card_id", "name", "label", "presence")
                         if key in person} for person in scene.get("people", []) if isinstance(person, dict)]
    return _npc_view(_engine_data(result))


def _npc_dialogue_affordances(payload):
    """연결부가 확인한 현재 서비스와 공개 장비 조건을 대사에도 전달합니다.

    목록이 없는 호출은 미제공으로 남깁니다. 빈 목록과 미제공은 다릅니다.
    전체 시나리오의 숨은 행동·보상·조건은 여기서 찾아 채우지 않습니다.
    """
    value = payload.get("dialogue_affordances")
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError("현재 이용 조건은 dict여야 합니다.")
    result = {"services_complete": value.get("services_complete") is True}
    fields = {"services": ("id", "label", "kind", "price_cp", "item_id", "item_name", "quantity"),
              "equipment_checks": ("id", "label", "requirements", "missing", "available")}
    for key, allowed in fields.items():
        rows = value.get(key)
        if rows is None:
            continue
        if not isinstance(rows, list):
            raise ValueError("현재 이용 조건의 " + key + "는 목록이어야 합니다.")
        result[key] = [{field: _engine_data(row[field]) for field in allowed if field in row}
                       for row in rows if isinstance(row, dict)]
    return _npc_view(result)


def _current_public_state(payload):
    """현재 장소·소지품·수치만 읽습니다. 과거 행동 목록과 내부 조건은 제외합니다."""
    state = payload.get("engine_snapshot") or payload.get("model_state") or payload.get("game_state") or {}
    result = {key: deepcopy(state[key]) for key in
        ("scene", "current_room", "inventory", "gold_cp", "money", "combat", "현재 장소", "플레이어 소지금") if key in state}
    hero = state.get("hero") if isinstance(state.get("hero"), dict) else {}
    result["player"] = {key: deepcopy(hero[key]) for key in
        ("name", "hp", "max_hp", "hp_max", "resources", "conditions") if key in hero}
    snapshot = payload.get("player_snapshot")
    if isinstance(snapshot, dict):
        # 이름·ID·전체 행동 이력을 빼고 지금 가방의 표시 이름·수량만 유지합니다.
        for key in ("hp", "max_hp", "gold_cp", "resources", "conditions"):
            if key in snapshot:
                result["player"][key] = deepcopy(snapshot[key])
        if isinstance(snapshot.get("inventory"), list):
            result.pop("inventory", None)
            result["player"]["inventory"] = [{key: deepcopy(row[key]) for key in
                ("item_id", "item_name", "quantity") if key in row}
                for row in snapshot["inventory"] if isinstance(row, dict)]
    elif "플레이어가 보유한 소지품" in state:
        result["player"]["inventory"] = deepcopy(state["플레이어가 보유한 소지품"])
    return _engine_data(result)


def _current_action_context(payload, engine_result):
    """이번에 확정된 사건과 현재 관찰만 모델용 자료로 구성합니다.

    원본 엔진 기록은 그대로 보존합니다. 이전 생성 서술·과거 실행 목록·검색된
    배경 카드가 이번 행동의 결과를 대신하지 않도록 별도 구성 경로를 사용합니다.
    """
    confirmed = validate_engine_result(engine_result)
    if confirmed.get("confirmed") is not True:
        raise ValueError("행동 서술에는 확정된 실행 결과가 필요합니다.")
    events = []
    records = confirmed.get("public_event_records")
    has_records = isinstance(records, list)
    for row in records if has_records else []:
        if (not isinstance(row, dict) or row.get("kind") == "card"
                or row.get("kind") in {"interaction", "scene_cue"}
                or row.get("knowledge_only") is True
                or (row.get("data") or {}).get("knowledge_only") is True):
            continue
        events.append({"kind": row.get("kind"), "text": row.get("text", ""),
            "data": _engine_data(row.get("data") or {})})
    # say도 이번에 실제 실행된 분기의 결과입니다. 문서화·보고·발견의 결과를
    # 자료 유형만으로 버리지 않습니다. 카드의 조건·예시는 별도 지식 경계에 둡니다.
    if not events and not has_records:
        events = [{"kind": "public", "text": text} for text in confirmed.get("public_events", [])
                  if isinstance(text, str) and text.strip()]
    scene = payload.get("scene_context") or {}
    observed = {key: deepcopy(scene[key]) for key in
        ("room_id", "room_name", "observation", "people", "aftermath", "exits") if key in scene}
    return {"event_id": confirmed.get("event_id"),
        "performed_action_ids": deepcopy(confirmed.get("executed_action_ids") or []),
        "performer": _engine_data(payload.get("action_subject") or {}),
        "confirmed_events": events,
        "changes": _engine_data(confirmed.get("engine_delta") or payload.get("engine_delta") or {}),
        "item_handovers": _engine_data(confirmed.get("item_handovers") or []),
        "revealed_card_ids": deepcopy(confirmed.get("revealed_card_ids") or []),
        "current_state": _current_public_state(payload),
        "current_observation": _engine_data(observed)}


REACTION_KEY = "이번 행동으로 드러난 나의 반응 (3인칭 원문)"


def _npc_action_instruction(frame):
    """상대 행동에 반응하는 NPC 지시: 쓰기 자료에 있는 것(나의 반응·전달·부탁)에 맞는 문장만 붙인다."""
    parts = ["쓰기 자료의 '나'가 상대에게 지금 직접 말한다. '상대가 실행한 표시문'은 상대가 방금 나에게 한 일이고, "
             "나는 그 일을 직접 겪은 사람으로서 반응한다."]
    if REACTION_KEY in frame:
        parts.append("'나의 반응' 원문은 지금 내가 보이는 태도와 말이다. 그 감정과 말을 내 1인칭 대사로 옮기고, "
                     "원문에 섞인 게임 진행 설명은 말하지 않는다.")
    if "이번에 완료된 물품 전달" in frame or "공개된 부탁" in frame:
        parts.append("완료된 전달과 부탁의 각 참여자 입장에서 반응하고 용도를 설명한다.")
    parts.append("소개해야 할 안내가 있으면 다음 인물·장소·목적을 자연스럽게 함께 소개한다.")
    return " ".join(parts)


def _npc_action_writing_frame(payload, contract, engine_result, sources):
    """엔진 전체 덤프 대신 현재 화자 입장의 쓰기 자료 한 개를 만듭니다.

    원본 payload·영수증·진단은 그대로 보존합니다. 나/상대의 역할을 여러 형태로
    되풀이하지 않고 명시된 참여자를 한 번 대응합니다. 대사 문구는 만들지 않습니다.
    """
    speaker = contract["speaker"]
    current = _current_action_context(payload, engine_result)
    def party(value):
        role = _party_in_current_dialogue(value, speaker)
        if role == "speaker":
            return "나(" + speaker["name"] + ")"
        if role == "listener":
            return "상대(플레이어)"
        return (value.get("name") or "명시되지 않음") if isinstance(value, dict) else "명시되지 않음"

    frame = {"나": {"이름": speaker["name"], "화자ID": speaker["speaker_id"],
                     "말투": _speech_style(speaker["speaker_id"])["description"]},
        "상대": "플레이어", "현재 장소": _npc_current_scene(payload).get("room_name"),
        "이번 차례": "대화를 다시 이어감" if payload.get("action_kind") == "recontact" else "상대가 실행한 행동에 반응",
        "상대가 실행한 표시문": payload["player_input"]}
    if payload.get("action_kind") == "recontact" and payload.get("place_events"):
        frame["이 장소에서 최근 표시한 일"] = _place_display_context(payload)
    offer = _current_interaction_contract(payload)["public_request"]
    if offer is not None:
        frame["공개된 부탁"] = {"부탁한 사람": party(offer.get("issuer")),
            "맡아 수행할 사람": party(offer.get("performer")), "상태": offer.get("status"),
            "내용": offer.get("purpose")}
    transfers = []
    for receipt in engine_result.get("item_handovers") or []:
        if not isinstance(receipt, dict) or receipt.get("confirmed") is not True:
            continue
        transfers.append({"물건": receipt.get("item_name") or receipt.get("item_id"),
            "수량": receipt.get("quantity"), "건넨 사람": party(receipt.get("from")),
            "받은 사람": party(receipt.get("to")), "전달 상태": "완료",
            "원문 용도 설명": receipt.get("explanation")})
    if transfers:
        frame["이번에 완료된 물품 전달"] = transfers
    changes = current["changes"]
    numeric = {key: changes[key] for key in ("gold_cp_change", "hp_change") if changes.get(key)}
    if numeric:
        frame["상대의 확정 수치 변화"] = numeric
    # 방향이 있는 전달은 영수증으로만 씁니다. '획득'이라는 주어 없는 문장을
    # 화자 자신의 획득으로 읽지 않게 하며, 그 밖의 확정 사건은 그대로 둡니다.
    events = [row for row in current["confirmed_events"] if not transfers or row.get("kind") != "item"]
    if events:
        frame["그 밖의 이번 확정 사건"] = events
    # 내 이름이 나오는 공개 원문은 이번 행동에 대한 나의 반응이다. 일반 지식과 나눠, 남의 일처럼 말하지 않게 한다.
    mine = [row for row in sources if speaker["name"] and speaker["name"] in row["text"]]
    others = [row for row in sources if row not in mine]
    if others:
        frame["이번에 공개한 원문 지식"] = [{"source_id": row["label"], "text": row["text"]} for row in others]
    if mine:
        frame[REACTION_KEY] = [{"source_id": row["label"], "text": row["text"]} for row in mine]
    # 행동 반응도 같은 사실 관계를 읽습니다. 전달 주체는 위 영수증에 한 번만
    # 대응하고, 시간·의뢰의 확정/미확정 경계만 공통 틀에서 가져옵니다.
    facts = _meaning_preservation_context(payload, contract, sources, engine_result)
    frame["사실 관계"] = {key: facts[key] for key in ("temporal_facts", "quest_facts") if key in facts}
    guide = _story_context(payload)
    options = guide.get("allowed_guidance") or []
    if options:
        frame["이어 줄 안내"] = {"이번에 소개해야 함": bool(guide.get("introduction_pending")
                or guide.get("first_contact_guidance")), "다음 대상": options,
            "소개 목적": guide.get("response_goal")}
    quests = _quest_status(payload)
    if quests:
        frame["확정된 의뢰 상태"] = quests
    frame.update(disclosure_writing_context(payload))
    return frame
