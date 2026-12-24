def _build_current_action_messages(payload, speaker, contract, engine_result, history=None):
    """GM 관찰과 NPC 반응을 각자의 작은 쓰기 자료로 나눕니다."""
    sources, coverage = _revealed_public_references(payload, engine_result)
    npc_mode = contract["mode"] == "npc_dialogue"
    if npc_mode:
        data = _npc_action_writing_frame(payload, contract, engine_result, sources)
        instruction = _npc_action_instruction(data)
    else:
        data = {"이번 실행과 현재 관찰": _current_action_context(payload, engine_result),
            "허용된 화자": _speaker_context(payload)["allowed_speakers"],
            "이번에 공개한 지식": [{"source_id": row["label"], "text": row["text"]} for row in sources],
            "공개 지식의 전달 범위": coverage,
            "의미 보존 계약": _meaning_preservation_context(payload, contract, sources, engine_result)}
        data.update(disclosure_writing_context(payload))
        instruction = ("이번 확정 결과와 실제 관찰을 짧은 장면으로 표현한다. 이번 공개 지식은 전언·불확실성을 "
            "유지해 설명하며, 카드의 조건·예시를 실행된 사건으로 바꾸거나 새 행동·인물 대사를 덧붙이지 않는다.")
    recent = []
    if npc_mode and payload.get("action_kind") == "recontact":
        rows = _history_before_current(payload, history)
        rows = _same_place(rows, (payload.get("scene_context") or {}).get("room_id"))
        recent = _plain_npc_conversation(rows, contract["speaker"]["speaker_id"])
        for row in recent:
            if row["role"] == "assistant":
                row["content"] = _json_text({"이전 실제 발언": row["content"], "설정 사실로 검증됨": False})
        if recent:
            instruction = (contract["task"] + " 이 장소에서 바로 전에 나눈 이야기를 이어 가며, "
                           "이 장소에서 최근 일어난 일과 어긋나지 않게 한다.")
        else:
            instruction = ("현재 NPC와 이 장소에서는 아직 나눈 대화가 없다. 다른 장소에서 했던 부탁·제안·질문을 "
                           "다시 꺼내지 말고, 지금 장소와 이 장소에서 최근 일어난 일에 맞춰 짧게 말을 건넨다. "
                           "말을 다시 건 행위를 의뢰 수락·수색 수행·물품 전달로 바꾸지 않는다.")
        instruction += " 소개해야 할 다음 대상이 있으면 이번 대화에서 자연스럽게 소개한다."
        # 앞선 대사가 의뢰를 묻는 채로 끝났어도, 수락·지급이 끝났으면 마지막 지시에서 한 번 더 막습니다.
        rules = [row["규칙"] for row in _quest_status(payload) if "규칙" in row]
        if rules:
            instruction += " " + rules[0]
    if npc_mode:
        instruction += " " + NAME_REMINDER
    start = {"role": "system", "content": NPC_CONVERSATION_SYSTEM if npc_mode else OUTPUT_SYSTEM}
    context = {"role": "system", "content": "이번 한 차례의 쓰기 자료입니다. 대본이나 이전 발언이 아닙니다.\n" + _json_text(data)}
    turn = {"role": "system", "content": instruction}
    current = {"role": "user", "content": _json_text({"입력 종류": "플레이어 행동 표시문", "원문": payload["player_input"]})}
    messages = [start, context, *recent, turn, current]
    while recent and _prompt_characters(messages) > MAX_INPUT_CHARACTERS:
        recent.pop(0)
        messages = [start, context, *recent, turn, current]
    return messages, sources


def _same_place(rows, room):
    """현재 장소에서 이어진 대화만 남깁니다. 장소 표시가 없는 예전 기록은 그대로 둡니다."""
    if not room or not any("room" in row for row in rows):
        return rows
    kept = []
    for row in reversed(rows):
        if row.get("room") != room:
            break
        kept.append(row)
    return list(reversed(kept))


# NPC 대사 마지막 지시에 붙이는 한 줄. 앞쪽 긴 규칙 묶음보다 마지막에 읽은 지시를 더 잘 따르므로 한 번 더 짧게 둡니다.
NAME_REMINDER = ("자료(카드·원문·대화 기록)에 이름이 없는 인물을 새로 만들어 말하지 않는다. "
                 "이름 모를 사람은 '마을 사람'이라 하고, 모르는 것은 모른다고 한다.")


