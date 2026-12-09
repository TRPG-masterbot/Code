# 출력 — 배준호 · 마지막 수정: 2026-12-09 11:20 (한국시간)
# 기준 출력의 함수 본문을 같은 실행 컨텍스트에서 사용합니다.
# 직접 import하지 않고 outputs._context에서 한 번 구성합니다.

# O3. 접속자별 대화와 프롬프트를 구성합니다.
# 아래 지침·최근 대화·팀 근거·확정 게임 상태가 실제 모델 입력이 됩니다.
_bae_load_output_support("context_helpers.py")

_dialogue_sessions = {}
_dialogue_lock = threading.RLock()


def create_memory_session():
    """이번 게임의 대화를 보관할 빈 공간을 만듭니다."""
    token = secrets.token_urlsafe(24)
    with _dialogue_lock:
        _dialogue_sessions[token] = {"histories": {}, "turn": 0}
    return token


def load_dialogue_history(session_id, npc):
    """이번 게임에서 현재 상대와 주고받은 말을 복사해서 가져옵니다."""
    with _dialogue_lock:
        return deepcopy(_dialogue_sessions.get(session_id, {}).get("histories", {}).get(npc, []))


def save_dialogue_history(session_id, npc, history):
    """누가 한 말인지 함께 저장하고 최근 기록 100개를 남깁니다."""
    with _dialogue_lock:
        session = _dialogue_sessions.setdefault(session_id, {"histories": {}, "turn": 0})
        session["histories"][npc] = normalize_history(history)[-100:]


def close_memory_session(session_id):
    """해당 게임의 대화 메모만 지웁니다. 다른 게임의 메모는 유지합니다."""
    with _dialogue_lock:
        _dialogue_sessions.pop(session_id, None)


# 원칙은 한 곳에서 공유합니다. 개별 인물·문장별 예외를 붙이지 않고,
# 원문 지식 / 확정 실행 / 실제 발언의 쓰임을 같은 구조로 구분합니다.
GROUNDING_SYSTEM = """현재 차례의 작성 자료에는 서로 다른 권한이 있다.
canonical_facts의 원자는 같은 주체·술어·값·부정·확실성·수신자·출처를 함께 보존한다. 한 인물의 상태를 다른 인물에게 확대하거나 소문을 확정 사실로 승격하지 않는다. 필수 사실을 말한 뒤 그 사실을 부정하거나 상충 사실을 추가하지 않는다.
팀 원문은 설정과 사건의 근거, 엔진의 이번 결과는 실행·위치·소지품·전투의 확정 사실, 최근 대화는 실제 발언의 문맥이다. 과거에 생성한 대사를 설정이나 새 실행의 증거로 승격하지 않는다.
원문의 행위자·대상·시점·기간·부정·조건과 전언/직접 경험을 유지한다. 사실 계약에서 명시된 사건별 시간·관계와 아직 확정하지 않은 관계를 구분한다. 자료의 미정값은 인물의 망각이나 새 경험이 아니다. 의뢰의 현재 완료 상태와 기록으로 확인한 지급은 공개된 지급 조건과 구분한다. 부탁한 쪽과 수행하는 쪽, 물건을 건넨 쪽과 받은 쪽은 구분한다.
현재 화자의 공개 인물 설정과 감각·지식 한계 안에서 말한다. 첫 만남을 오랜 친분으로 바꾸거나 다른 인물이 겪은 일을 자기 경험으로 말하지 않는다. 현재 상태에 없는 이동·휴식·조사·지급을 서술로 대신 실행하지 않는다.
확인된 보고는 그 수신자가 실제로 전달받은 후속 지식이다. 초기 인물 설정의 모름과 구분하고, 이미 전달받은 보고를 듣지 못했거나 처음 듣는다고 되돌리지 않는다. 비탄·희망의 감정과 확인된 소식의 수신 여부는 구분한다.
행동·설득 판정의 실패는 이번 시도의 결과이며, 인물이 원래 아는 가사·지식의 상실을 뜻하지 않는다. NPC는 직접 대사에서 자신을 1인칭으로 말하고 상대를 게임 내부 역할 이름으로 부르지 않는다. 인물의 3인칭 행동·침묵·관찰은 GM 서술과 구분한다.
'공개할 내용'이 있으면 그 근거가 담긴 실제 내용부터 deliveries의 각 ID에 완성한다. 알려 주겠다는 약속이나 기다려 달라는 반응만으로 끝내지 않는다. 원문은 사실의 기준이며 평소 대사를 그대로 읽는 대본이 아니다. 숫자·관계가 의미인 단서는 그 의미를 보존한다."""

