# 출력 — 배준호 · 마지막 수정: 2026-12-16 17:07 (한국시간)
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
        "narration_allowed": mode != "npc_dialogue",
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
# 출력 — 배준호 · 마지막 수정: 2026-12-16 17:07 (한국시간)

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
                generated = run_generation(requested, max_new_tokens=limit, sample=False,
                    on_text=None, cancel_event=cancel_event,
                    response_format=response_format)
                generated["stage"] = "format_repair"
                generated["messages"] = deepcopy(requested)
                generated["provided_sources"] = deepcopy(provided_sources or [])
                stages.append(generated)
                try:
                    blocks, report = inspect(generated)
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

    def request(stage, sent, provided, schema, *, repair=False):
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
            options["sample"] = False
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
            generated = request("format_repair", repair, sources, response_blocks_schema(payload), repair=True)
            try:
                _, blocks, report = _inspect_npc_conversation(generated, payload, engine_result, envelope=False)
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


def _gm_information_turn(payload, speaker, task):
    """현재 NPC나 실행·상태·서비스 질문을 일반 정보 선택 경로로 옮기지 않습니다."""
    dialogue = payload.get("dialogue_state") or {}
    if (payload.get("needs_information") is not True or payload.get("response_mode") != "scene_dialogue"
            or dialogue.get("phase") != "continue" or dialogue.get("last_input_kind") != "speech"
            or task["mode"] != "scene_dialogue" or speaker or payload.get("npc_name") or payload.get("speaker_id")
            or payload.get("needs_state") is True or payload.get("needs_services") is True
            or payload.get("fact_scope", "world") != "world" or pending_disclosures(payload)):
        return False
    for actor in (payload.get("actor_context") or {}, dialogue.get("current_speaker") or {}):
        if actor.get("kind") in (None, "npc") and any(actor.get(key) for key in ("name", "card_id", "speaker_id")):
            return False
    return True


def _bare_scenario_information_turn(payload, speaker, task, engine_result=None):
    """엔진 턴 계약이 없는 명시적 시나리오 정보 질문만 구분합니다.

    NPC·실행·규칙·상태·서비스 경로는 기존 처리를 유지합니다. 질문의 문장이나
    특정 등장인물 이름으로 답을 정하지 않고 입력 의도와 실제 계약을 검사합니다.
    """
    if (payload.get("user_intent") != "scenario_question" or payload.get("intent") != "scenario"
            or task["mode"] != "scene_dialogue" or speaker or engine_result is not None
            or payload.get("engine_result") is not None
            or _output_state_authority(payload)["engine_bound"]
            or payload.get("response_contract") == "game_turn" or payload.get("state_snapshot_complete") is True
            or payload.get("npc_name") or payload.get("speaker_id") or payload.get("allowed_speakers")
            or payload.get("needs_state") is True or payload.get("needs_services") is True
            or payload.get("fact_scope", "world") != "world" or pending_disclosures(payload)
            or (payload.get("retrieval") or {}).get("rule_results")):
        return False
    dialogue = payload.get("dialogue_state") or {}
    if (dialogue.get("phase") not in (None, "continue")
            or dialogue.get("last_input_kind") not in (None, "speech")
            or payload.get("actor_context") or dialogue.get("current_speaker")
            or any(payload.get(key) for key in ("action_kind", "action_subject", "executed_action_ids",
                                                "item_handovers", "available_actions", "available_checks"))):
        return False
    return True


def _gm_evidence_spans(text):
    """공개 원문의 완전한 문장 offset만 읽습니다. 제목은 문장 내용과 분리합니다."""
    from game.engine import SENTENCE_SPLIT
    spans = []
    for line in re.finditer(r"[^\n]+", text):
        header = re.match(r"\s*\[([^\]\n]+)\]\s*", line.group())
        begin = line.start() + (header.end() if header else 0)
        cursor = begin
        for sentence in SENTENCE_SPLIT.split(text[begin:line.end()]):
            sentence = sentence.strip()
            if not sentence:
                continue
            start = text.find(sentence, cursor, line.end())
            if start < 0:
                continue
            end = start + len(sentence)
            spans.append({"start": start, "end": end, "quote": text[start:end],
                          "section": header.group(1) if header else None,
                          "paragraph": line.start()})
            cursor = end
    return spans


