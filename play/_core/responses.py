# 출력 — 배준호 · 마지막 수정: 2026-12-18 09:58 (한국시간)
# 기준 출력의 함수 본문을 같은 실행 컨텍스트에서 사용합니다.
# 직접 import하지 않고 outputs._context에서 한 번 구성합니다.

# O4. Ollama에 생성 요청을 보내고 NPC 대사와 행동 결과를 만듭니다.
# 스트리밍·형식 검사·오류 정리는 보조 함수가 담당합니다.

# 출력 실행 보조 함수: 노트북과 같은 전역 공간에서 원본 본문을 실행합니다.

"""모든 응답에 같은 출력 형식을 적용합니다.

시나리오 사실이나 특정 인물의 관계를 문장 규칙으로 판정하지 않습니다.
본문 유무·한국어 출력·내부 대화 형식과 이번 턴의 화자·표현 종류를 확인합니다.
인물 관계나 사건 내용의 사실 정확도를 이 검사만으로 보장하지 않습니다.
"""
from html import unescape
from copy import deepcopy
import json
import re
_HAN = re.compile(r"[\u3007\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U0003347f]")
_PROTOCOL = re.compile(r"<\|(?:im_start|im_end|endoftext|start_header_id|end_header_id)\|>|</?think>")
_HANGUL = re.compile(r"[\uac00-\ud7a3]")


class ResponseValidationError(ValueError):
    """잘못된 블록의 위치와 이유를 진단에 남기는 형식 오류입니다."""
    def __init__(self, report):
        self.guard_report = report
        super().__init__(report["hard_issues"][0]["message"])


def _rejected_response(code, message, **detail):
    issue = {"code": code, "message": message, "severity": "error", **detail}
    return ResponseValidationError({"status": "rejected", "issues": [issue],
        "warnings": [], "hard_issues": [issue], "scope": "format_and_language_only",
        "semantic_accuracy_evaluated": False})


# 말투별로 문장 끝에 오면 안 되는 종결형입니다. 명사로 끝난 문장은 보지 않습니다.
_REGISTER_BANNED = {
    "hao": ("요", "라", "해", "야", "다"),       # 하오체 인물이 해요체·해라체·반말로 끝냄
    "elder": ("라", "해", "야", "다"),           # 옛말투 노인이 상대를 낮춰 끝냄
    "polite": ("라", "해", "야", "다", "오", "소")}  # 해요체 인물이 해라체·반말·하오체로 끝냄


def register_issue(text, identifier, payload=None):
    """말투 차이는 경고로 남깁니다. 이름과 확인된 원문 인용은 종결형으로 보지 않습니다."""
    registry = globals().get("OPENING_LINES")
    register = (registry.get(identifier) or {}).get("speech_register") if isinstance(registry, dict) else None
    banned = _REGISTER_BANNED.get(register)
    if not banned or not isinstance(text, str):
        return None
    known_names = {row.get("name") for row in registry.values() if isinstance(row, dict)}
    data = payload if isinstance(payload, dict) else {}
    known_names.update(row.get("name") for row in data.get("allowed_speakers", []) if isinstance(row, dict))
    sources = [row.get("text") for row in (data.get("retrieval") or {}).get("scenario_results", [])
               if isinstance(row, dict)]
    sources.append((data.get("speaker_profile") or {}).get("public_text"))
    sources.extend(row.get("public_text") for row in data.get("disclosure_obligations", [])
                   if isinstance(row, dict) and row.get("status", "pending") == "pending")
    public_texts = [unescape(source) for source in sources if isinstance(source, str)]
    # 모델이 임의로 붙인 따옴표는 제외하지 않습니다. 제공된 공개 원문의 정확한
    # 인용만 말투 검사에서 빼며, 블록·화자·언어와 보호 사실 검사는 그대로 적용합니다.
    def quoted(match):
        inner = match.group(1) if match.group(1) is not None else match.group(2)
        return " " if inner and any(inner in source for source in public_texts) else match.group()
    checked_text = re.sub(r'“([^”]+)”|"([^"\n]+)"', quoted, unescape(text))
    for sentence in re.split(r"[.!?…\n]+", checked_text):
        words = re.sub(r"[\"'“”‘’()\[\],~\s]+$", "", sentence.strip()).split()
        if len(words) < 2:
            continue                      # 짧은 감탄·이름 부르기는 말투 판단에서 뺍니다
        last = words[-1]
        if last in known_names or not re.search(r"[가-힣]$", last) or last.endswith(("니다", "니까")):
            continue                      # 숫자·영문으로 끝난 문장, 격식체(~습니다)는 허용
        if last.endswith(banned):
            return {"code": "speech_register", "severity": "warning",
                    "message": f"이 인물은 정해진 말투를 한 응답 안에서 유지해야 합니다. '{last}'로 끝난 문장의 말끝을 고쳐 쓰세요."}
    return None