OUTPUT_SYSTEM = """당신은 한국어 TRPG의 현재 한 차례를 작성한다.
""" + GROUNDING_SYSTEM + """
현재 실행 결과를 먼저 설명하고 필요한 장면만 짧게 덧붙인다. 전투가 진행 중이면 그 위험과 현재 차례에 맞춰 서술한다. NPC 직접 대사는 speech, GM의 관찰·결과는 narration이다. 지정된 JSON 형식만 반환한다."""
NPC_CONVERSATION_SYSTEM = """당신은 지정된 현재 NPC로서 상대와 한국어로 직접 대화한다.
""" + GROUNDING_SYSTEM + """
최신 말의 뜻과 앞선 대화를 이어 답한다. 인사·감사·농담·공감은 그 말 자체에 자연스럽게 반응하고, 대화 목적과 무관한 준비 안내를 매번 붙이지 않는다.
말투·태도는 현재 화자의 공개 설정을 따른다. 상대가 쓰는 말투를 그대로 따라 바꾸지 않고, 같은 높임말과 종결형을 유지한다. 보통은 1~3문장으로 답하되, 이번에 전달할 단서·이야기를 끝내는 데 필요하면 그 내용을 위한 길이를 사용한다.
현재 상대와의 의뢰 기록으로 공개 조건·수락·보고·이미 지급한 금액을 구분한다. 현재 NPC의 직접 대사로 지정된 JSON만 반환한다."""
NPC_CONVERSATION_FIRST_PASS = """인사·감사·감정·농담·잡담이나 대화 자체에 관한 말에는 현재 대화로 자연스럽게 답하고 mode=reply와 답변 blocks를 반환한다.
세계관·인물 관계나 이력·사건·장소·물품·규칙의 사실을 묻는 질문에는 mode=consult_reference, blocks=[]로 원문을 확인한다. 이전 대사만으로 사실 답변을 확정하거나 전체 목록이 완전하다고 가정하지 않는다.
JSON 형식은 {"mode":"reply 또는 consult_reference","blocks":[...]}이며 부가 설명을 붙이지 않는다."""
NPC_CONVERSATION_REFERENCE_PASS = """제공된 팀 원문에서 현재 질문에 필요한 사실을 확인해 현재 NPC의 말로 자연스럽게 답한다. 자료 문장을 대본처럼 읽지 않고 각 사건의 시간 범위와 소문·추측·확정의 차이를 유지한다. 확인되지 않은 세부사항은 꾸미지 않고 제공된 사실의 범위로 답한다. 자료 누락을 인물의 기억상실·새 경험·새 목격담으로 설명하지 않는다. 진행 안내는 현재 대화와 직접 연결될 때만 짧게 권한다.
이번에는 {"blocks":[...]} JSON만 반환한다. mode나 추가 자료 요청은 반환하지 않는다."""


def build_context(payload):
    """검색 원문·순서를 보존하고 표시용 자료 번호만 붙입니다."""
    sources = []
    for prefix, key in (("R", "rule_results"), ("S", "scenario_results")):
        for index, row in enumerate(payload["retrieval"].get(key, []), 1):
            meta = deepcopy(row.get("metadata") or {})
            sources.append({"label": prefix + str(index), "text": row["text"],
                "title": meta.get("title") or meta.get("card_id") or row.get("card_id") or key,
                "page": meta.get("page"), "score": row.get("score"), "metadata": meta})
    return "\n\n".join(row["text"] for row in sources), sources


