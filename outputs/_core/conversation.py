# 출력 — 배준호 · 마지막 수정: 2026-12-16 17:07 (한국시간)
# 기준 출력의 함수 본문을 같은 실행 컨텍스트에서 사용합니다.
# 직접 import하지 않고 outputs._context에서 한 번 구성합니다.

# O3. 접속자별 대화와 프롬프트를 구성합니다.
# 아래 지침·최근 대화·팀 근거·확정 게임 상태가 실제 모델 입력이 됩니다.

# 출력 — 배준호 · 마지막 수정: 2026-12-16 17:07 (한국시간)
# 출력 실행 보조 함수: 노트북과 같은 전역 공간에서 원본 본문을 실행합니다.

# 출력 — 배준호 · 마지막 수정: 2026-12-16 17:07 (한국시간)
"""검색·모델 입력·공개할 내용·실제 표시 슬롯을 구분합니다.

공개 원장은 컨트롤러 소유입니다. 이 파일은 게임 상태를 바꾸지 않으며, 대사의
의미가 맞는지 자동 점수를 만들지 않습니다. 슬롯 검사는 정확도 평가가 아닙니다.
"""
from copy import deepcopy
import json


def pending_disclosures(payload):
    """현재 상대에게 아직 전달해야 할 source-owned 자료만 작은 사본으로 읽습니다."""
    rows = deepcopy((payload or {}).get("disclosure_obligations") or [])
    if not isinstance(rows, list):
        raise ValueError("공개할 내용은 목록이어야 합니다.")
    event = (payload or {}).get("engine_result") or {}
    phase = ((payload or {}).get("dialogue_state") or {}).get("phase")
    if (isinstance(event, dict) and event.get("confirmed") is True and phase == "action_result"
            and (payload or {}).get("action_kind") != "recontact"):
        for index, record in enumerate(event.get("public_event_records") or []):
            if not isinstance(record, dict) or record.get("knowledge_only") is True:
                continue
            kind, data = record.get("kind"), record.get("data") or {}
            if not (kind == "say" or kind == "combat" and data.get("encounter")):
                continue
            if isinstance(record.get("text"), str) and record["text"].strip():
                rows.append({"id": str(event.get("event_id") or "current") + ":outcome:" + str(index),
                    "kind": "executed_outcome", "source_event_id": event.get("event_id"),
                    "public_text": record["text"], "status": "pending"})
    actor = (payload or {}).get("actor_context") or {}
    current = actor.get("card_id") or actor.get("speaker_id") or (payload or {}).get("speaker_id")
    selected, seen = [], set()
    for row in rows:
        if not isinstance(row, dict) or row.get("status", "pending") != "pending":
            continue
        owner = row.get("owner_speaker_id") if "owner_speaker_id" in row else row.get("speaker_id")
        if ("owner_speaker_id" in row or "speaker_id" in row) and owner != current:
            continue
        identifier = row.get("id")
        text = row.get("public_text") or row.get("source_text")
        if not isinstance(identifier, str) or not identifier or identifier in seen:
            raise ValueError("공개할 내용에는 서로 다른 고유 ID가 필요합니다.")
        if not isinstance(text, str) or not text.strip():
            continue  # 아직 원문을 받지 못한 ID를 생성으로 채우지 않습니다.
        selected.append({key: deepcopy(row[key]) for key in (
            "id", "kind", "source_card_id", "source_action_id", "source_event_id", "owner_speaker_id") if key in row}
            | {"public_text": text.strip(), "status": "pending"})
        seen.add(identifier)
    return selected