def _gm_information_sources(payload, *, source_answer=False):
    """이미 투영된 공개 자료만 작은 후보로 복사합니다. 재검색·원문 로그는 사용하지 않습니다."""
    from evidence import (_EngineScenarioState, _scenario_view_engine, _disclosure_scope_intersection,
                          room_entry_observation_sources)
    from actions import present_world_observation
    viewer = _scenario_view_engine(payload)
    snapshot = payload.get("scenario_disclosure_state")
    trusted = isinstance(snapshot, _EngineScenarioState) and snapshot.get("schema") == "engine_scenario_disclosure_1"
    sources = []

    def add(label, text, kind, **metadata):
        if isinstance(text, str) and text.strip():
            spans = _gm_evidence_spans(text)
            if spans:
                sources.append({"label": label, "text": text, "metadata": {"kind": kind, **metadata},
                                "spans": spans})

    for index, row in enumerate((payload.get("retrieval") or {}).get("scenario_results", []), 1):
        add("S" + str(index), row.get("text"), "provided_public_rag",
            **{key: value for key, value in (row.get("metadata") or {}).items()
               if key in {"card_id", "retrieved_card_id", "public_card_id", "authority"}})
    if source_answer:
        # 직접 정보 API의 검색 상태·필터용 viewer는 현재 장면의 관측이 아닙니다.
        return sources
    scene = payload.get("scene_context") or {}
    if trusted and viewer is not None and scene.get("room_id") == viewer.s.room:
        room = viewer.c.rooms.get(viewer.s.room, {})
        public = present_world_observation(viewer, room.get("look_text", ""), source_kind="room")
        observation = _disclosure_scope_intersection(scene.get("observation"), public)
        add("O1", observation, "current_public_observation", room_id=viewer.s.room,
            room_name=scene.get("room_name") if scene.get("room_name") == viewer.c.room_name(viewer.s.room) else None)
    for index, row in enumerate(room_entry_observation_sources(payload, include_choice_says=True), 1):
        metadata = deepcopy(row["metadata"])
        kind = metadata.pop("kind")
        add("E" + str(index), "[확인 당시 관찰] " + row["text"], kind, **metadata)
    recent = disclosure_writing_context(payload).get("최근 공개된 대화 근거", [])
    for index, row in enumerate(recent, 1):
        metadata = {key: row[key] for key in ("source_card_id", "source_action_id") if key in row}
        if metadata.get("source_card_id"):
            metadata["card_id"] = metadata["source_card_id"]
        identifier = row.get("source_action_id")
        if trusted and viewer is not None and identifier in viewer.s.done:
            definition = viewer.c.choices.get(identifier, {})
            if isinstance(definition.get("label"), str):
                metadata["source_action_label"] = definition["label"]
        add("D" + str(index), row.get("public_text"), "recent_public_disclosure", **metadata)
    if trusted and viewer is not None:
        records = viewer.s.vars.get("request_disclosures", {})
        records = records if isinstance(records, dict) else {}
        disclosed = [(row["title"], viewer.c.choices[identifier]) for identifier, row in records.items()
                     if isinstance(row, dict) and isinstance(row.get("title"), str)
                     and viewer.c.choices.get(identifier, {}).get("interaction") == "accept"]

        def condition_variables(value):
            if isinstance(value, dict):
                return ({value["var"]} if isinstance(value.get("var"), str) else set()) | set().union(
                    *(condition_variables(child) for child in value.values()))
            if isinstance(value, list):
                return set().union(*(condition_variables(child) for child in value))
            return set()

        for definition in viewer.c.scenes:
            if definition["scene"] > viewer.s.scene:
                continue
            for identifier, quest in definition.get("quest_log", {}).items():
                accepted = bool(quest.get("accepted_when")) and viewer.cond(quest["accepted_when"])
                done = bool(quest.get("completed_when")) and viewer.cond(quest["completed_when"])
                visible = quest.get("visible_when")
                acceptance = condition_variables(quest.get("accepted_when"))
                published = any(title == quest.get("title") and acceptance & {
                    effect["var"] for effect in action.get("effects", []) if isinstance(effect.get("var"), str)}
                    for title, action in disclosed)
                if (not published
                        or visible is not None and not viewer.cond(visible)
                        or visible is None and not (accepted or done)):
                    continue
                for index, step in enumerate(quest.get("steps", []), 1):
                    if step.get("when") and viewer.cond(step["when"]):
                        add("Q" + str(len(sources) + 1), step.get("label"), "completed_public_quest_step",
                            quest_id=identifier, quest_title=quest["title"], step_index=index,
                            scene=definition["scene"], authority="engine_confirmed_public_quest")
    player = payload.get("player_snapshot") or {}
    state = payload.get("engine_snapshot") or payload.get("model_state") or payload.get("game_state") or {}
    inventory = player.get("inventory", state.get("inventory", []))
    if isinstance(inventory, list):
        for index, row in enumerate(inventory, 1):
            if (isinstance(row, dict) and isinstance(row.get("item_name"), str)
                    and type(row.get("quantity")) is int and row["quantity"] >= 0):
                add("I" + str(index), row["item_name"] + ": " + str(row["quantity"]),
                    "current_inventory_name_quantity", item_id=row.get("item_id"))
    return sources