def _language_issue(text):
    """대부분 한국어인 긴 본문의 소수 한자는 경고로 구별합니다.

    글자를 임의로 지우거나 바꾸지 않습니다. 이 검사는 문장 의미나 사실을
    보장하지 않으며, 한자가 중심인 응답은 이전처럼 표시를 막습니다.
    """
    decoded = unescape(text)
    matches = list(_HAN.finditer(decoded))
    if not matches:
        return None
    hangul = len(_HANGUL.findall(decoded))
    isolated = len(matches) <= 2 and hangul >= 20 and len(matches) / (hangul + len(matches)) <= .03
    return {"code": "language_mixed_characters" if isolated else "language",
        "message": "한국어 본문에 소수의 한자가 섞여 있습니다." if isolated else "본문을 한국어로 작성해야 합니다.",
        "severity": "warning" if isolated else "error", "hangul_count": hangul,
        "han_count": len(matches), "characters": [{"character": match.group(),
            "codepoint": "U+%04X" % ord(match.group()), "decoded_text_offset": match.start()}
            for match in matches]}


def first_han_index(text):
    """공개 본문의 한자 문자 위치를 반환합니다. 없으면 -1입니다."""
    found = _HAN.search(text) if isinstance(text, str) else None
    return found.start() if found else -1


def contains_han(text):
    """한자 포함 여부만 확인합니다. 표시 차단 여부는 inspect_response로 정합니다."""
    return isinstance(text, str) and first_han_index(unescape(text)) >= 0


def _contains_response_json(text):
    """대사 안에 다시 들어간 출력 계약 객체를 찾습니다.

    모델의 전체 응답은 JSON이지만 각 text 필드는 사람이 읽을 본문입니다.
    본문 중간에 blocks 또는 speech 객체가 섞여도 원시 출력 구조로 판단합니다.
    인물 이름·사건 내용·일반 JSON의 의미는 검사하지 않습니다.
    """
    decoder = json.JSONDecoder()
    for match in re.finditer(r"\{", text):
        try:
            value, _ = decoder.raw_decode(text, match.start())
        except ValueError:
            continue
        if not isinstance(value, dict):
            continue
        if isinstance(value.get("blocks"), list):
            return True
        if {"kind", "speaker_id", "text"} <= value.keys() and value.get("kind") in {"speech", "narration"}:
            return True
    return False


def inspect_response(text, payload=None, npc_name=None, engine_result=None):
    """본문 형식의 문제 목록을 반환합니다. 사실 정확도나 게임 상태를 판정하지 않습니다."""
    issues = []
    if not isinstance(text, str) or not text.strip():
        issues.append({"code": "empty_response", "message": "표시할 본문이 비어 있습니다."})
    else:
        language = _language_issue(text)
        if language:
            issues.append(language)
    if isinstance(text, str) and _PROTOCOL.search(text):
        issues.append({"code": "protocol", "message": "내부 모델 형식을 본문에 표시할 수 없습니다."})
    if isinstance(text, str) and _contains_response_json(text):
        issues.append({"code": "protocol", "message": "응답 구조 대신 대화 본문만 필요합니다."})
    if isinstance(text, str) and text.lstrip().startswith("```"):
        issues.append({"code": "format", "message": "코드 블록 대신 대화 본문이 필요합니다."})
    if isinstance(text, str) and text.lstrip().startswith(("{", "[")):
        try:
            structured = json.loads(text)
        except ValueError:
            structured = None
        if isinstance(structured, (dict, list)):
            issues.append({"code": "format", "message": "JSON 대신 대화 본문이 필요합니다."})
    warnings = [issue for issue in issues if issue.get("severity") == "warning"]
    hard = [issue for issue in issues if issue.get("severity") != "warning"]
    return {"status": "rejected" if hard else "passed_with_warnings" if warnings else "passed",
            "issues": issues, "warnings": warnings, "hard_issues": hard,
            "scope": "format_and_language_only", "semantic_accuracy_evaluated": False}