def _completed_item_writing_context(value):
    """완료 영수증의 식별자·수량만 읽고 원문 로그나 임의 필드는 제외합니다."""
    if (not isinstance(value, dict) or value.get("authority") != "completed_engine_inventory_delta"
            or not isinstance(value.get("events"), list)):
        return None
    events = []
    for event in value["events"][-4:]:
        if (not isinstance(event, dict) or not isinstance(event.get("event_id"), str)
                or not event["event_id"]):
            continue
        action_rows, change_rows = event.get("source_actions"), event.get("item_changes")
        actions = [{"action_id": row["action_id"],
                    "label": row.get("label") if isinstance(row.get("label"), str) else None,
                    **{key: row.get(key) if type(row.get(key)) is bool else None for key in
                       ("once", "completed_once", "repeatable", "currently_available")}}
                   for row in (action_rows if isinstance(action_rows, list) else [])
                   if isinstance(row, dict) and isinstance(row.get("action_id"), str) and row["action_id"]]
        changes = [{"item_id": row["item_id"],
                    "item_name": row.get("item_name") if isinstance(row.get("item_name"), str) else None,
                    "quantity_change": row["quantity_change"], "current_quantity": row["current_quantity"]}
                   for row in (change_rows if isinstance(change_rows, list) else [])
                   if isinstance(row, dict) and isinstance(row.get("item_id"), str) and row["item_id"]
                   and type(row.get("quantity_change")) is int and row["quantity_change"] != 0
                   and type(row.get("current_quantity")) is int and row["current_quantity"] >= 0]
        if actions and changes:
            events.append({"event_id": event["event_id"], "source_actions": actions, "item_changes": changes})
    if not events:
        return None
    return {"room_id": value.get("room_id") if isinstance(value.get("room_id"), str) else None,
            "authority": "completed_engine_inventory_delta", "scope": "recent_up_to_four_not_complete_history",
            "events": events}


def disclosure_writing_context(payload):
    """인물·의뢰의 공개된 지속 정보와 이번에 완료할 내용을 한 번만 연결합니다."""
    result = {}
    completed = _completed_item_writing_context((payload or {}).get("completed_room_item_changes"))
    if completed:
        result["현재 장소에서 완료된 물품 변경"] = completed
        result["현재 물품 상태의 우선순위"] = (
            "완료된 물품 변경과 현재 수량이 초기 카드의 선택 제안보다 우선한다. "
            "once=true이고 completed_once=true인 일회성 같은 출처의 재획득을 미실행 선택지처럼 제안하지 않는다. "
            "repeatable=true인 같은 행동의 새 구매는 현재 선택지·재고·소지금에 따른다. "
            "설명 질문만으로 조사·발견·획득·구매를 다시 실행하지 않는다. "
            "과거 획득은 현재 보유를 뜻하지 않으므로 현재 수량을 따른다. "
            "단순히 같은 종류의 소지품이 있다는 이유로 다른 출처의 새 물품까지 획득 완료로 간주하지 않는다.")
    world_policy = (payload or {}).get("world_policy")
    if isinstance(world_policy, dict) and world_policy:
        result["사용자가 정한 현재 세계 정책"] = deepcopy(world_policy)
    profile = (payload or {}).get("speaker_profile")
    if isinstance(profile, dict) and profile:
        allowed = ("card_id", "speaker_id", "name", "public_text", "first_person_facts", "facts", "style", "voice", "role",
                   "disposition", "knowledge", "limitations", "sensory_limits", "relationships", "known_contacts")
        result["화자의 공개 인물 설정"] = {key: deepcopy(profile[key]) for key in allowed if key in profile}
    quests = (payload or {}).get("quest_context")
    if isinstance(quests, (dict, list)) and quests:
        result["현재 상대와의 의뢰 기록"] = deepcopy(quests)
    # 마지막 공개의 원문도 작은 대화 문맥으로 남깁니다. 모델의 옛 대사에서
    # 내용을 복원하지 않으며, 표시 완료를 매 차례의 새 공개 의무로 만들지 않습니다.
    actor = (payload or {}).get("actor_context") or {}
    current = actor.get("card_id") or actor.get("speaker_id") or (payload or {}).get("speaker_id")
    recent = [row for row in (payload or {}).get("disclosure_obligations", [])
              if isinstance(row, dict) and row.get("status") == "displayed"
              and isinstance(row.get("public_text"), str)
              and (not ({"owner_speaker_id", "speaker_id"} & row.keys())
                   or row.get("owner_speaker_id", row.get("speaker_id")) == current)]
    if recent:
        result["최근 공개된 대화 근거"] = [{key: deepcopy(row[key]) for key in
            ("id", "source_card_id", "source_action_id", "public_text") if key in row} for row in recent[-2:]]
    obligations = pending_disclosures(payload)
    if obligations:
        result["공개할 내용"] = obligations
        result["이번 응답의 완료 방식"] = {
            "deliveries": "각 ID마다 {kind, speaker_id, text}. text는 현재 화자가 직접 말하거나 GM이 서술하는 실제 완성 본문",
            "blocks": "빈 목록. 필요한 감정·반응도 같은 deliveries 본문 안에서 완료 내용과 함께 표현",
            "source_is_script": False}
    return result