def _gm_evidence_selection(raw, sources):
    """존재하는 출처의 완전한 문장 span만 승인하며 새 문장을 보완하지 않습니다."""
    from response_guard import unique_json_keys
    accepted, rejected, seen = [], [], set()
    by_id = {row["label"]: row for row in sources}
    try:
        value = json.loads(raw, object_pairs_hook=unique_json_keys)
        if (not isinstance(value, dict) or set(value) != {"evidence"}
                or not isinstance(value["evidence"], list) or len(value["evidence"]) > 4):
            raise ValueError("invalid_evidence_envelope")
        for row in value["evidence"]:
            if (not isinstance(row, dict) or set(row) != {"source_id", "quote"}
                    or not isinstance(row["source_id"], str) or not isinstance(row["quote"], str)):
                rejected.append({"reason": "invalid_evidence_row"})
                continue
            source, quote = by_id.get(row["source_id"]), row["quote"]
            match = None
            if source is not None and quote and len(quote) <= 1200:
                for first in source["spans"]:
                    for last in source["spans"]:
                        if (first["start"] <= last["start"] and first["section"] == last["section"]
                                and first["paragraph"] == last["paragraph"]
                                and source["text"][first["start"]:last["end"]] == quote):
                            match = (first["start"], last["end"], first["section"])
                            break
                    if match:
                        break
            if match is None:
                rejected.append({"source_id": row["source_id"], "reason": "unknown_source_or_not_complete_exact_span"})
                continue
            key = (row["source_id"], *match)
            if key not in seen:
                accepted.append({"source_id": row["source_id"], "start": match[0], "end": match[1],
                                 "quote": source["text"][match[0]:match[1]], "section": match[2]})
                seen.add(key)
    except (ValueError, TypeError) as error:
        rejected.append({"reason": "invalid_evidence_json", "error_type": type(error).__name__})
    return accepted, rejected


def _generate_gm_information(payload, speaker, *, engine_result=None, source_answer=False):
    """한 번의 선택 요청 뒤 검증된 원문만 기존 블록·진단·취소 경로에 연결합니다."""
    from response_guard import parse_response_blocks
    sources = _gm_information_sources(payload, source_answer=source_answer)
    information_contract = {"scope": "source_answer" if source_answer else "current_public_information",
        "state_authority": _output_state_authority(payload),
        "provided_source_kinds": list(dict.fromkeys(row["metadata"]["kind"] for row in sources)),
        "source_mentions_are_current_presence": False,
        "past_or_conditional_time_is_current_time": False,
        "semantic_relevance_evaluated": False}
    candidates = [{"source_id": row["label"], **deepcopy(row["metadata"]),
                   "sentences": [{"quote": span["quote"], "section": span["section"]} for span in row["spans"]]}
                  for row in sources]
    scope_instruction = (
        " 이번 요청은 실제 엔진 장면이 없는 자료 기반 정보 질문이다. 현재 장소·현장 인물·현재 시각은 확정되지 않았다. "
        "방문 기록·장면 번호·공개 카드 필터용 기본 장소는 현재 관측 근거가 아니다. "
        "자료에 인물이 언급되거나 과거·소문·조건부 설명에 밤이 나와도 현재 그곳에 있거나 지금 밤이라는 뜻이 아니다. "
        "질문이 요구한 관계를 직접 밝히는 문장만 고른다. 인물 소개는 그 인물이 질문한 장소에 지금 있다는 근거가 아니다."
        if source_answer else "")
    model_context = {"sources": candidates}
    if source_answer:
        model_context["answer_contract"] = information_contract
    messages = [{"role": "system", "content": (
        "게임 진행자의 정보 질문에 직접 답하는 공개 근거 문장만 고른다. source_id와 quote만 반환한다. "
        "quote는 한 출처의 sentences에 있는 완전한 문장 하나 또는 같은 section의 연속 문장을 "
        "원문 공백까지 그대로 복사한다. 이름·실행 label·장소는 지시 대상을 이해하는 메타데이터이며 인용할 본문이 아니다. "
        "질문이 넓으면 실제 확인한 구체 관찰을 선택한다. 질문에 없는 원인·목적·과거 사용 이력을 추론하지 않는다. "
        "직접 답할 공개 문장이 없으면 evidence를 빈 배열로 둔다. 새 설명문이나 대사·행동을 만들지 않는다." + scope_instruction)},
        {"role": "system", "content": "이번 정보 질문의 공개 근거\n" + _json_text(model_context)},
        {"role": "user", "content": payload["player_input"]}]
    schema = {"type": "object", "additionalProperties": False, "required": ["evidence"], "properties": {
        "evidence": {"type": "array", "maxItems": 4, "items": {"type": "object", "additionalProperties": False,
            "required": ["source_id", "quote"], "properties": {
                "source_id": {"type": "string", "enum": [row["label"] for row in sources]} if sources else {"type": "string"},
                "quote": {"type": "string", "minLength": 1, "maxLength": 1200}}}}}}
    stages, stream = [], None
    trace = {"response_origin": "model_selected_public_spans", "active_stage": "evidence_selection"}
    try:
        stream = _ResponseStream(payload, engine_result)
        generated = run_generation(messages, max_new_tokens=MAX_NEW_TOKENS, on_text=None, response_format=schema)
        generated.update(stage="evidence_selection", messages=deepcopy(messages), provided_sources=deepcopy(sources))
        stages.append(generated)
        selected, rejected = _gm_evidence_selection(generated["text"], sources)
        if generated.get("done_reason") == "length" or generated.get("output_tokens", 0) >= generated["generation_limit"]:
            selected, rejected = [], rejected + [{"reason": "generation_limit"}]
        empty_text = ("제공된 공개 자료에는 이 질문에 직접 답할 근거가 없습니다." if source_answer
                      else "현재 확인한 내용만으로는 단정하기 어렵다.")
        text_rows = [("[" + row["section"] + "] " if row["section"] else "") + row["quote"]
                     for row in selected] or [empty_text]
        blocks, report = parse_response_blocks(_json_text({"blocks": [
            {"kind": "narration", "speaker_id": None, "text": text} for text in text_rows]}), payload)
        report["public_evidence_selection"] = {"selected": deepcopy(selected), "rejected": rejected,
            "empty": not selected, "authority": "exact_public_sentence_spans", "semantic_relevance_evaluated": False}
        report["information_answer_contract"] = deepcopy(information_contract)
        generated["validation"] = deepcopy(report)
        _raise_if_cancelled(None, inherited_events=_output_stream_cancel_events.get())
        stream.finish(blocks)
        trace["request_trace"] = [{"stage": "evidence_selection", "messages": deepcopy(messages),
                                   "provided_sources": deepcopy(sources), "completed": True}]
        generated["_output_review"] = trace
        result = _result(blocks, generated, generated, stages, report, messages, payload, speaker, sources, messages)
        result.update(source_ids=list(dict.fromkeys(row["source_id"] for row in selected)),
                      selected_source_ids=list(dict.fromkeys(row["source_id"] for row in selected)),
                      sources=[{**deepcopy(next(source for source in sources if source["label"] == row["source_id"])),
                                "quote": row["quote"], "span": {"start": row["start"], "end": row["end"]}} for row in selected],
                      evidence_selection=deepcopy(report["public_evidence_selection"]),
                      information_answer_contract=deepcopy(information_contract))
        return result
    except BaseException as error:
        _attach_output_error(error, messages, messages, payload, stages, trace)
        if stream is not None:
            try:
                stream.fail()
            except BaseException:
                pass
        raise