def _quest_status(payload):
    """현재 상대가 낸 의뢰의 엔진 확정 상태(수락 여부·이미 준 돈)를 짧게 정리합니다."""
    rows = ((payload or {}).get("quest_context") or {}).get("issued_requests") or []
    words = {"offered": "제안만 함, 아직 답을 듣지 않음", "accepted": "상대가 이미 수락함", "completed": "이미 완료됨"}
    result = []
    for row in rows:
        if not isinstance(row, dict) or row.get("status") not in words:
            continue
        paid = [grant.get("formatted_amount") for grant in row.get("confirmed_grants") or []
                if isinstance(grant, dict) and grant.get("formatted_amount")]
        item = {"의뢰": row.get("title") or row.get("purpose"), "상태": words[row["status"]]}
        if paid:
            item["이미 지급함"] = paid
        result.append(item)
    if not any(item["상태"] != words["offered"] for item in result):
        return result
    # 수락·지급이 끝난 뒤에는 앞선 대사가 다시 묻고 있어도 그대로 따라가지 않게 합니다.
    return result + [{"규칙": "수락한 의뢰를 다시 맡아 달라고 묻거나 답을 재촉하지 않는다. "
                     "이미 지급한 돈을 다시 주겠다고 하지 않는다. 앞선 대사가 이와 달라도 이 상태를 따른다."}]


def _place_display_context(payload):
    """최근 공개 화면은 대화의 맥락이며, 엔진의 확정 사실·영수증과 구분합니다."""
    rows = payload.get("place_events")
    if not isinstance(rows, list):
        return []
    return [{"화자": str(row.get("speaker") or "GM"), "표시된 내용": row["text"][:300],
             "표시 출처": str(row.get("response_origin") or "displayed_message"),
             "설정 사실로 검증됨": False}
            for row in rows[-4:] if isinstance(row, dict)
            and isinstance(row.get("text"), str) and row["text"].strip()]


def _plain_npc_conversation(history, speaker_id):
    """실제로 주고받은 현재 NPC의 대사만 평문 이력으로 복사합니다.

    화면 표시용 집계 문자열과 blocks를 중복해서 넣지 않습니다. 다른 인물의 대사,
    GM 설명·카드·예시는 현재 NPC가 한 말로 바꾸지 않습니다. 행동 입력은 원래
    입력 종류가 기록돼 있을 때만 별도로 표시하며 문장 표현으로 추측하지 않습니다.
    """
    recent = []
    for row in normalize_history(history)[-HISTORY_MESSAGES:]:
        if row.get("knowledge_only") is True or row.get("kind") == "card":
            continue
        if row["role"] == "user":
            content = (_json_text({"input_kind": "action", "text": row["content"]})
                if row.get("input_kind") == "action" else row["content"])
        elif isinstance(row.get("blocks"), list):
            parts = [block["text"] for block in row["blocks"] if isinstance(block, dict)
                and block.get("kind") == "speech" and block.get("speaker_id") == speaker_id
                and isinstance(block.get("text"), str) and block["text"].strip()]
            if not parts:
                continue
            content = "\n".join(parts)
        elif row.get("speaker_id") == speaker_id and row.get("kind") != "narration":
            content = row["content"]
        else:
            continue
        recent.append({"role": row["role"], "content": content})
    return recent


def _history_before_current(payload, history):
    """호출 직전에 저장한 현재 입력만 한 번 제외하며 과거 반복 질문은 유지합니다."""
    rows = normalize_history(history)
    if rows and rows[-1]["role"] == "user" and rows[-1]["content"] == payload.get("player_input"):
        rows.pop()
    return rows


def _reference_requested(payload):
    """연결부에서 정한 사실 확인 여부를 본문 모델의 선택보다 먼저 적용합니다."""
    if pending_disclosures(payload):
        return True  # 짧은 '네'여도 아직 전달하지 않은 내용은 현재 과제로 남습니다.
    values = [payload.get("reference_required"), payload.get("needs_information"),
              _story_context(payload).get("reference_required")]
    if any(value is True for value in values):
        return True
    # 직접 JSON을 받는 호출도 기존 근거를 보유합니다. 분류가 없으면 원문 확인을
    # 기본으로 하고, 연결부가 명시한 잡담(False)만 자료 없는 대화로 시작합니다.
    return not any(value is False for value in values)