def disclosure_source_flow(payload, provided_sources, messages, report):
    """실제 전달·표시 슬롯을 기록합니다. 포함 의미를 자동으로 평가하지 않습니다."""
    retrieved = []
    for group in ("rule_results", "scenario_results"):
        for index, row in enumerate((payload.get("retrieval") or {}).get(group, []), 1):
            retrieved.append({"source_id": ("R" if group == "rule_results" else "S") + str(index),
                "card_id": row.get("card_id") or (row.get("metadata") or {}).get("card_id")})
    passed = [{"source_id": row.get("label"), "card_id": (row.get("metadata") or {}).get("card_id")
               or row.get("card_id")} for row in provided_sources or []]
    actual_ids = []
    for message in messages or []:
        if message.get("role") != "system":
            continue
        _, separator, raw = message.get("content", "").partition("\n")
        if not separator:
            continue
        try:
            context = json.loads(raw)
        except (ValueError, TypeError):
            continue
        if isinstance(context, dict):
            actual_ids.extend(row["id"] for row in context.get("공개할 내용", [])
                              if isinstance(row, dict) and isinstance(row.get("id"), str))
    required = pending_disclosures(payload)
    shown = deepcopy((report or {}).get("displayed_disclosures") or [])
    shown_ids = {row["id"] for row in shown}
    return {"retrieved": retrieved, "passed": passed,
            "must_disclose": [{key: row.get(key) for key in ("id", "kind", "source_card_id", "source_event_id")} for row in required],
            "passed_disclosure_ids": list(dict.fromkeys(actual_ids)), "displayed_disclosures": shown,
            "omitted_disclosure_ids": [row["id"] for row in required if row["id"] not in shown_ids],
            "missing_source_ids": [row.get("source_card_id") for row in payload.get("disclosure_obligations", [])
                if isinstance(row, dict) and row.get("status", "pending") == "pending"
                and not (row.get("public_text") or row.get("source_text"))],
            "semantic_verified": False, "scope": "retrieved_passed_and_rendered_content_slots_only"}


OPENING_LINES = {'scn-s1-npc-halvik': {'name': '할빅',
                       'text': '어서 오시오. 나는 이 마을의 촌장 할빅이오. 괜찮다면 마을 사정을 잠시 들어 주겠소?',
                       'source_text_sha256': 'cfdcd8cd66c9b17241528171d3d2c0c2ec7ee0607b7107d84b2ee8e9a01b1e55',
                       'speech_register': 'hao'},
 'scn-s1-npc-mera': {'name': '메라',
                     'text': '나는 이 우물을 지키던 메라요. 눈이 어두우니 조금 가까이 와서 말해 주구려. 무슨 일로 찾아왔소?',
                     'source_text_sha256': '7d8be9e059626c2154c0afa6ec69c0df3b55e9fadf8fa6d65d3df06bead59025',
                     'speech_register': 'elder'},
 'scn-q1-npc-sera': {'name': '세라',
    'text': '새로 오신 분이시군요? 안녕하세요. 저는 세라라고 해요. 남편 토브와 딸 리나가 사라졌어요. 혹시 제 이야기를 조금 들어 주실 수 있을까요?',
                     'source_text_sha256': '07a11e622d7a7142a0f6eb28f4af172b16c348bfe50b192195248044b6962473',
                     'speech_register': 'polite'},
 'scn-m-npc-smith': {'name': '그란',
                     'text': '나는 대장장이 그란이오. 연장을 손보러 왔소, 아니면 필요한 물건이 있소?',
                     'source_text_sha256': '95346dab2bfdf63f74bdec9a4ea8a2d2c0313dbd94e8f7cec3d24b7c59ad896d',
                     'speech_register': 'hao'},
 'scn-m-npc-innkeeper': {'name': '오단',
                         'text': '어서 오세요. 저는 이 여관의 주인 오단입니다. 묵을 곳이나 잠시 쉬어 갈 곳을 찾으시나요?',
                         'source_text_sha256': '17c3c57fce93d5da390033cf474cfa47753922f77d7e819db5d3951a1416bc4b',
                         'speech_register': 'polite'}}