def generation_for_display(result):
    """공개 요청과 생성 기록만 JSON으로 정리합니다. 사실 정확도 점수는 만들지 않습니다."""
    keys = ("messages", "context_messages", "draft_messages", "review_messages", "blocks", "raw_text", "draft_text",
            "response_origin", "meaning_review", "response_guard", "stage_metrics", "request_trace", "generation_seconds",
             "meaning_review_seconds", "format_repair_seconds", "input_tokens", "output_tokens",
             "meaning_contract", "semantic_accuracy_evaluated", "protected_fact_validation", "protected_fact_fallback",
             "source_flow", "displayed_disclosures", "displayed_disclosure_ids")
    keys += ("output_state_authority", "information_answer_contract", "evidence_selection")
    return _json_text({key: result.get(key) for key in keys})


def load_output_model(pull=False):
    """본문 모델을 준비합니다. LLM="gemini"면 Gemini(키 확인), 아니면 설치된 Ollama 모델 (pull=True일 때만 내려받음)."""
    global output_model, MODEL_NAME
    from ollama_backend import OllamaBackend
    from gemini_backend import GeminiBackend
    if LLM == "gemini":
        MODEL_NAME = GEMINI_MODEL
    started = time.perf_counter()
    current_stage("lock_wait", detail="모델 연결 잠금 대기", model=MODEL_NAME)
    with generation_lock:
        if output_model is None:
            if LLM == "gemini":
                backend = GeminiBackend(GEMINI_MODEL, think=THINK, num_ctx=OLLAMA_NUM_CTX)
            else:
                backend = OllamaBackend(MODEL_NAME, OLLAMA_BASE_URL,
                    keep_alive=OLLAMA_KEEP_ALIVE, num_ctx=OLLAMA_NUM_CTX)
            current_stage("model_loading", detail="설치된 모델 정보 확인", model=MODEL_NAME, pull=pull)
            try:
                backend.prepare(pull=pull)
                current_stage("model_loading", detail="첫 답변을 위한 모델 사전 준비", model=MODEL_NAME)
                if callable(getattr(backend, "warmup", None)):
                    backend.warmup_info = backend.warmup()
            except BaseException as error:
                current_stage("model_loading", status="error", elapsed_seconds=time.perf_counter() - started,
                              error={"code": type(error).__name__, "message": str(error)})
                raise
            output_model = backend
    current_stage("model_ready", detail="출력 모델 연결 확인 완료", backend=diagnostics_metadata(),
                  elapsed_seconds=time.perf_counter() - started)
    return output_model


