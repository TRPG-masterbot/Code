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