def _json_text(value):
    """한글을 유지해 직렬화하고, 엔진의 set은 순서가 일정한 목록으로 바꿉니다."""
    def fallback(item):
        if isinstance(item, set):
            return sorted(item, key=str)
        raise TypeError("JSON으로 전달할 수 없는 값입니다: " + type(item).__name__)
    return json.dumps(value, ensure_ascii=False, default=fallback)


def output_speaker(payload, npc_name=None):
    """호출자가 지정한 현재 NPC를 우선합니다. 이름이 없으면 GM 장면입니다."""
    if npc_name is not None:
        return canonical_npc_name(npc_name)
    return canonical_npc_name(payload.get("npc_name") or (payload.get("actor_context") or {}).get("name") or "")


def _recent_messages(history, *, speaker_id=None):
    """모델에 필요한 최근 발언만 복사하고 원본 대화 기록은 보존합니다.

    NPC가 지정되면 그 NPC의 직접 대사만 가져옵니다. 생성된 배경·몸짓이나 다른
    인물의 발언을 현재 NPC의 기억으로 다시 넣지 않습니다. 지정이 없는 GM·추천
    호출은 기존의 일반 대화 구성을 사용합니다.
    """
    messages = []
    for row in normalize_history(history)[-HISTORY_MESSAGES:]:
        if row.get("knowledge_only") is True or row.get("kind") == "card":
            continue  # 참고 카드나 예시를 실제 발언 이력으로 승격하지 않습니다.
        content = row["content"]
        if row["role"] == "user" and speaker_id and row.get("input_kind") == "action":
            # 실제 입력 메타데이터가 행동이라고 할 때만 구분합니다. 문장에 이름이
            # 있거나 '간다'로 끝난다는 이유로 과거 입력의 종류를 추측하지 않습니다.
            content = _json_text({"input_kind": "action", "text": content})
        elif row["role"] == "assistant":
            # 동일 대사를 aggregate text와 blocks에 두 번 넣지 않습니다.
            record = {"trust": "previous_utterance"}
            if isinstance(row.get("blocks"), list) and row["blocks"]:
                blocks = [block for block in row["blocks"] if isinstance(block, dict)]
                if speaker_id:
                    blocks = [block for block in blocks if block.get("kind") == "speech"
                              and block.get("speaker_id") == speaker_id]
                    if not blocks:
                        continue
                record["blocks"] = [{key: deepcopy(block[key]) for key in
                    ("kind", "speaker_id", "speaker", "text") if key in block}
                    for block in blocks]
            else:
                if speaker_id and (isinstance(row.get("blocks"), list)
                        or row.get("speaker_id") != speaker_id or row.get("kind") == "narration"):
                    continue  # 직접 대사나 화자를 확인할 수 없는 이력은 NPC에게 넘기지 않습니다.
                record["text"] = content
                for key in ("speaker_id", "speaker", "kind"):
                    if key in row:
                        record[key] = deepcopy(row[key])
            content = _json_text(record)
        messages.append({"role": row["role"], "content": content})
    return messages


def _speaker_context(payload):
    """실제 장면의 허용 화자와 대화 단계만 연결하며 인적 사항은 만들지 않습니다."""
    from response_guard import allowed_speaker_map
    allowed = allowed_speaker_map(payload)
    return {"allowed_speakers": [{"speaker_id": identifier, "name": name}
                                 for identifier, name in allowed.items()],
            "dialogue_state": deepcopy(payload.get("dialogue_state") or {})}