def run_generation(messages, max_new_tokens=MAX_NEW_TOKENS, sample=None, thinking=False,
                   temperature=None, top_p=None, top_k=None, on_text=None, cancel_event=None,
                   response_format=None):
    """한 요청을 실행하고 실제 토큰·시간·적용 옵션을 함께 반환합니다.

    sample이 없으면 공통 출력 설정을 따릅니다. 실패 시에도 시도한 옵션을
    예외에 붙여 다음 진단 단계가 추정값을 기록하지 않도록 합니다.
    """
    # 블록이 완성되기 전에도 UI 종료·추천 취소를 같은 경로에서 확인합니다.
    inherited_events = _output_stream_cancel_events.get()
    check_cancel = lambda: _raise_if_cancelled(cancel_event, inherited_events=inherited_events)
    check_cancel()
    if output_model is None:
        raise RuntimeError("출력 모델을 먼저 준비하세요.")
    if _prompt_characters(messages) > MAX_INPUT_CHARACTERS:
        raise ValueError("전달 자료가 너무 깁니다. 팀 검색 개수나 입력 분량을 확인하세요.")
    if type(max_new_tokens) is not int or not 0 < max_new_tokens < OLLAMA_NUM_CTX:
        raise ValueError("생성 한도는 Ollama 문맥 한도보다 작은 양의 정수여야 합니다.")
    format_options = {"response_format": response_format} if response_format is not None else {}
    sampled = DO_SAMPLE if sample is None else sample
    options = {"num_ctx": OLLAMA_NUM_CTX, "num_predict": max_new_tokens,
        "sample": sampled, "temperature": (TEMPERATURE if temperature is None else temperature) if sampled else 0,
        "top_p": (TOP_P if top_p is None else top_p) if sampled else None,
        "top_k": (TOP_K if top_k is None else top_k) if sampled else None,
        "thinking": thinking, "structured_response": response_format is not None}
    # 적용할 설정과 실제 요청을 먼저 남겨 응답이 오지 않은 호출도 확인합니다.
    started = time.perf_counter()
    current_stage("model_wait", backend=diagnostics_metadata(), request_options=deepcopy(options),
                  request_messages=deepcopy(messages))
    first_text = False
    active_stage = "model_wait"
    def traced_text(text):
        nonlocal first_text
        if not first_text:
            first_text = True
            current_stage("generating", detail="첫 본문 도착",
                          first_text_seconds=time.perf_counter() - request_started)
        if on_text is not None:
            return on_text(text)
    try:
        with _generation_slot(cancel_event):
            active_stage = "generating"
            request_started = time.perf_counter()
            current_stage("generating", detail="Ollama 본문 요청", backend=diagnostics_metadata(),
                          request_options=deepcopy(options))
            result = output_model.generate(messages, max_new_tokens=max_new_tokens,
                sample=sampled, thinking=thinking,
                temperature=TEMPERATURE if temperature is None else temperature,
                top_p=TOP_P if top_p is None else top_p, top_k=TOP_K if top_k is None else top_k,
                on_text=traced_text, check_cancel=check_cancel, **format_options)
            check_cancel()
    except BaseException as error:
        error.request_options = deepcopy(options)
        current_stage(active_stage, status="error", elapsed_seconds=time.perf_counter() - started,
                      error={"code": type(error).__name__, "message": str(error)})
        raise
    result["generation_limit"] = max_new_tokens
    result["request_options"] = options
    current_stage("validation", detail="모델 응답 수신 완료", backend=diagnostics_metadata(),
                  request_options=deepcopy(options),
                  model_metrics={key: result[key] for key in ("seconds", "load_seconds", "prompt_seconds",
                      "decode_seconds", "input_tokens", "output_tokens", "done_reason") if key in result})
    return result