def allowed_speaker_map(payload):
    """엔진이 공개한 현장 화자의 ID와 표시 이름만 읽습니다."""
    rows = (payload or {}).get("allowed_speakers", [])
    if not isinstance(rows, list):
        raise ValueError("allowed_speakers는 목록이어야 합니다.")
    result = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("허용 화자는 ID와 이름이 있는 객체여야 합니다.")
        identifier, name = row.get("speaker_id") or row.get("card_id"), row.get("name")
        if not isinstance(identifier, str) or not identifier or not isinstance(name, str) or not name.strip():
            raise ValueError("허용 화자에는 실제 ID와 표시 이름이 필요합니다.")
        if identifier in result and result[identifier] != name:
            raise ValueError("동일한 화자 ID의 표시 이름이 다릅니다.")
        result[identifier] = name
    return result


def response_requirements(payload):
    """현재 턴의 표현 계약을 엔진이 제공한 역할 정보로 정합니다.

    대화 중인 NPC의 이름·ID는 허용 화자 목록과 일치해야 합니다. 이름이
    없거나 서로 다른 인물 정보가 섞이면 임의의 인물을 골라 보완하지 않습니다.
    GM 장면에는 공개된 여러 화자가 등장할 수 있고, 규칙 설명은 GM 서술입니다.
    """
    data = {} if payload is None else payload
    if not isinstance(data, dict):
        raise ValueError("응답 자료는 dict여야 합니다.")
    allowed = allowed_speaker_map(data)
    actor = data.get("actor_context") or {}
    state = data.get("dialogue_state") or {}
    if not isinstance(actor, dict) or not isinstance(state, dict):
        raise ValueError("현재 인물과 대화 단계는 객체여야 합니다.")
    current = state.get("current_speaker") or {}
    if not isinstance(current, dict):
        raise ValueError("현재 화자는 객체여야 합니다.")

    # 명시된 현재 NPC를 찾습니다. 허용 목록에 있는 인물 전부를 현재 화자로
    # 취급하지 않으므로, 같은 장소의 다른 NPC가 대신 대답하지 않습니다.
    names = [data.get("npc_name")]
    identifiers = [data.get("speaker_id")]
    if actor.get("kind") in (None, "npc"):
        names.append(actor.get("name"))
        identifiers.extend((actor.get("speaker_id"), actor.get("card_id")))
    if current.get("kind") in (None, "npc"):
        names.append(current.get("name"))
        identifiers.extend((current.get("speaker_id"), current.get("card_id")))
    if any(value is not None and not isinstance(value, str) for value in names + identifiers):
        raise ValueError("현재 NPC의 이름과 ID는 문자열이어야 합니다.")
    names = {name.strip() for name in names if isinstance(name, str) and name.strip()}
    identifiers = {identifier for identifier in identifiers if isinstance(identifier, str) and identifier}
    mode = data.get("response_mode")
    if mode in (None, ""):
        mode = "npc_dialogue" if names or identifiers else "scene_dialogue"
    if mode not in {"npc_dialogue", "scene_dialogue", "rule_explanation"}:
        raise ValueError("응답 방식은 NPC 대화·GM 장면·규칙 설명 중 하나여야 합니다.")
    phase = state.get("phase") or "continue"
    if not isinstance(phase, str):
        raise ValueError("대화 단계는 문자열이어야 합니다.")

    target_id, target_name = None, None
    if mode == "npc_dialogue":
        if actor.get("kind") not in (None, "npc") or current.get("kind") not in (None, "npc"):
            raise ValueError("NPC 대화의 현재 화자는 NPC여야 합니다.")
        if len(names) > 1 or len(identifiers) > 1:
            raise ValueError("현재 NPC의 이름 또는 ID가 서로 다릅니다.")
        if identifiers:
            target_id = next(iter(identifiers))
            if target_id not in allowed:
                raise ValueError("현재 NPC의 ID가 허용 화자 목록에 없습니다.")
            if names and next(iter(names)) != allowed[target_id].strip():
                raise ValueError("현재 NPC의 이름과 허용 ID가 다른 인물을 가리킵니다.")
        elif names:
            name = next(iter(names))
            matches = [identifier for identifier, display in allowed.items() if display.strip() == name]
            if len(matches) == 1:
                target_id = matches[0]
        if target_id is None:
            raise ValueError("NPC 대화에는 현재 인물의 고유한 허용 ID가 필요합니다.")
        target_name = allowed[target_id]

    return {"mode": mode, "phase": phase, "target_speaker_id": target_id, "target_name": target_name,
        "speech_required": mode == "npc_dialogue",
        # 선택지에 없는 행동(즉흥 행동)은 NPC 대화 중이어도 GM이 시도와 결과를 서술할 수 있습니다.
        "narration_allowed": mode != "npc_dialogue" or bool((data.get("story_progression") or {}).get("improvised_action")),
        "max_blocks": 3 if mode == "rule_explanation" else 2 if mode == "npc_dialogue" else 8}


