# 출력 — 배준호 · 마지막 수정: 2026-12-09 11:20 (한국시간)
# 기준 출력의 함수 본문을 같은 실행 컨텍스트에서 사용합니다.
# 직접 import하지 않고 outputs._context에서 한 번 구성합니다.

# O5. 방금 대화와 현재 가능한 행동으로 후속 선택지를 추천합니다.
# 추천은 문장과 엔진 행동 ID를 연결하며 게임 상태를 변경하지 않습니다.
def generate_followup_question(payload, reply, history=None, cancel_event=None):
    """방금 대화와 실제 가능한 행동으로 다음 선택지를 만듭니다.

    대화 추천은 입력 문장이고, 행동 추천은 엔진 ID에 연결됩니다.
    추천 생성은 세계 상태나 소지품을 바꾸지 않습니다.
    """
    _raise_if_cancelled(cancel_event)
    count = max(1, min(3, int(payload.get("suggestion_count", SUGGESTION_COUNT))))
    actions = deepcopy(payload.get("available_actions", []))
    data = {"현재 NPC": output_speaker(payload), "플레이어 원문": payload.get("player_input"),
        "방금 본문": reply, "최근 대화": _recent_messages(history)[-6:], "실제 가능한 행동": actions}
    messages = [{"role": "system", "content":
        f'이번 대화에 이어 플레이어가 다음에 할 말이나 행동을 {count}개 추천한다.\n'
        '현재 질문의 목적을 이어가는 짧은 선택지를 만들고, 플레이어가 말하지 않은 목격·경험을 지어내지 않는다.\n'
        '대화는 플레이어가 할 말이고 행동·이동은 제공된 현재 행동 ID와 그 이름을 그대로 사용한다.\n'
        'JSON 계약: {"options":[{"kind":"dialogue|action|move","text":"플레이어의 말 또는 행동","action_id":"연결할 때의 실제 ID"}]}.'},
        {"role": "user", "content": _json_text(data)}]
    generated = run_generation(messages, max_new_tokens=160, sample=False, cancel_event=cancel_event)
    _raise_if_cancelled(cancel_event)
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", generated["text"].strip()).strip()
    try:
        value = json.loads(text)
    except ValueError:
        value = {}
    allowed = {row["id"]: row for row in actions if isinstance(row, dict) and isinstance(row.get("id"), str)
               and isinstance(row.get("label"), str) and row["label"].strip()}
    options = []
    from response_guard import inspect_response
    rows = value.get("options", []) if isinstance(value, dict) else []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict) or row.get("kind") not in {"dialogue", "action", "move"}:
            continue
        label = row.get("text")
        if (not isinstance(label, str) or not 1 <= len(label.strip()) <= 140
                or inspect_response(label)["hard_issues"]):
            continue
        identifier = row.get("action_id")
        if identifier and (not isinstance(identifier, str) or identifier not in allowed):
            continue
        if row["kind"] != "dialogue" and not identifier:
            continue  # 실행할 수 있는 행동만 추천합니다.
        if row["kind"] == "dialogue" and identifier:
            continue  # 대화 문장을 누른 뒤 다른 행동이 실행되지 않게 합니다.
        option = {"kind": row["kind"], "text": label.strip()}
        if identifier:
            option["action_id"] = identifier
            # 화면의 행동 이름과 클릭 후 실행되는 행동이 서로 달라지지 않게 합니다.
            option["text"] = allowed[identifier]["label"]
            option["kind"] = "move" if identifier.startswith("move:") else "action"
        if option not in options:
            options.append(option)
        if len(options) >= count:
            break
    # 선택지가 없는 원인을 구분해 진단에 남깁니다. 임의의 고정 답변으로 채우지 않습니다.
    truncated = generated.get("done_reason") == "length" or generated.get("output_tokens", 0) >= generated.get("generation_limit", 160)
    if options:
        reason = "generated"
    elif truncated:
        reason = "generation_limit"
    elif not isinstance(value, dict) or not isinstance(value.get("options"), list):
        reason = "invalid_json"
    else:
        reason = "no_valid_options"
    return {"text": options[0]["text"] if options else "", "suggestions": [row["text"] for row in options],
        "recommendation_options": options, "seconds": generated["seconds"],
        "input_tokens": generated["input_tokens"], "output_tokens": generated["output_tokens"], "reason": reason}