def _with_speaker_whitelist(payload, npc_name=None):
    """엔진 목록이 없는 직접 JSON 호출에는 명시된 현재 화자의 ID만 연결합니다.

    인적 사항을 만들지 않고 호출자의 ID 또는 검색 원문의 공개 이름 머리말만 읽습니다.
    엔진이 allowed_speakers를 명시했으면 빈 목록도 그대로 존중합니다.
    """
    result = deepcopy(payload)
    # 명시된 현재 대화 상대를 검증 계층에도 전달합니다. 새 인물 정보는 만들지 않습니다.
    if npc_name is not None:
        result["npc_name"] = canonical_npc_name(npc_name)
    if "allowed_speakers" in payload:
        return result
    speaker = output_speaker(payload, npc_name)
    actor = payload.get("actor_context") or {}
    identifier = payload.get("speaker_id") or actor.get("speaker_id") or actor.get("card_id")
    allowed = []
    if speaker and isinstance(identifier, str) and identifier:
        allowed = [{"speaker_id": identifier, "name": speaker}]
    elif speaker:
        for row in (payload.get("retrieval") or {}).get("scenario_results", []):
            identifier = row.get("card_id") or (row.get("metadata") or {}).get("card_id")
            heading, separator, _ = row.get("text", "").partition(" —")
            if separator and heading.strip() == speaker and isinstance(identifier, str) and identifier:
                allowed = [{"speaker_id": identifier, "name": speaker}]
                break
    result["allowed_speakers"] = allowed
    return result