def response_blocks_schema(payload):
    """현재 턴의 화자·표현 종류·블록 수를 제약하는 Ollama용 JSON 스키마입니다."""
    def block_schema(kind, speaker):
        return {"type": "object", "properties": {
            "kind": {"type": "string", "enum": [kind]},
            "speaker_id": speaker, "text": {"type": "string", "minLength": 1}},
            "required": ["kind", "speaker_id", "text"], "additionalProperties": False}
    # GM 설명은 이름 없는 narration, NPC 직접 대사는 실제 ID가 있는 speech입니다.
    # 화면은 이 ID로 초상화를 고르므로 모델이 표시 이름을 임의로 쓰지 않습니다.
    requirements = response_requirements(payload)
    variants = []
    if requirements["narration_allowed"]:
        variants.append(block_schema("narration", {"type": "null"}))
    identifiers = ([requirements["target_speaker_id"]] if requirements["mode"] == "npc_dialogue"
                   else list(allowed_speaker_map(payload)) if requirements["mode"] == "scene_dialogue" else [])
    if identifiers:
        variants.append(block_schema("speech", {"type": "string", "enum": identifiers}))
    item = variants[0] if len(variants) == 1 else {"anyOf": variants}
    obligations = pending_disclosures(payload)
    properties = {"blocks": {"type": "array", "minItems": 1,
                             "maxItems": requirements["max_blocks"], "items": item}}
    required = ["blocks"]
    if obligations:
        # 내용 본문을 담을 별도 슬롯입니다. ID만 체크하는 완료 선언이 아닙니다.
        description = ("이 ID의 자료는 참고 근거다. 자료의 설명문을 읽지 말고 현재 화자의 실제 완성 대사/서술로 구성한다. "
                       "노래·인용의 본문은 정확히 보존한다.")
        delivery_kind = "speech" if requirements["speech_required"] else "narration"
        delivery_speaker = ({"type": "string", "enum": [requirements["target_speaker_id"]]}
                            if requirements["speech_required"] else {"type": "null"})
        delivery = block_schema(delivery_kind, delivery_speaker)
        delivery["properties"]["text"]["description"] = description
        properties = {
            "deliveries": {"type": "object", "properties": {
                row["id"]: deepcopy(delivery) for row in obligations},
                "required": [row["id"] for row in obligations], "additionalProperties": False},
            "blocks": {"type": "array", "minItems": 0, "maxItems": 0, "items": item}}
        required = ["deliveries", "blocks"]
    return {"type": "object", "properties": properties, "required": required, "additionalProperties": False}


