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


def disclosure_writing_context(payload):
    """인물·의뢰의 공개된 지속 정보와 이번에 완료할 내용을 한 번만 연결합니다."""
    result = {}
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
            ("id", "source_card_id", "public_text") if key in row} for row in recent[-2:]]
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