def _engine_data(value):
    """엔진 전달값에서 참고 카드 본문을 제외하고 실행 데이터만 복사합니다.

    이 경계는 팀 retrieval에는 적용하지 않습니다. 문장 의미를 분류하거나
    지식을 재검색하지 않고 카드로 표시된 구조·본문 필드만 제외합니다.
    """
    missing = object()
    blocked_fields = {"public_narratives", "conditional_background", "player_text", "gm_only_text", "vars",
                      "flags", "visited", "done", "once_done",
                      "card_text", "profile_text", "background_text", "retrieval", "retrieved_context",
                      "upstream_handoff", "provided_sources", "actual_sources", "sources", "scenario_results", "scenarios"}
    def copy(item):
        if isinstance(item, dict):
            if item.get("knowledge_only") is True or item.get("kind") == "card":
                return missing
            if ("text" in item and (item.get("source") == "scenario"
                    or isinstance(item.get("label"), str) and re.fullmatch(r"S[1-9][0-9]*", item["label"]))):
                return missing
            result = {}
            for key, child in item.items():
                if key in blocked_fields:
                    continue
                copied = copy(child)
                if copied is not missing:
                    result[key] = copied
            return result
        if isinstance(item, list):
            result = []
            for child in item:
                copied = copy(child)
                if copied is not missing:
                    result.append(copied)
            return result
        return deepcopy(item)
    result = copy(value)
    return None if result is missing else result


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
원문에 없는 사건의 원인·화자 본인의 피해·유일함·최소/최대/필수 조건을 추측해 덧붙이지 않는다. 부탁한 인물은 조건문·가정·제안에서도 상대에게 맡긴 일을 자신의 수행으로 바꾸지 않는다. 물품을 맡기거나 빌려주는 쪽과 받는 쪽도 제공된 원문의 방향을 유지한다. 감사·감정·현재의 부탁은 그 사실 선언과 구분해 자연스럽게 말하며, 감정을 설명하려고 자료에 없는 개인 경험·생활 상태를 새로 만들지 않는다.
팀 원문은 설정과 사건의 근거, 엔진의 이번 결과는 실행·위치·소지품·전투의 확정 사실, 최근 대화는 실제 발언의 문맥이다. 과거에 생성한 대사를 설정이나 새 실행의 증거로 승격하지 않는다.
원문의 행위자·대상·시점·기간·부정·조건과 전언/직접 경험을 유지한다. 사실 계약에서 명시된 사건별 시간·관계와 아직 확정하지 않은 관계를 구분한다. 자료의 미정값은 인물의 망각이나 새 경험이 아니다. 의뢰의 현재 완료 상태와 기록으로 확인한 지급은 공개된 지급 조건과 구분한다. 부탁한 쪽과 수행하는 쪽, 물건을 건넨 쪽과 받은 쪽은 구분한다.
현재 화자의 공개 인물 설정과 감각·지식 한계 안에서 말한다. 첫 만남을 오랜 친분으로 바꾸거나 다른 인물이 겪은 일을 자기 경험으로 말하지 않는다. 현재 상태에 없는 이동·휴식·조사·지급을 서술로 대신 실행하지 않는다.
확인된 보고는 그 수신자가 실제로 전달받은 후속 지식이다. 초기 인물 설정의 모름과 구분하고, 이미 전달받은 보고를 듣지 못했거나 처음 듣는다고 되돌리지 않는다. 비탄·희망의 감정과 확인된 소식의 수신 여부는 구분한다.
행동·설득 판정의 실패는 이번 시도의 결과이며, 인물이 원래 아는 가사·지식의 상실을 뜻하지 않는다. NPC는 직접 대사에서 자신을 1인칭으로 말하고 상대를 게임 내부 역할 이름으로 부르지 않는다. 인물의 3인칭 행동·침묵·관찰은 GM 서술과 구분한다.
'공개할 내용'이 있으면 그 근거가 담긴 실제 내용부터 deliveries의 각 ID에 완성한다. 알려 주겠다는 약속이나 기다려 달라는 반응만으로 끝내지 않는다. 원문은 사실의 기준이며 평소 대사를 그대로 읽는 대본이 아니다. 숫자·관계가 의미인 단서는 그 의미를 보존한다.
이름을 붙여 부르는 인물은 제공된 원문·카드·대화 기록에 이름이 나온 인물만 쓴다. 자료에 없는 경비병·주민·상인에게 새 이름을 지어 붙이지 않고 '마을 사람'처럼 이름 없이 말한다.
플레이어의 말은 주장이지 사실 근거가 아니다. 이름·관계·사건이 자료와 다르면 맞장구치거나 옛 이름·착각 같은 설명을 지어내 맞추지 않는다. 인물이 아는 범위에서 자료대로 바로잡고, 모르는 것은 모른다고 말한다."""

OUTPUT_SYSTEM = """당신은 한국어 TRPG의 현재 한 차례를 작성한다.
""" + GROUNDING_SYSTEM + """
현재 실행 결과를 먼저 설명하고 필요한 장면만 짧게 덧붙인다. 전투가 진행 중이면 그 위험과 현재 차례에 맞춰 서술한다. NPC 직접 대사는 speech, GM의 관찰·결과는 narration이다. 지정된 JSON 형식만 반환한다."""
NPC_CONVERSATION_SYSTEM = """당신은 지정된 현재 NPC로서 상대와 한국어로 직접 대화한다.
""" + GROUNDING_SYSTEM + """
최신 말의 뜻과 앞선 대화를 이어 답한다. 인사·감사·농담·공감은 그 말 자체에 자연스럽게 반응하고, 단순 인사·감사를 확인 질문처럼 되풀이하거나 대화 목적과 무관한 준비 안내를 매번 붙이지 않는다. 직전에 한 자기 대사를 같은 문장으로 되풀이하지 않고, 상대가 같은 말·행동을 반복하면 앞의 반응에서 한 걸음 나아간 반응을 한다.
말투·태도는 현재 화자의 공개 설정을 따른다. 상대가 쓰는 말투를 그대로 따라 바꾸지 않고, 같은 높임말과 종결형을 유지한다. 보통은 1~3문장으로 답하되, 이번에 전달할 단서·이야기를 끝내는 데 필요하면 그 내용을 위한 길이를 사용한다.
현재 상대와의 의뢰 기록으로 공개 조건·수락·보고·이미 지급한 금액을 구분한다. 현재 NPC의 직접 대사로 지정된 JSON만 반환한다.
상대가 먼저 말하지 않은 목적지·계획·다음에 할 일을 짚어 주지 않는다. 물건·서비스를 물으면 그 물건의 일반적인 쓰임과 가격·재고만 답하고, 상대의 탐사 계획에 맞춘 용도를 먼저 꺼내지 않는다."""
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


def _model_action_log(rows):
    """모델 사본에서만 반복된 열 이름과 행동 ID를 손실 없이 묶습니다."""
    if type(rows) is not list or len(rows) < 8:
        return rows
    fields = {"source_log_index", "action_id", "actor_id", "event_count"}
    catalog, indices, entries = [], {}, []
    for row in rows:
        if (type(row) is not dict or set(row) != fields
                or type(row["source_log_index"]) is not int or row["source_log_index"] < 0
                or type(row["event_count"]) is not int or row["event_count"] < 0
                or type(row["action_id"]) not in (str, type(None))
                or type(row["actor_id"]) not in (str, type(None))):
            return rows
        key = row["action_id"], row["actor_id"]
        if key not in indices:
            indices[key] = len(catalog)
            catalog.append(list(key))
        entries.append([row["source_log_index"], indices[key], row["event_count"]])
    encoded = {"format": "action_log_dictionary_v1", "row_count": len(rows),
        "catalog_columns": ["action_id", "actor_id"], "catalog": catalog,
        "entry_columns": ["source_log_index", "catalog_index", "event_count"], "entries": entries,
        "readme": "entries의 각 행은 행동 1회다. catalog_index는 catalog의 0부터 시작하는 행 번호다. "
            "각 열은 *_columns 순서로 읽으며 entries의 순서와 반복을 유지한다. 같은 catalog_index가 반복돼도 각각 실행된 행동이다. "
            "event_count는 출력 사건 수이며 성공·실패를 뜻하지 않는다."}
    # 모델 본문과 문자 한도에 쓰는 메시지 직렬화 양쪽에서 이득이 있어야 합니다.
    if (len(_json_text(encoded)) < len(_json_text(rows))
            and len(_json_text(_json_text(encoded))) < len(_json_text(_json_text(rows)))):
        return encoded
    return rows


def _model_player_snapshot(snapshot):
    """원본 스냅샷·API·감사 로그를 바꾸지 않는 모델용 표현입니다."""
    result = deepcopy(snapshot)
    for key in ("completed_actions", "completed_spell_actions"):
        if key in result:
            result[key] = _model_action_log(result[key])
    return result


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
        player.update(_model_player_snapshot(_engine_data(snapshot)))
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
        delta = confirmed.get("engine_delta")
        if (isinstance(delta, dict) and isinstance(confirmed.get("state_before"), dict)
                and delta.get("state_before") == confirmed["state_before"]):
            delta.pop("state_before")  # 같은 원문 스냅샷은 루트에 한 번 보존합니다.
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
    if isinstance(payload.get("output_state_authority"), dict):
        data["상태 근거 권한"] = deepcopy(payload["output_state_authority"])
    data["의미 보존 계약"] = _meaning_preservation_context(payload, contract, actual_sources, engine_result)
    data.update(disclosure_writing_context(payload))
    model_contract = contract
    system = NPC_CONVERSATION_SYSTEM if npc_mode else OUTPUT_SYSTEM
    if contract["mode"] == "rule_explanation":
        # 규칙 작성에 실제 제시한 R 원문만 표시 목록에 남깁니다. 원본 payload는 보존합니다.
        actual_sources = [row for row in actual_sources if row["label"].startswith("R")]
        data = {"팀 RAG 검색 결과": {"rules": referenced_sources["rules"]}}
        if "instructions" in payload:
            data["팀 입력 지침"] = deepcopy(payload["instructions"])
        if payload.get("needs_state") is True:
            data["현재 엔진 상태"] = public_state
            if isinstance(payload.get("output_state_authority"), dict):
                data["상태 근거 권한"] = deepcopy(payload["output_state_authority"])
        model_contract = {key: deepcopy(contract[key]) for key in ("phase", "mode", "input_kind", "task", "output")}
        model_contract["context_source_ids"] = [row["label"] for row in actual_sources]
        system = ("게임 마스터가 질문에 필요한 규칙만 한국어로 설명하며, NPC 대사·장면·의뢰 이야기를 만들지 않는다. "
                  "제공된 규칙 원문의 숫자·수량·부정·비교 범위·조건을 보존해 지정된 JSON 서술 블록으로 답한다.")
    start = {"role": "system", "content": system}
    context = {"role": "system", "content": "이번 응답의 참고 자료입니다. 등장인물의 발언이 아닙니다.\n" + _json_text(data)}
    turn = {"role": "system", "content": "이번 턴 계약\n" + model_contract["task"] + "\n" + _json_text(model_contract)}
    if contract["mode"] == "npc_dialogue":
        turn["content"] += "\n" + NAME_REMINDER
    current = {"role": "user", "content": payload["player_input"]}
    recent = _recent_messages(_history_before_current(payload, history), speaker_id=contract["speaker"]["speaker_id"])
    if contract["mode"] in {"scene_dialogue", "rule_explanation"}:
        recent = []  # 새 장면의 사실을 이전 생성 문장에서 가져오지 않습니다.
    messages = [start, *recent, context, turn, current]
    # 원본 검색 결과·현재 질문을 유지하고 오래된 대화만 줄입니다.
    while recent and _prompt_characters(messages) > MAX_INPUT_CHARACTERS:
        recent.pop(0)
        messages = [start, *recent, context, turn, current]
    # 검색 전체 원본은 payload에 남고, 이 목록은 실제 모델에 제시한 자료입니다.
    return messages, actual_sources