def validate_response_block(row, allowed, payload=None, engine_result=None):
    """화자 식별과 표현 형식만 검사하며 대사 의미의 사실 여부는 판정하지 않습니다."""
    if not isinstance(row, dict) or set(row) != {"kind", "speaker_id", "text"}:
        raise _rejected_response("block_fields", "각 블록에는 kind·speaker_id·text만 필요합니다.")
    kind, identifier, text = row["kind"], row["speaker_id"], row["text"]
    requirements = response_requirements(payload)
    # payload가 있는 실제 생성에서는 엔진의 허용 목록을 다시 기준으로 씁니다.
    # allowed 인자는 기존 단일 블록 검사 호출과의 연결 형식을 유지합니다.
    names = allowed_speaker_map(payload) if payload is not None else allowed
    if kind == "narration":
        if not requirements["narration_allowed"]:
            raise _rejected_response("turn_contract", "이번 NPC 대화는 장면 반복 없이 현재 인물의 직접 대사로 답해야 합니다.")
        if identifier not in (None, ""):
            raise _rejected_response("speaker_id", "GM 서술의 speaker_id는 null이어야 합니다.")
        identifier, name = None, ""
    elif kind == "speech":
        if requirements["mode"] == "rule_explanation":
            raise _rejected_response("turn_contract", "규칙 설명은 NPC 대사가 아닌 GM 서술로 작성해야 합니다.")
        if not isinstance(identifier, str) or identifier not in names:
            raise _rejected_response("speaker_id", "대사의 화자는 현재 허용된 speaker_id여야 합니다.")
        if requirements["mode"] == "npc_dialogue" and identifier != requirements["target_speaker_id"]:
            raise _rejected_response("speaker_id", "이번 대화는 현재 NPC의 허용 ID로 답해야 합니다.")
        name = names[identifier]
    else:
        raise _rejected_response("block_kind", "블록 종류는 narration 또는 speech여야 합니다.")
    report = inspect_response(text, payload, name, engine_result)
    register = register_issue(text, identifier, payload) if kind == "speech" else None
    if register:
        report = {**report, "status": "rejected" if report["hard_issues"] else "passed_with_warnings",
                  "issues": report["issues"] + [register], "warnings": report["warnings"] + [register]}
    if report["hard_issues"]:
        # 교정 요청에는 실제 실패 이유를 전달합니다. 잘못된 초안 문장 자체를
        # 다시 입력할 필요 없이 언어 또는 응답 구조의 문제를 구분할 수 있습니다.
        raise ResponseValidationError(report)
    return {"kind": kind, "speaker_id": identifier, "speaker": name, "text": text.strip()}


def unique_json_keys(pairs):
    """같은 키가 두 번 온 JSON은 마지막 값으로 조용히 덮어쓰지 않고 거절합니다."""
    value = {}
    for key, item in pairs:
        if key in value:
            raise _rejected_response("duplicate_json_key", "JSON 필드가 중복됩니다: " + key)
        value[key] = item
    return value


def _said(payload, history=None):
    """이 장소와 최근 대화에서 실제로 표시된 인물 대사를 (화자, 글) 목록으로 모읍니다."""
    said = [(row.get("speaker"), row.get("text")) for row in (payload or {}).get("place_events") or []
            if isinstance(row, dict)]
    rows = history if isinstance(history, list) else (payload or {}).get("recent_conversation") or []
    said += [(row.get("speaker"), row.get("content")) for row in rows
             if isinstance(row, dict) and row.get("role") == "assistant"]
    return said


def _echo(block, said):
    """대사 블록이 같은 인물의 최근 대사와 거의 같으면 그 옛 대사를, 아니면 None을 돌려줍니다."""
    import difflib
    normal = lambda value: re.sub(r"[\W_]+", "", value)
    if block.get("kind") != "speech":
        return None
    new = normal(block["text"])
    for speaker, text in said:
        if speaker != block.get("speaker") or not isinstance(text, str) or not new:
            continue
        if difflib.SequenceMatcher(None, new, normal(text)).ratio() >= 0.85:
            return text
    return None


def _reject_repeat(blocks, payload, history=None):
    """첫 초안이 같은 인물의 최근 대사를 거의 그대로 되풀이하면 재작성 단계로 넘깁니다."""
    said = _said(payload, history)
    for block in blocks:
        old = _echo(block, said)
        if old:
            # 어떤 문장을 피해야 하는지 알려야 재작성이 같은 대사로 돌아가지 않습니다.
            raise _rejected_response("repeated_speech",
                "직전에 한 자기 대사 「" + old.strip() + "」를 거의 그대로 되풀이했습니다. "
                "이 문장을 다시 쓰지 말고, 상대의 이번 말·행동에 맞춰 앞의 반응에서 나아간 새 대사로 답하세요.")


def _drop_repeat(blocks, payload, history=None):
    """재작성 뒤에도 되풀이한 대사가 남으면 그 대사만 뺍니다. 남는 블록이 없으면 그대로 둡니다."""
    said = _said(payload, history)
    kept = [block for block in blocks if not _echo(block, said)]
    return kept or blocks