def build_messages(payload, history=None, npc_name=None, engine_result=None):
    """팀 근거·현재 상태·최근 발언·이번 질문을 각자의 용도로 구분합니다.

    반환값은 Ollama에 보낼 메시지와 진단 표시용 출처 목록입니다.
    검색 문장을 재작성하거나 AI의 이전 대사에서 인물 설정을 추출하지 않습니다.
    """
    speaker = output_speaker(payload, npc_name)
    if npc_name is not None and payload.get("npc_name") != speaker:
        payload = _with_speaker_whitelist(payload, npc_name)
    _, sources = build_context(payload)
    contract = _utterance_task(payload)
    npc_mode = contract["mode"] == "npc_dialogue"
    if (contract["phase"] == "action_result" and contract["mode"] != "rule_explanation"
            and isinstance(engine_result, dict) and engine_result.get("confirmed") is True):
        return _build_current_action_messages(payload, speaker, contract, engine_result, history)
    state = payload.get("engine_snapshot") or payload.get("model_state") or payload["game_state"]
    if not isinstance(state, dict):
        raise ValueError("현재 모델용 상태는 dict여야 합니다.")
    # 검색 조건용 내부 vars·flags는 모델의 관찰 사실이 아닙니다.
    public_keys = {"scene", "cls", "current_room", "inventory", "gold_cp", "money", "hero", "combat",
        "플레이어 이름", "현재 장소", "플레이어 소지금", "플레이어 장착 장비", "플레이어가 보유한 소지품"}
    public_state = {key: value for key, value in state.items() if key in public_keys}
    public_state = _engine_data(public_state)
    snapshot = payload.get("player_snapshot")
    if isinstance(snapshot, dict):
        # 하나의 현재 플레이어 상태로 합쳐 가방·금액·HP를 중복 제시하지 않습니다.
        player = public_state.pop("hero", {})
        player = player if isinstance(player, dict) else {}
        for key in ("inventory", "gold_cp", "money"):
            if key in public_state:
                player[key] = public_state.pop(key)
        player.update(_engine_data(snapshot))
        public_state["player"] = player
    if npc_mode:
        public_state.pop("플레이어 이름", None)
        for key in ("player", "hero"):
            if isinstance(public_state.get(key), dict):
                public_state[key].pop("name", None)
                public_state[key].pop("id", None)
    # 참조 ID는 모델 입력의 사본에만 붙입니다. 원본 I3 문장·순서·출처는 유지합니다.
    referenced_sources = {}
    for prefix, key, group in (("R", "rule_results", "rules"), ("S", "scenario_results", "scenarios")):
        referenced_sources[group] = [{**deepcopy(row), "source_id": prefix + str(index)}
            for index, row in enumerate(payload["retrieval"].get(key, []), 1)
            if prefix + str(index) in contract["context_source_ids"]]
    data = {"현재 NPC": speaker or None,
        "팀 RAG 검색 결과": referenced_sources,
        "현재 엔진 상태": public_state,
        "읽기 전용 상호작용 계약": _current_interaction_contract(payload)}
    data.update(_speaker_context(payload))
    if npc_mode:
        data["dialogue_state"] = _npc_view(data["dialogue_state"])
    # 실행 ID 선택은 입력·추천 단계의 일입니다. 본문에는 공개 장면·진행 맥락을 줍니다.
    for key in ("scene_context", "story_progression", "progression_options", "participant_roles",
                "action_subject", "executed_action_ids", "engine_delta", "item_handovers"):
        if key in payload:
            value = _engine_data(payload[key])
            data[key] = _npc_view(value) if npc_mode else value
    if "dialogue_brief" in payload:
        data["dialogue_brief"] = deepcopy(payload["dialogue_brief"])
    data["진행 안내"] = _story_context(payload)
    if "instructions" in payload:
        data["팀 입력 지침"] = deepcopy(payload["instructions"])
    if engine_result is not None:
        # 대화 중에는 마지막 행동을 새로 실행한 것처럼 표현하지 않습니다.
        phase = (payload.get("dialogue_state") or {}).get("phase")
        key = "직전에 확정된 행동 결과" if phase == "continue" else "이번에 확정된 행동 결과"
        confirmed = _engine_data(validate_engine_result(engine_result))
        if payload.get("engine_snapshot"):
            confirmed.pop("state_after", None)  # 현재 상태는 위에 한 번 제시합니다.
        data[key] = _npc_view(confirmed) if npc_mode else confirmed
    if npc_mode:
        # NPC 대사 작성에는 검색 점수·전체 화자 목록·행동 라우팅 구조가 필요하지
        # 않습니다. 원문과 확정 사건은 유지하고 모델에게 보여 주는 사본만 줄입니다.
        # 원본 I3·엔진·전체 진단 기록은 여기서 수정하지 않습니다.
        state_for_dialogue = {key: deepcopy(public_state[key]) for key in
            ("scene", "current_room", "현재 장소", "inventory", "gold_cp", "money",
             "플레이어 소지금", "플레이어가 보유한 소지품") if key in public_state}
        if isinstance(public_state.get("player"), dict):
            state_for_dialogue["player"] = {key: deepcopy(public_state["player"][key]) for key in
                ("inventory", "gold_cp", "money") if key in public_state["player"]}
        data = {"이번 화자": deepcopy(contract["speaker"]),
            "이번 대화의 역할": _npc_turn_roles(payload, contract),
            "화자의 인적 사항 원문 번호": contract["speaker_source_ids"],
            "말투": _speech_style(contract["speaker"]["speaker_id"]),
            "팀 RAG 검색 결과": {group: [{"source_id": row["source_id"], "text": row["text"]}
                for row in rows] for group, rows in referenced_sources.items()},
            "현재 엔진 상태": state_for_dialogue,
            "현재 공개 상호작용": _npc_view(_engine_data(payload.get("interaction_context") or {})),
            "읽기 전용 상호작용 계약": _current_interaction_contract(payload),
            "진행 안내": _story_context(payload),
            **{key: value for key, value in data.items() if key in
                ("이번에 확정된 행동 결과", "직전에 확정된 행동 결과")}}
        affordances = _npc_dialogue_affordances(payload)
        if affordances is not None:
            data["현재 장소의 이용 조건"] = affordances
    actual_sources = [row for row in sources if row["label"] in contract["context_source_ids"]]
    data["의미 보존 계약"] = _meaning_preservation_context(payload, contract, actual_sources, engine_result)
    data.update(disclosure_writing_context(payload))
    start = {"role": "system", "content": NPC_CONVERSATION_SYSTEM if npc_mode else OUTPUT_SYSTEM}
    context = {"role": "system", "content": "이번 응답의 참고 자료입니다. 등장인물의 발언이 아닙니다.\n" + _json_text(data)}
    turn = {"role": "system", "content": "이번 턴 계약\n" + contract["task"] + "\n" + _json_text(contract)}
    current = {"role": "user", "content": payload["player_input"]}
    recent = _recent_messages(_history_before_current(payload, history), speaker_id=contract["speaker"]["speaker_id"])
    if contract["mode"] == "scene_dialogue":
        recent = []  # 새 장면의 사실을 이전 생성 문장에서 가져오지 않습니다.
    messages = [start, *recent, context, turn, current]
    # 원본 검색 결과·현재 질문을 유지하고 오래된 대화만 줄입니다.
    while recent and _prompt_characters(messages) > MAX_INPUT_CHARACTERS:
        recent.pop(0)
        messages = [start, *recent, context, turn, current]
    # 검색 전체 원본은 payload에 남고, 이 목록은 실제 모델에 제시한 자료입니다.
    return messages, actual_sources