def _utterance_task(payload):
    """엔진의 역할·단계를 작은 턴 계약으로 묶습니다. 인물별 대사를 만들지 않습니다.

    첫 만남의 마지막 입력은 대개 '누구와 이야기한다'는 행동 표시문입니다.
    이를 이미 한 대사로 해석하지 않도록, 이번에 누가 어떤 목적으로 말하는지
    자료와 별도로 명시합니다. 근거 참조는 이미 받은 I3의 문장에만 연결합니다.
    """
    from response_guard import response_requirements
    requirements = response_requirements(payload)
    dialogue = payload.get("dialogue_state") or {}
    phase = requirements["phase"]
    input_kind = dialogue.get("last_input_kind")
    if input_kind not in {"speech", "action"}:
        input_kind = "action" if phase in {"first_contact", "action_result"} else "speech"
    # 응답 방식이 단계보다 먼저입니다. 예를 들어 첫 인사 전 규칙 질문을
    # 받았어도 GM의 규칙 설명을 NPC 자기소개로 바꾸지 않습니다.
    if requirements["mode"] == "rule_explanation":
        task = "팀 룰 근거로 현재 규칙 질문을 짧게 설명한다. 실제 게임의 판정 결과는 엔진 확정 자료와 구분한다."
    elif requirements["mode"] == "scene_dialogue":
        task = "이번 입력에 관련된 공개 장면과 엔진 확정 결과를 필요한 만큼 설명한다. 대사가 필요하면 현재 허용된 인물만 말한다."
    elif phase == "first_contact":
        task = ("현재 NPC가 처음 인사하는 차례다. 원문의 역할에 맞춰 자신을 소개하고 상대의 용건을 받는다. "
                "첫 만남의 진행 안내가 제공됐으면 지금 이용할 수 있는 도움과 지정된 다음 준비 대상·장소를 짧게 연결한다. "
                "이미 확정된 행동이 있다면 그 결과를 반영한다.")
        if input_kind == "speech":
            task += " 실제 질문을 받았다면 짧게 소개한 뒤 그 질문에 답한다."
    elif phase == "action_result" and payload.get("action_kind") == "recontact":
        task = ("현재 NPC와 대화를 다시 이어가는 차례다. 최근 실제 대화에서 상대가 한 말을 받아 짧게 응답한다. "
                "말을 다시 건 행위를 의뢰 수락·수색 수행·물품 전달로 바꾸지 않는다. "
                "이미 설명한 부탁을 처음부터 반복하거나, 부탁한 사람이 수행하겠다고 약속하지 않는다.")
    elif phase == "action_result":
        task = ("이번에 누가 무엇을 실행했고 어떤 결과가 확정됐는지에 반응한다. "
                "현재 NPC는 상대방의 행동에 자기 입장에서 답한다. "
                "수락·제안과 실제 전달 완료를 구분한다. 전달이 확정됐으면 보낸 쪽·받은 쪽·물건·수량을 유지하며, "
                "전달 자료에 있는 용도를 자연스럽게 설명한다.")
    else:
        task = "현재 질문이나 제안에 먼저 1~3문장으로 직접 답한다."
    confirmed_event = payload.get("engine_result")
    confirmed_event = confirmed_event if isinstance(confirmed_event, dict) else {}
    handovers = payload.get("item_handovers") or confirmed_event.get("item_handovers") or []
    handovers = handovers if isinstance(handovers, list) else []
    if phase == "action_result" and any(isinstance(row, dict) and row.get("confirmed") is True for row in handovers):
        # 인물이나 아이템 이름을 조건으로 검사하지 않고 실제 전달 영수증에 반응합니다.
        task += " 이번에는 전달이 완료됐으므로 건넨 물건과 자료에 명시된 용도를 먼저 설명한다."
    if requirements["mode"] == "npc_dialogue":
        task += " 현재 NPC가 직접 말한다. 공개할 내용은 완성하고 나머지는 짧게 답한다. 진행 안내는 현재 질문과 연결될 때만 덧붙인다."
    target = requirements["target_speaker_id"]
    speaker_sources = []
    for index, row in enumerate((payload.get("retrieval") or {}).get("scenario_results", []), 1):
        identifier = row.get("card_id") or (row.get("metadata") or {}).get("card_id")
        if target and identifier == target:
            speaker_sources.append("S" + str(index))
    context_ids = [prefix + str(index) for prefix, key in (("R", "rule_results"), ("S", "scenario_results"))
        for index, _ in enumerate((payload.get("retrieval") or {}).get(key, []), 1)]
    if requirements["mode"] == "npc_dialogue" and phase == "first_contact":
        context_ids = speaker_sources  # 첫 인사는 현재 인물의 소개·용건에 집중합니다.
        if not speaker_sources:
            # 검색되지 않은 인물 설정을 채우기 위해 다른 카드나 기억을 뒤지지 않습니다.
            task = "현재 NPC가 처음 말을 건넨다. 제공된 이름으로 짧게 인사하고, 자료에 없는 개인 사정이나 부탁은 만들지 않는다."
    return {"phase": phase, "mode": requirements["mode"], "input_kind": input_kind,
        "input_meaning": "플레이어의 행동 표시문" if input_kind == "action" else "플레이어가 한 말",
        "speaker": {"speaker_id": target, "name": requirements["target_name"] or "게임 마스터"},
        "listener": _npc_view(_engine_data(dialogue.get("listener"))) if requirements["mode"] == "npc_dialogue" else _engine_data(dialogue.get("listener")),
        "performer": _npc_view(_engine_data(payload.get("action_subject") or dialogue.get("performer"))) if requirements["mode"] == "npc_dialogue" else _engine_data(payload.get("action_subject") or dialogue.get("performer")),
        "speaker_source_ids": speaker_sources, "context_source_ids": context_ids, "task": task,
        "output": {key: requirements[key] for key in ("speech_required", "narration_allowed", "max_blocks")}}


def _npc_view(value):
    """엔진의 플레이어 이름을 NPC가 이미 들은 정보로 제공하지 않습니다.

    typed player 역할과 엔진 hero·player 구조의 식별 이름만 모델용 사본에서 뺍니다. 실제 사용자 발언,
    팀 근거·저장 이력·게임 상태·화면의 캐릭터 이름은 바꾸지 않습니다.
    """
    if isinstance(value, dict):
        result = {key: _npc_view(child) for key, child in value.items()}
        for key in ("hero", "player"):
            if isinstance(result.get(key), dict):
                for name_key in ("id", "name", "speaker_id", "speaker"):
                    result[key].pop(name_key, None)
        if value.get("kind") == "player":
            for key in ("id", "name", "speaker_id", "speaker"):
                result.pop(key, None)
        return result
    if isinstance(value, list):
        return [_npc_view(child) for child in value]
    return deepcopy(value)