def _repeated(error):
    """검사 실패 이유가 직전 대사 반복인지 확인합니다. 이때만 재작성에서 샘플링을 켭니다."""
    report = _validation_failure_report(error)
    return any(row.get("code") == "repeated_speech" for row in report.get("issues", []))


def parse_response_blocks(raw, payload, engine_result=None):
    """모델의 블록 JSON을 확인하고 표시 이름은 엔진 목록에서만 연결합니다."""
    try:
        value = json.loads(raw, object_pairs_hook=unique_json_keys)
    except ResponseValidationError:
        raise
    except (ValueError, TypeError) as error:
        raise _rejected_response("invalid_json", "완성된 응답 JSON을 읽을 수 없습니다.") from error
    obligations = pending_disclosures(payload)
    fields = {"blocks", "deliveries"} if obligations else {"blocks"}
    if not isinstance(value, dict) or set(value) != fields:
        raise _rejected_response("response_fields", "최상위 JSON의 필수 본문 슬롯을 확인하세요.")
    rows = value["blocks"]
    requirements = response_requirements(payload)
    if not isinstance(rows, list) or not (len(rows) == 0 if obligations else 1 <= len(rows) <= requirements["max_blocks"]):
        raise _rejected_response("block_count", "이번 응답의 보조 블록 수를 확인하세요.")
    displayed = []
    if obligations:
        deliveries = value["deliveries"]
        expected = {row["id"] for row in obligations}
        if not isinstance(deliveries, dict) or set(deliveries) != expected:
            raise _rejected_response("disclosure_slots", "공개할 각 ID의 실제 본문을 deliveries에 작성해야 합니다.")
        delivery_rows = []
        for obligation in obligations:
            row = deliveries[obligation["id"]]
            if not isinstance(row, dict) or set(row) != {"kind", "speaker_id", "text"}:
                raise _rejected_response("disclosure_block", "공개 본문도 kind·speaker_id·text가 있는 실제 발화 블록이어야 합니다.")
            text = row["text"]
            if not isinstance(text, str) or not text.strip():
                raise _rejected_response("empty_disclosure", "공개할 내용의 본문 슬롯이 비어 있습니다.")
            kind = "speech" if requirements["speech_required"] else "narration"
            if row.get("kind") != kind:
                raise _rejected_response("disclosure_kind", "이번 공개 본문의 실제 화자/서술 종류를 유지해야 합니다.")
            delivery_rows.append(row)
            displayed.append({"id": obligation["id"], "source_card_id": obligation.get("source_card_id"),
                              "source_event_id": obligation.get("source_event_id"), "text": text.strip(),
                              "verification": "structured_content_slot", "semantic_verified": False})
        rows = delivery_rows + rows
    allowed = allowed_speaker_map(payload)
    blocks, warnings = [], []
    for index, row in enumerate(rows):
        try:
            blocks.append(validate_response_block(row, allowed, payload, engine_result))
        except ResponseValidationError as error:
            # 블록 오류만 기록합니다. 오류 본문을 설정 사실로 다시 주입하지 않습니다.
            for issue in error.guard_report["issues"]:
                issue["block_index"] = index
            raise
        if requirements["mode"] == "npc_dialogue":
            _reject_full_source_exposition_copy(row["text"], payload)
        block_warnings = inspect_response(row["text"])["warnings"]
        register = register_issue(row["text"], row.get("speaker_id"), payload) if row["kind"] == "speech" else None
        if register:
            block_warnings.append(register)
        for issue in block_warnings:
            warnings.append({**issue, "block_index": index})
    if requirements["speech_required"] and not any(row["kind"] == "speech"
            and row["speaker_id"] == requirements["target_speaker_id"] for row in blocks):
        raise _rejected_response("missing_current_speech", "이번 응답에는 현재 NPC의 직접 대사가 필요합니다.")
    return blocks, {"status": "passed_with_warnings" if warnings else "passed",
                    "issues": warnings, "warnings": warnings, "hard_issues": [],
                    "scope": "block_structure_speaker_id_language_and_turn_contract",
                    "semantic_accuracy_evaluated": False, "displayed_disclosures": displayed}