def generate_from_handoff(value, history=None, npc_name=None, engine_result=None):
    """원본 I3 JSON을 직접 받아 검색 결과와 최근 대화로 본문을 생성합니다."""
    from evidence import project_scenario_handoff
    payload = _with_speaker_whitelist(project_scenario_handoff(read_handoff(value)), npc_name)
    payload["output_state_authority"] = _output_state_authority(payload)
    speaker = output_speaker(payload, npc_name)
    engine_result = engine_result if engine_result is not None else payload.get("engine_result")
    if isinstance(engine_result, dict):
        engine_result = project_scenario_handoff(engine_result)
    if isinstance(engine_result, dict) and (payload.get("dialogue_state") or {}).get("phase") == "action_result":
        payload["engine_result"] = validate_engine_result(engine_result)
    payload = _with_action_speaker_scope(payload, engine_result)
    task = _utterance_task(payload)
    if task["mode"] == "npc_dialogue" and task["phase"] == "continue" and task["input_kind"] == "speech":
        # 이 경로는 별도 대화 프롬프트를 만듭니다. 사용하지 않을 일반 프롬프트는
        # 구성하지 않되, 기존 현재 상태·확정 사건의 입력 형식 검사는 유지합니다.
        state = payload.get("engine_snapshot") or payload.get("model_state") or payload["game_state"]
        if not isinstance(state, dict):
            raise ValueError("현재 모델용 상태는 dict여야 합니다.")
        if engine_result is not None and (not isinstance(engine_result, dict)
                or engine_result.get("confirmed") is not True):
            raise ValueError("엔진이 확정한 행동 결과만 전달하세요.")
        return _generate_npc_conversation(payload, history, speaker, engine_result=engine_result)
    if _gm_information_turn(payload, speaker, task):
        # 규칙 원문은 기존 한국어 설명·검사 경로에 전달합니다.
        if ((payload.get("user_intent") == "rule_question" or payload.get("intent") == "rule")
                and any(row["text"].strip() for row in payload["retrieval"].get("rule_results", []))):
            payload = {**payload, "response_mode": "rule_explanation"}
            messages, sources = build_messages(payload, history, speaker, engine_result)
            return _generate_main_result(messages, payload, speaker, sources, engine_result)
        return _generate_gm_information(payload, speaker, engine_result=engine_result)
    if _bare_scenario_information_turn(payload, speaker, task, engine_result):
        return _generate_gm_information(payload, speaker, source_answer=True)
    messages, sources = build_messages(payload, history, speaker, engine_result)
    prepared = _prepared_opening(payload, speaker, sources, engine_result=engine_result)
    if prepared is not None:
        return prepared
    outcome = _prepared_confirmed_interaction(payload, speaker, sources, engine_result=engine_result)
    if outcome is not None:
        return outcome
    return _generate_main_result(messages, payload, speaker, sources, engine_result)


def generate_action_result(payload, *, handoff=None, engine_result=None):
    """팀 I3 근거와 별도 확정 사건으로 행동 뒤의 표현을 생성합니다.

    handoff 또는 payload.input_handoff에 이미 검색한 팀 JSON을 전달합니다.
    출력은 재검색하지 않습니다. handoff 없는 호출은 엔진 결과만으로
    처리하며 public_narratives의 직접 카드 본문은 생성 입력에 넣지 않습니다.
    """
    from evidence import project_action_scenario_inputs, project_scenario_handoff
    payload, handoff = project_action_scenario_inputs(payload, handoff)
    if isinstance(engine_result, dict):
        engine_result = project_scenario_handoff(engine_result)
    caller, prepared, speaker, evidence_status = _prepare_action_result_payload(
        payload, handoff=handoff, engine_result=engine_result)
    confirmed = prepared["engine_result"]
    messages, sources = build_messages(prepared, caller.get("recent_conversation"), speaker, confirmed)
    opening = _prepared_opening(prepared, speaker, sources, engine_result=confirmed)
    if opening is not None:
        opening["evidence_status"] = evidence_status
        return opening
    outcome = _prepared_confirmed_interaction(prepared, speaker, sources, engine_result=confirmed)
    if outcome is not None:
        outcome["evidence_status"] = evidence_status
        return outcome
    result = _generate_main_result(messages, prepared, speaker, sources, confirmed)
    result["evidence_status"] = evidence_status
    if evidence_status != "team_handoff":
        result["warnings"].append("팀 입력 근거가 없어 엔진 확정 결과만 사용했습니다.")
    return result