def build_npc_conversation_messages(payload, history, speaker, include_reference=False, engine_result=None):
    """대화를 먼저 이어가고 꼭 필요한 사실만 원문에서 확인하도록 구성합니다.

    잡담에도 현재 역할·장소·짧은 엔진 상태를 유지합니다. 사실 확인이 필요한
    요청에만 이미 받은 팀 I3 원문을 더합니다. 원본 검색·상태·이력은 바꾸지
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
    data["진행 안내"] = _story_context(local)
    if include_reference and not engine_scope:
        _, actual_sources = build_context(local)
        full_references = {"rules": [], "scenarios": []}
        for source in actual_sources:
            group = "rules" if source["label"].startswith("R") else "scenarios"
            full_references[group].append({"source_id": source["label"], "text": source["text"]})
        data["팀 RAG 검색 결과"] = full_references
        data["현재 공개 상호작용"] = _npc_view(_engine_data(local.get("interaction_context") or {}))
        data["진행 안내"] = _story_context(local)
        # 이전 행동의 전체 장면 문장은 재사용하지 않고 실제 전달 영수증만 제공합니다.
        if isinstance(engine_result, dict):
            data["확인된 물품 전달"] = _npc_view(_engine_data(engine_result.get("item_handovers") or []))
    data["의미 보존 계약"] = _meaning_preservation_context(local, contract, actual_sources, engine_result)
    data.update(disclosure_writing_context(local))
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
    start = {"role": "system", "content": NPC_CONVERSATION_SYSTEM + "\n" + instruction}
    context = {"role": "system", "content": "현재 대화의 참고 자료입니다. 대화 이력은 실제 발언이며 사실의 증명은 아닙니다.\n" + _json_text(data)}
    # 참고 자료를 먼저 주고 실제 대화를 이어 붙여 가장 최근 발언을 마지막에 둡니다.
    recent = _plain_npc_conversation(_history_before_current(local, history), identifier)
    current = {"role": "user", "content": local["player_input"]}
    messages = [start, context, *recent, current]
    while recent and _prompt_characters(messages) > MAX_INPUT_CHARACTERS:
        recent.pop(0)
        messages = [start, context, *recent, current]
    return messages, actual_sources