def _story_context(payload):
    """현재 진행 단계와 안내만 복사합니다. 원문 카드나 새 인물 설정을 만들지 않습니다."""
    value = payload.get("story_progression")
    return _engine_data(value) if isinstance(value, dict) else {}


def _speech_style(identifier):
    """모든 NPC 생성 경로에 같은 한국어 말투 설명을 제공합니다.

    영문 분류값은 원본 인사 설정에 보존하고 모델에는 의미가 명확한 설명을
    전달합니다. 인물별 정답 대사를 만들거나 카드의 성격 문장을 바꾸지 않습니다.
    """
    register = OPENING_LINES.get(identifier, {}).get("speech_register")
    descriptions = {
        "polite": "상대를 존중하는 공손한 해요체(~해요, ~예요, ~주세요). 한 응답 안에서 높임말 수준을 유지한다.",
        "hao": "상대를 존중하는 하오체. 말끝을 '~하오', '~겠소', '~이오' 계열로 일관되게 맞춘다.",
        "elder": "차분하고 공손한 옛말투. 상대를 낮추지 않고 높임말 수준과 말끝을 일정하게 유지한다."}
    return {"description": descriptions.get(register, "최근 직접 대사의 높임말 수준과 종결형을 유지한다.")}


def _current_interaction_contract(payload):
    """화면에 실제 공개된 현재 요청만 작은 읽기 자료로 제공합니다.

    제안·수락·지급은 서로 다른 상태입니다. 모델의 대사나 선언으로 상태를
    바꾸지 않으며, 공개하지 않은 선택지의 본문이나 보상을 여기서 추출하지 않습니다.
    """
    offer = payload.get("confirmed_offer")
    public = None
    if isinstance(offer, dict) and offer.get("status") in {"offered", "accepted", "reported", "completed"}:
        issuer = offer.get("issuer") or {}
        speaker = output_speaker(payload)
        if not speaker or issuer.get("name") == speaker:
            public = _npc_view(_engine_data({key: deepcopy(offer[key]) for key in (
                "event_id", "request_id", "source_choice_id", "issuer", "status", "purpose",
                "acceptance_label", "on_acceptance", "terms", "payments", "reported", "completed") if key in offer}))
            # 수락 문구의 '찾는다'를 의뢰인이 할 일로 옮기지 않도록 역할을 명시합니다.
            # 이는 공개 의뢰의 수락 주체이며, 수락·지급 완료를 새로 선언하지 않습니다.
            public["acceptor"] = {"kind": "player"}
            public["performer"] = {"kind": "player"}
    return {"state_authority": "engine", "dialogue_commits_effects": False,
            "public_request": public,
            "scope": "공개한 조건과 실제 실행은 구분한다. 확인된 보상·물품·행동 범위에서 제안하고 완료는 엔진 결과를 따른다."}


def _revealed_public_references(payload, engine_result):
    """이번에 실제 공개한 카드 ID와 일치하는 원본 I3 문장만 연결합니다.

    카드의 본문·순위·출처는 수정하지 않습니다. 공개된 지식과 실행된 효과를
    분리하며, 검색되지 않은 본문을 별도 카드 캐시에서 보충하지 않습니다.
    """
    event = validate_engine_result(engine_result)
    identifiers = event.get("revealed_card_ids") or []
    if not isinstance(identifiers, list) or any(not isinstance(value, str) for value in identifiers):
        raise ValueError("공개한 카드 ID는 문자열 목록이어야 합니다.")
    requested = list(dict.fromkeys(identifiers))
    _, sources = build_context(payload)
    provided = []
    matched = []
    for source in sources:
        metadata = source.get("metadata") or {}
        identifier = metadata.get("card_id")
        if not identifier:
            rows = payload["retrieval"].get("scenario_results", [])
            if source["label"].startswith("S"):
                identifier = rows[int(source["label"][1:]) - 1].get("card_id")
        if source["label"].startswith("S") and identifier in requested:
            provided.append(deepcopy(source))
            matched.append(identifier)
    return provided, {"revealed_card_ids": requested, "provided_card_ids": list(dict.fromkeys(matched)),
                      "missing_card_ids": [identifier for identifier in requested if identifier not in matched]}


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