def _define_gui_bridge():
    # 화면 연결 함수의 등록은 API를 구성할 때 한 번만 수행합니다.
    global _bae_connect_and_open
    # 출력 실행 보조 함수: 노트북과 같은 전역 공간에서 원본 본문을 실행합니다.

    def _bae_connect_and_open(namespace):
        import ast
        import hashlib
        import inspect
        import importlib
        import json
        from pathlib import Path
        import sys
        import textwrap
        import types

        changed = [name for name, original in namespace["BAE_TEAM_BINDINGS"].items()
                   if namespace.get(name) is not original]
        if changed:
            raise RuntimeError("공통·RAG·입력 이름과 출력 코드가 충돌합니다: " + ", ".join(changed))
        required = ("search_rag", "build_llm_handoff", "can_search")
        if any(not callable(namespace.get(name)) for name in required):
            raise RuntimeError("위쪽 팀 입력·RAG 함수 준비를 먼저 완료하세요.")
        runtime = Path(namespace["BAE_RUNTIME_PATH"])
        game_cards = json.loads((runtime / "game/data/cards.json").read_text(encoding="utf-8"))
        if namespace["card_by_id"] != {card["id"]: card for card in game_cards["cards"]}:
            raise RuntimeError("팀 시나리오 카드와 게임 실행 자료의 버전이 다릅니다.")

        # 화면 보조 모듈도 방금 셀에서 정의한 검사 함수를 그대로 사용합니다.
        guard = types.ModuleType("response_guard")
        for name in ['_HAN',
     'ResponseValidationError',
     '_PROTOCOL',
     '_contains_response_json',
     'allowed_speaker_map',
     'contains_han',
     '_language_issue',
     'first_han_index',
     'inspect_response',
     'json',
     'parse_response_blocks',
     're',
     'response_blocks_schema',
     'response_requirements',
     'unescape',
     'unique_json_keys',
     'validate_response_block']:
            setattr(guard, name, namespace[name])
        sys.modules["response_guard"] = guard
        namespace["bind_team_backend"](namespace["search_rag"], namespace["build_llm_handoff"],
            scenario_cards=namespace["card_by_id"], can_search=namespace["can_search"], settings=namespace)

        # Colab에서도 실행 중인 함수·설정·보조 파일의 버전을 확인합니다.
        # 셀 소스를 찾지 못해도 실제 Python 코드로 식별하며, 경로와 실행 셀 번호는 제외합니다.
        import marshal

        def code_shape(code):
            constants = tuple(code_shape(item) if isinstance(item, types.CodeType) else item
                              for item in code.co_consts)
            return code.replace(co_filename="", co_firstlineno=0, co_consts=constants)

        def definition_shape(value):
            if inspect.isfunction(value):
                return {"code": hashlib.sha256(marshal.dumps(code_shape(value.__code__))).hexdigest()}
            if inspect.isclass(value):
                methods = {}
                for name, member in value.__dict__.items():
                    if isinstance(member, (staticmethod, classmethod)):
                        member = member.__func__
                    if inspect.isfunction(member):
                        methods[name] = definition_shape(member)
                return {"class": value.__qualname__, "bases": [base.__qualname__ for base in value.__bases__],
                        "methods": methods}
            raise TypeError("실행 코드 버전을 확인할 수 없습니다.")

        code = {name: definition_shape(namespace[name]) for name in ['OutputFormatError', 'OutputStreamCancelled', '_ResponseStream', '_attach_output_error', '_blocks_text', '_contains_response_json', '_emit_output_stream', '_engine_data', '_generate_npc_conversation', '_generate_public', '_generation_slot', '_inspect_npc_conversation', '_json_text', '_npc_conversation_schema', '_npc_view', '_plain_npc_conversation', '_prepare_action_result_payload', 'prepare_confirmed_interaction', '_prepared_confirmed_interaction', '_prepared_opening', '_prompt_characters', '_raise_if_cancelled', '_recent_messages', '_result', '_speaker_context', '_utterance_task', '_version_metadata', '_with_speaker_whitelist', 'allowed_speaker_map', 'bind_team_backend', 'build_context', 'build_messages', 'build_npc_conversation_messages', 'canonical_npc_name', 'close_memory_session', 'contains_han', 'create_memory_session', 'diagnostics_metadata', 'first_han_index', 'generate_action_result', 'generate_answer', 'generate_followup_question', 'generate_from_handoff', 'generation_for_display', 'get_handoff', 'inspect_response', 'load_dialogue_history', 'load_output_model', 'normalize_history', 'output_speaker', 'output_stream', 'parse_response_blocks', 'read_handoff', 'response_blocks_schema', 'response_requirements', 'run_generation', 'save_dialogue_history', 'unique_json_keys', 'validate_engine_result', 'validate_response_block']}
        for name in ("_bae_prepare_direct_helpers", "_bae_capture_team_bindings", "_bae_connect_and_open"):
            if callable(namespace.get(name)):
                code[name] = definition_shape(namespace[name])
        settings = {name: namespace[name] for name in ("MODEL_NAME", "OLLAMA_BASE_URL", "OLLAMA_NUM_CTX",
            "MAX_NEW_TOKENS", "MAX_INPUT_CHARACTERS", "HISTORY_MESSAGES", "DO_SAMPLE", "TEMPERATURE",
            "TOP_P", "TOP_K", "OUTPUT_SYSTEM", "NPC_CONVERSATION_SYSTEM", "NPC_CONVERSATION_FIRST_PASS",
            "NPC_CONVERSATION_REFERENCE_PASS", "OPENING_LINES", "OUTPUT_POLICY")}
        helper_hashes = {str(path.relative_to(runtime)).replace("\\", "/"): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(runtime.rglob("*")) if path.is_file() and path.suffix in {".py", ".json", ".png", ".webp"}}
        fingerprint = hashlib.sha256(json.dumps({"code": code, "settings": settings, "helpers": helper_hashes,
            "python": list(sys.version_info[:2])}, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
        namespace["_SOURCE_SHA256"] = fingerprint
        api = {name: namespace[name] for name in ['ContextVar',
     'DO_SAMPLE',
     'HISTORY_MESSAGES',
     'MAX_INPUT_CHARACTERS',
     'MAX_NEW_TOKENS',
     'MODEL_NAME',
     'OLLAMA_BASE_URL',
     'OLLAMA_KEEP_ALIVE',
     'OLLAMA_NUM_CTX',
     'OUTPUT_SYSTEM',
     'OUTPUT_VERSION',
     'OutputFormatError',
     'OutputStreamCancelled',
     'SUGGESTION_COUNT',
     'TEMPERATURE',
     'TOP_K',
     'TOP_P',
     '_ResponseStream',
     '_SOURCE_SHA256',
     '_blocks_text',
     '_dialogue_lock',
     '_dialogue_sessions',
     '_emit_output_stream',
     '_engine_data',
     '_generate_public',
     '_generation_slot',
     '_json_text',
     '_output_stream_sink',
     '_prompt_characters',
     '_raise_if_cancelled',
     '_recent_messages',
     '_result',
     '_speaker_context',
     '_utterance_task',
     '_version_metadata',
     '_with_speaker_whitelist',
     'bind_team_backend',
     'build_context',
     'build_messages',
     'canonical_npc_name',
     'close_memory_session',
     'contextmanager',
     'create_memory_session',
     'deepcopy',
     'diagnostics_metadata',
     'generate_action_result',
     'prepare_confirmed_interaction',
     'generate_answer',
     'generate_followup_question',
     'generate_from_handoff',
     'generation_for_display',
     'generation_lock',
     'get_handoff',
     'hashlib',
     'input_namespace',
     'json',
     'load_dialogue_history',
     'load_output_model',
     'normalize_history',
     'output_model',
     'output_speaker',
     'output_stream',
     're',
     'read_handoff',
     'run_generation',
     'save_dialogue_history',
     'secrets',
     'threading',
     'time',
     'validate_engine_result'] if name in namespace}
        api["_bae_loaded_runtime_fingerprint"] = fingerprint
        namespace["BAE_OUTPUT_API"] = api
        if namespace.get("_BAE_TEST_MODE", False):
            return None
        # Colab의 요청 GPU와 실제 배정 GPU는 다를 수 있습니다. 종류를 바꾸지 않고
        # 실제 장치와 설치된 모델 정보를 읽어 실행 화면과 복사 진단에 표시합니다.
        import subprocess
        info = {"gpu": None}
        try:
            detected = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
                                      capture_output=True, text=True, timeout=5)
            if detected.returncode == 0:
                info["gpu"] = detected.stdout.strip() or None
        except (OSError, subprocess.TimeoutExpired):
            pass  # GPU 조회 도구가 없는 환경에서도 기존 연결은 사용할 수 있습니다.
        from execution_environment import validate_execution_target, validate_model_gpu_placement
        in_colab = "google.colab" in sys.modules
        info.update(validate_execution_target(info["gpu"], in_colab=in_colab))
        backend = namespace["load_output_model"]()
        info.update(model=backend.model, model_digest=backend.digest,
                    quantization=backend.details.get("quantization_level"))
        try:
            loaded_models = backend._json("/api/ps")
        except Exception:
            loaded_models = None
        info.update(validate_model_gpu_placement(loaded_models, model=backend.model,
                                                digest=backend.digest, in_colab=in_colab))
        namespace["_OUTPUT_RUNTIME_INFO"].update(info)
        print("출력 연결 준비 | 모델:", info["model"], "| 양자화:", info["quantization"],
              "| 실제 GPU:", info["gpu"] or "확인할 수 없음", flush=True)
        previous = namespace.get("bae_demo")
        if previous is not None:
            previous.close()
        # 같은 런타임에서 셀을 다시 실행해도 교체한 화면 보조 코드가 반영되게 합니다.
        # 이 출력 폴더에서 불러온 모듈·생성된 캐시만 정리하고 팀 모듈은 유지합니다.
        for name in ('game_ui', 'gameplay', 'views', 'diagnostic_export'):
            loaded = sys.modules.get(name)
            file = getattr(loaded, "__file__", None)
            if file and Path(file).resolve().is_relative_to(runtime.resolve()):
                cache = getattr(loaded, "__cached__", None)
                if cache:
                    cached = Path(cache).resolve()
                    if cached.is_relative_to(runtime.resolve()) and cached.suffix == ".pyc":
                        cached.unlink(missing_ok=True)
                del sys.modules[name]
        importlib.invalidate_caches()
        import game_ui
        demo = game_ui.build_game_demo(api)
        options = {"share": "google.colab" in sys.modules, "inline": True, "height": 1100,
            "width": "100%", "show_error": True, "css": getattr(demo, "trpg_layout_css", None),
            # 초상화·배경·전투 효과는 실제 실행 버전의 assets 폴더에서만 읽습니다.
            # Gradio의 파일 접근 검사 때문에 그림이 403으로 막히지 않게 하되,
            # 노트북이나 작업 폴더 전체를 공개하지는 않습니다.
            "allowed_paths": [str((runtime / "assets").resolve())]}
        options.update(namespace.get("_BAE_LAUNCH_OPTIONS", {}))
        demo.queue(default_concurrency_limit=1).launch(**options)
        return demo

