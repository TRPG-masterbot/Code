"""입력 의도 판별(수락·구매·하강·명령)과 장비 조건 표시."""
import re
import unicodedata
import html


# ── action_intents ──
"""자연어의 질문·준비 조회·실행 선언을 분리하는 출력 어댑터입니다.

모델이 고른 행동 ID는 사용자의 실행 동의를 대신하지 않습니다. 이 모듈은
공개 상품/선택지와 문장의 형태만 읽으며 게임 상태를 바꾸지 않습니다.
"""


def plain_text(message):
    return re.sub(r"^\s*\[(?:행동|대화|이동|판정)\]\s*", "", message.strip().strip("*").strip())


def nonexecution_reason(message):
    """질문·조건부·가정은 **행동** 표지가 있어도 실행 승인이 아닙니다."""
    text = plain_text(message).strip('"“”‘’')
    if re.search(r"안\s*(?:사|삽|살|샀|구매|구입|받|맡|수락)|(?:사|구매|구입|수락|받아들이|맡|도와).{0,8}(?:않|싫)|지\s*마(?:세요|십시오|라|요)?|하지\s*말|거절", text):
        return "decline"
    if re.search(r'''["“‘'].{0,120}(?:사겠습니다|수락한다|수락하겠습니다|구매한다|받겠습니다)["”’']''', plain_text(message)):
        return "quoted_command"
    if re.search(r"(?:알려|설명해|말씀해|확인해)\s*(?:줘|주세요|주시오|주십시오|줄|주실)", text):
        return "information_request"
    if re.search(r"[?？]\s*$|(?:습니까|입니까|겁니까|인가요|나요|까요|는지요|은지요|인지요|느냐|냐)[.!。！]?\s*$", text):
        return "question"
    if re.search(r"(?:만약|가정하면|예를\s*들어|(?:수락|구입|구매|받아들이|받|사|내려가|올라가|들어가|맡|하)(?:ㄴ다면|는다면|다면|으면|면)|할\s*경우|살\s*경우)", text):
        return "conditional"
    remainder = re.sub(r"^(?:그럼|그러면|그렇다면)[,\s]+", "", text)
    if re.search(r"[가-힣]+(?:으면|면)(?:\s|[,，]|$)", remainder):
        return "conditional"
    if re.search(r"(?:얼마|몇\s*(?:개|골드|gp|sp)|뭘|무엇|어떤|언제|어떻게).*(?:주|받|비용|가격|필요|가능|돼|되|입|있|하|냐|요)", text):
        return "information_request"
    return None


def explicit_acceptance(message):
    if nonexecution_reason(message):
        return False
    text = plain_text(message).rstrip('.!。！').strip()
    return bool(re.search(r"(?:수락하겠습니다|수락한다|수락합니다|받아들이겠습니다|받아들인다|맡겠습니다|맡을게요|의뢰를?\s*받겠습니다|도와드리겠습니다|찾아드리겠습니다|찾아드릴게요|찾아볼게요|돕겠습니다|돕겠다고\s*약속한다)\s*$", text))


def item_mentions(game, message):
    """상품 이름·표시된 괄호 전 이름을 현재 원본 목록과 대조합니다."""
    text = re.sub(r"\s+", "", plain_text(message)).casefold()
    matches = []
    for identifier in game.content.shop_order:
        item = game.content.items[identifier]
        names = {item.get("name", ""), item.get("name", "").split("(", 1)[0].strip()}
        if any(name and re.sub(r"\s+", "", name).casefold() in text for name in names):
            matches.append(identifier)
    return matches


_QUANTITY_UNIT = r"(?:묶음|자루|세트|개|병)"
_NATIVE_QUANTITIES = {"한": 1, "하나": 1, "두": 2, "둘": 2, "세": 3, "셋": 3,
                      "네": 4, "넷": 4, "다섯": 5, "여섯": 6, "일곱": 7,
                      "여덟": 8, "아홉": 9, "열": 10}
_BUY_VERB = re.compile(
    r"(?:구매|구입)(?:하겠습니다|하겠어요|하겠소|하겠다|합니다|한다|할게요|해\s*(?:주세요|주시오|주십시오|줘))"
    r"|사겠습니다|사겠어요|사겠소|사겠다|삽니다|살게요|산다|사자|사\s*(?:주세요|주시오|주십시오|줘)")
_REQUEST_VERB = re.compile(r"주세요|주시오|주십시오|줘")
_COURTESY_END = re.compile(
    r"(?:[.!。！,，\s]+|^)(?:고마워요|고맙습니다|고맙소|고마워|감사합니다|감사해요|감사하오|수고하세요|부탁합니다|부탁해요)\s*$")
_QUANTITY_SUFFIX = re.compile(r"\s*(?:(?:를|만|은|는|씩|좀|더|먼저|바로|지금|이번에)\s*)*")


def _purchase_clause(text, can_request):
    """구매 절만 분리합니다. 인사는 허용하되 다른 실행·질문 절은 합치지 않습니다."""
    core = text.rstrip('.!。！').strip()
    while True:
        stripped = _COURTESY_END.sub("", core).rstrip('.!。！,，').strip()
        if stripped == core:
            break
        core = stripped
    verbs = list(_BUY_VERB.finditer(core))
    if not verbs and can_request:
        verbs = list(_REQUEST_VERB.finditer(core))
    colon = re.match(r"^(?:구입|구매)\s*:\s*(.+)$", core)
    if colon:
        return colon.group(1), True
    if not verbs:
        return None, False
    # 문장 중간의 선언 뒤에 다른 행동이 붙으면 한 거래로 해석하지 않습니다.
    if len(verbs) != 1 or core[verbs[-1].end():].strip():
        return None, True
    body = core[:verbs[0].start()].strip()
    if re.search(r"(?<!\d)[.!。！;；\n]|[.!。！;；\n](?!\d)", body):
        return None, True
    return body, True


def _quantity_from_clause(game, item_id, body):
    """단위 없는 정수도 읽으며, 남은 숫자·알 수 없는 단위를 버리지 않습니다."""
    name = game.content.items[item_id]["name"]
    native_words = "|".join(sorted(_NATIVE_QUANTITIES, key=len, reverse=True))
    for label in sorted({name, name.split("(", 1)[0].strip()}, key=len, reverse=True):
        if label:
            pattern = r"\s*".join(map(re.escape, re.sub(r"\s+", "", label)))
            # '밧줄감개'처럼 이름 일부만 같은 다른 물건을 밧줄로 결제하지 않습니다.
            for match in re.finditer(pattern, body, flags=re.IGNORECASE):
                tail = body[match.end():]
                if tail and not re.match(
                        r'''^(?:\s|[\d"”’']|(?:을|를|은|는|이|가|도|만)(?=\s|$|\d|'''
                        + native_words + r")|(?:" + native_words + r")(?=\s|$|" + _QUANTITY_UNIT + r"))", tail):
                    return None
            body = re.sub(pattern, " ", body, flags=re.IGNORECASE)
    # 수량으로 읽지 못한 호환 단위·통화·수학 기호·특수 숫자를 기본 1개로
    # 떨어뜨리지 않습니다. 상품 이름을 뺀 뒤 확인하므로 이름 속 기호는 무관합니다.
    if any((character.isnumeric() and not character.isdecimal())
           or unicodedata.category(character)[0] in {"S", "M"}
           or (unicodedata.category(character).startswith("P") and character not in ',，"“”‘’\'')
           for character in body):
        return None
    if re.search(r"[-+−＋]\s*\d|\d\s*[/,.~～]\s*\d|\d\s*[eE]\s*\d", body):
        return None
    numbers = list(re.finditer(r"\d+", body))
    native = list(re.finditer(r"(?<![가-힣])(" + native_words + r")\s*(" + _QUANTITY_UNIT + r")", body))
    if not native:
        native = list(re.finditer(r"(?<![가-힣])(" + native_words + r")(?=(?![가-힣])|"
                                 + _QUANTITY_SUFFIX.pattern + r"$)", body))
    # '둘만'은 정수 2로 읽되 '두점오'처럼 읽지 못한 수량을 기본 1개로
    # 바꾸지 않습니다. 두 수량 중 하나만 이해한 경우도 확인을 요청합니다.
    native_prefixes = list(re.finditer(r"(?<![가-힣])(?:" + native_words + r")", body))
    if len(native_prefixes) > len(native):
        return None
    if len(numbers) + len(native) > 1:
        return None
    if numbers:
        value = numbers[0]
        tail = body[value.end():]
        unit = re.match(r"\s*" + _QUANTITY_UNIT, tail)
        if unit:
            # 단위 뒤의 조사·짧은 부사까지 모두 읽어야 합니다. '2개만 ㎜'처럼
            # 알 수 없는 문자가 뒤에 남아도 정수 2개로 낮춰 실행하지 않습니다.
            if not _QUANTITY_SUFFIX.fullmatch(tail[unit.end():]):
                return None
        elif tail.strip():
            # 지원하는 단위가 없다면 숫자 뒤에는 공백만 허용합니다. 문자 종류를
            # 나열하면 ㎜·㎝·% 같은 기호가 빠지므로 남은 문자열 자체를 검사합니다.
            return None
        count = int(value.group())
    elif native:
        count = _NATIVE_QUANTITIES[native[0].group(1)]
        if not _QUANTITY_SUFFIX.fullmatch(body[native[0].end():]):
            return None
    elif re.search(r"전부|모두|잔뜩|여러|많이|적당히|조금|몇\s*개|\S+\s*" + _QUANTITY_UNIT, body):
        return None
    else:
        # 수량 표현이 전혀 없는 명확한 단일 상품 구매만 기존의 1개 의미를 유지합니다.
        count = 1
    return count if 1 <= count <= 20 else None


def shopping_intent(game, message):
    """상품·수량·구매 선언을 각각 확인한 뒤 기존 거래 경로에 전달합니다."""
    text = plain_text(message)
    items = item_mentions(game, text)
    catalogue = bool(re.search(r"판매\s*목록|상품\s*목록|필요한\s*(?:물건|장비)|재고|살\s*수\s*있는|파는\s*물건|무엇을?\s*파|뭐\s*파", text))
    need = bool(re.search(r"필요|구하|찾고|갖고\s*싶|가격|얼마|파(?:나요|십니까|세요)|판매", text))
    reason = nonexecution_reason(text)
    # 닫는 따옴표를 빠뜨린 인용도 거래로 실행하지 않습니다. 영문 상품명 속
    # apostrophe(Healer's Kit)는 따옴표의 시작으로 보지 않습니다.
    quoted = any(_BUY_VERB.search(match.group(1)) for match in re.finditer(
        r'''(?:["“‘]|(?<![A-Za-z0-9])')([^"”’']*)''', text))
    if reason in {"decline", "quoted_command"} or quoted:
        return None
    can_request = bool(items and hasattr(game, "catalogue_rows") and game.catalogue_rows())
    body, declaration = _purchase_clause(text, can_request)
    # 물음표나 조건부·부정은 인사를 붙였어도 구매 승인으로 바뀌지 않습니다.
    if reason or re.search(r"[?？]", text) or not declaration:
        return {"kind": "catalogue", "item_ids": items, "changes_state": False} if catalogue or items and need else None
    if body is None:
        return {"kind": "clarify", "reason": "구매할 상품과 수량을 한 번의 요청으로 알려 주세요."}
    if len(items) != 1:
        return {"kind": "clarify", "reason": "구매할 상품을 한 가지씩 골라 주세요."}
    if re.search(r"말고|대신|아니라", body):
        return {"kind": "clarify", "reason": "이번에 구매할 상품과 수량만 다시 알려 주세요."}
    count = _quantity_from_clause(game, items[0], body)
    if count is None:
        return {"kind": "clarify", "reason": "판매 목록의 상품 이름과 1~20의 정수 수량을 알려 주세요. 예: 밧줄 2개 사겠습니다."}
    return {"kind": "purchase", "item_id": items[0], "quantity": count}


def descent_request(message):
    """하강의 방법 조회와 복합 장비 사용 선언을 같은 계획 화면으로 연결합니다."""
    text = plain_text(message)
    if not re.search(r"내려|하강", text):
        return False
    return bool(re.search(r"밧줄|쐐기|피톤|고정|묶|방법|준비|계획|어떻게|안전", text))


def descent_intent(message):
    """하강 선언을 질문·계획·거부와 구별합니다. 불명확한 방법은 실행하지 않습니다."""
    text = plain_text(message)
    incomplete = bool(re.search(r"밧줄|쐐기|피톤|등반\s*장비", text) and
                      re.search(r"(?:않|안\s*쓰).{0,12}(?:건|것은|것도|게).{0,6}아니", text))
    if not re.search(r"내려|하강", text) and not incomplete:
        return None
    result = {"kind": "plan", "style": None, "excluded_items": [], "reason": "하강할 방법을 선택해 주세요."}

    def classified(kind, reason, style=None, excluded=()):
        return {**result, "kind": kind, "reason": reason, "style": style,
                "excluded_items": list(excluded)}

    # 인용한 행동과 실제 실행 의사는 다릅니다. 닫지 않은 인용도 실행하지 않습니다.
    if any(re.search(r"내려|하강", match.group(1)) for match in re.finditer(
            r'''(?:["“‘]|(?<![A-Za-z0-9])')([^"”’']*)''', text)):
        return classified("information", "인용한 하강 문장은 실행하지 않습니다.")
    if re.search(r"(?:않|안\s*쓰|아니).{0,12}(?:건|것은|것도|게).{0,6}아니|않는?\s*건\s*아니", text):
        return classified("clarify", "이중 부정으로 하강 방법을 확정할 수 없습니다. 사용할 방법을 알려 주세요.")
    if re.search(r"없이는?.{0,12}(?:안\s*내려|내려.{0,6}않)|안\s*(?:내려|하강)|(?:내려가|하강하).{0,6}(?:않|싫)|내려가지\s*마", text):
        return classified("decline", "하강하지 않겠다는 뜻으로 처리했습니다. 이동하지 않습니다.")
    reason = nonexecution_reason(message)
    if reason:
        kind = "decline" if reason == "decline" else "information"
        return classified(kind, "하강의 질문·조건·거부는 실행하지 않습니다.")
    if re.search(r"[?？]|어떻게|가능|안전해|설명|알려", text):
        return classified("information", "현재 가능한 하강 방법과 준비 조건을 확인합니다.")
    if re.search(r"계획|준비|생각|예정|내려갈\s*(?:거|것)", text):
        return classified("plan", "하강 계획만 확인합니다. 실행할 방법을 선택해 주세요.")
    excluded = []
    for pattern, item in ((r"밧줄", "rope"), (r"쐐기|피톤", "iron_spikes"),
                          (r"등반\s*장비|Climber.?s\s*Kit", "climbing_gear")):
        if re.search(r"(?:" + pattern + r").{0,12}(?:쓰지|사용하지|이용하지|박지|안\s*(?:쓰|쓸|사용|이용|박)|(?:사용|이용)\s*안\s*(?:하|해)|말고|없이|빼고|제외|사용.{0,3}취소|필요\s*없)", text, re.I):
            excluded.append(item)
    if re.search(r"(?:고정(?:하|시키)?|묶).{0,4}(?:않|말|싫)|(?:고정|묶)(?:은|는|을)?\s*(?:안\s*(?:하|해)|생략|취소|거부)|안\s*(?:고정|묶)", text):
        return classified("clarify", "고정하지 않는 방법은 안전한 밧줄 설치로 실행하지 않습니다.", excluded=excluded)
    if re.search(r"쓰는\s*척|사용하는\s*척|이용하는\s*척", text):
        return classified("clarify", "실제로 사용할 하강 방법을 확인해 주세요.")
    if not re.search(r"(?:내려(?:간다|갑니다|가겠습니다|가겠다|갈게요|갈게|가자)|하강(?:한다|합니다|하겠습니다))\s*$", text.rstrip('.!。！').strip()):
        return result
    if excluded:
        if re.search(r"맨손", text) or "rope" in excluded and re.search(r"밧줄\s*없이", text):
            return classified("execute", "밧줄을 쓰지 않는 하강 방법을 확인합니다.", "risky", excluded)
        return classified("clarify", "사용하지 않을 장비를 제외하고 하강 방법을 선택해 주세요.", excluded=excluded)
    if re.search(r"맨손|장비\s*없이|밧줄\s*없이", text):
        return classified("execute", "장비 없는 하강 방법을 확인합니다.", "risky", ("rope",))
    if re.search(r"밧줄|쐐기|피톤|등반\s*장비|고정(?:해서|하고)|묶(?:어서|고)|안전한?\s*방법", text):
        return classified("execute", "현재 준비된 안전한 하강 방법을 확인합니다.", "safe")
    return result


def imperative_action_request(message):
    """공손한 명령형도 현재 인물에게 실제 행동을 부탁하는 입력일 수 있습니다."""
    if nonexecution_reason(message):
        return False
    return bool(re.search(r"(?:들려|불러|보여|열어|살펴|조사해|수리해|기록해|정리해|꺼내|읽어|해)\s*(?:주세요|주시오|주십시오|줘)[.!。！]?\s*$", plain_text(message)))


def plan_commit_style(message, plan=None):
    """계획 조회와 달리 방법까지 정한 직접 선언은 같은 commit 진입점으로 연결합니다."""
    if nonexecution_reason(message):
        return None
    text = plain_text(message).rstrip('.!。！').strip()
    if plan and re.fullmatch(r"(?:(?:그|선택한|이)\s*방법으로\s*)?(?:실행|확정|진행)(?:한다|합니다|하겠습니다|할게요)?", text):
        return "selected"
    intent = descent_intent(message)
    if intent and intent["kind"] == "execute":
        return intent["style"]
    return None


def public_roles(card):
    """사람의 원본 공개 역할명만 별칭으로 씁니다. 임의 인물을 생성하지 않습니다."""
    profile = card.get("dialogue") or {}
    roles = [profile.get("appearance", "")]
    return [value.strip() for value in roles if isinstance(value, str) and 1 < len(value.strip()) < 30]


# ── action_requirements ──
"""공개된 행동의 물품 조건을 읽기 전용으로 설명합니다.

장비 외 조건이 충족되지 않은 선택지와 해석이 모호한 조건식은 표시하지 않습니다.
엔진 조건·선택지·소지품을 바꾸지 않고 기존 자료의 물품 이름과 개수만 사용합니다.
"""


def _contains_item(condition):
    if not isinstance(condition, dict) or len(condition) != 1:
        return False
    if "item" in condition:
        return True
    if "not" in condition:
        return _contains_item(condition["not"])
    return any(_contains_item(row) for key in ("all", "any") for row in condition.get(key, []))


def _only_items(condition, items):
    if not isinstance(condition, dict) or len(condition) != 1:
        return False
    if "item" in condition:
        return condition["item"] in items
    if "not" in condition:
        return _only_items(condition["not"], items)
    for key in ("all", "any"):
        if key in condition:
            rows = condition[key]
            return isinstance(rows, list) and bool(rows) and all(_only_items(row, items) for row in rows)
    return False


def _equipment_condition(condition, engine):
    """(물품식, 나머지 조건 충족 여부). 섞인 any/not은 보수적으로 공개하지 않습니다."""
    if condition is None:
        return None, True
    if not isinstance(condition, dict) or len(condition) != 1:
        return None, False
    if _only_items(condition, engine.c.items):
        return condition, True
    if "all" in condition and isinstance(condition["all"], list):
        pieces = []
        for child in condition["all"]:
            equipment, ready = _equipment_condition(child, engine)
            if not ready:
                return None, False
            if equipment is not None:
                pieces.append(equipment)
        return ({"all": pieces} if pieces else None), True
    if _contains_item(condition):
        return None, False
    try:
        return None, bool(engine.cond(condition))
    except (KeyError, TypeError, ValueError):
        return None, False


def _describe(condition, content, inventory):
    if "item" in condition:
        identifier = condition["item"]
        name = content.items[identifier]["name"]
        count = inventory.get(identifier, 0)
        return f"{name} (가방 {count}개)"
    if "not" in condition:
        return "보유하지 않아야 함: (" + _describe(condition["not"], content, inventory) + ")"
    key = "all" if "all" in condition else "any"
    joiner = " 및 " if key == "all" else " 또는 "
    return "(" + joiner.join(_describe(row, content, inventory) for row in condition[key]) + ")"


def equipment_rows(game):
    """현재 행동과 장비만 부족한 공개 행동을 설명하며 원래 선택지 목록은 건드리지 않습니다."""
    engine, content = game.engine, game.content
    state = engine.s
    pending = game.pending or {}
    rows = []
    pending_id = pending.get("choice")
    current = content.choices.get(pending_id, {})
    equipment, ready = _equipment_condition(current.get("requires"), engine)
    if current and equipment is not None and ready:
        rows.append({"label": pending.get("label", current["label"]), "selected": True,
            "satisfied": bool(engine.cond(equipment)), "requirement": _describe(equipment, content, state.inventory)})
    if pending or state.pending or state.combat or state.ended:
        return rows
    available = {choice.id for choice in game.choices()}
    known = game._known_npcs()
    people = game.npc_cards()
    for choice in content.choices_in_room(state.room):
        if choice["id"] in available or choice["id"] in state.done:
            continue
        equipment, ready = _equipment_condition(choice.get("requires"), engine)
        if equipment is None or not ready or engine.cond(equipment):
            continue
        # 공개 조건과 실행자 조건은 일반 선택지 판정과 동일하게 유지합니다.
        person = engine.npc_for_choice(choice["id"])
        if person and not engine.npc_can_talk(person):
            continue
        if choice.get("actor", "any") != "party" and not engine._actor_pool(choice):
            continue
        target = people.get(choice.get("target_npc"), {})
        if target and target["id"] not in known:
            continue
        label = choice["label"]
        if game._public_text(label) != label:
            continue
        rows.append({"label": label, "selected": False, "satisfied": False,
            "requirement": _describe(equipment, content, state.inventory)})
    return rows


def equipment_requirements_panel(game):
    """접힌 설명 상자에 가방과 공개된 장비 조건만 표시합니다."""
    inventory = game.engine.s.inventory
    owned = [f"{item['name']} {inventory[identifier]}개" for identifier, item in game.content.items.items()
             if isinstance(inventory.get(identifier), (int, float)) and inventory[identifier] > 0]
    lines = ['<details class="game-equipment-conditions"><summary>장비·실행 조건</summary>',
             '<p>현재 가방: ' + html.escape(" · ".join(owned) or "없음") + '</p>']
    for row in equipment_rows(game):
        status = "선택한 행동 · 장비 충족" if row["selected"] and row["satisfied"] else "장비 조건 미충족"
        lines.append('<p><strong>' + html.escape(row["label"]) + '</strong><br>'
            + html.escape(status + ": " + row["requirement"]) + '</p>')
    lines.append('<p>가방에 물품이 있어도 선택한 행동과 필요한 다른 장비에 따라 실행 조건이 달라집니다.</p></details>')
    return "".join(lines)


# ── preparation_helpers ──
"""출력 어댑터의 시작 가방 구성과, 관찰한 장소의 준비물 안내입니다.

팀의 starting_equipment·캐릭터·선택지·가격 자료는 수정하지 않습니다.
새 가방은 원본 시작 장비를 적용한 직후 한 번만 구성합니다. 준비물 안내는
실행 조건과 현재 가방을 읽기만 하며 구매·물품 지급·진행 해금을 하지 않습니다.
"""


PROFILE_ID = "food_and_medical_bag.v1"
STARTING_BAG = {"rations": 2, "healers_kit": 1}
CASTING_ITEMS = {"spellbook", "holy_symbol"}
LIGHT_ITEMS = {"torch", "hooded_lantern", "lamp", "candle"}

# 출력 어댑터의 명시적인 세계 표현 정책입니다. 원본 엔진/카드는 보존합니다.
# 우물의 준비·하강을 고정 사다리로 해결한 것처럼 표현하지 않습니다.
WORLD_PRESENTATION_POLICY = {"well_fixed_ladder": False,
    "fixed_rungs": False, "installed_handholds": False,
    "authority": "explicit_user_world_policy", "scope": "well_and_vertical_shaft"}


WORLD_ROOM_OBSERVATIONS = {
    "shaft_upper": "위쪽 입구에서 이어진 석축은 젖어 있고 아래로 거친 암벽이 이어진다. 설치된 사다리나 발판, 손잡이는 없다. 하강하려면 장비를 고정하거나 위험을 감수할 방법을 정해야 한다.",
}
WORLD_CARD_OBSERVATIONS = {
    "scn-s1-clue-well": "마른 우물. 돌 뚜껑에는 최근에 올렸다 내린 자국이 있고 이끼가 한쪽만 벗겨져 있다. 뚜껑 아래는 젖은 벽과 어둠으로 이어지며 설치된 사다리·발판·손잡이는 없다. 돌을 떨어뜨리면 3초 뒤 물에 닿는 소리가 난다. 바닥까지 약 150피트다.",
    "scn-g-shaft-bottom": "갱도 하부. 150피트 가까이 내려가면 암반이 젖어 검게 빛나고 발밑에서 물소리가 커진다. 수면 부근까지 젖은 암벽이 이어지며, 빛을 높이 들면 아래쪽 회랑의 아치가 어렴풋이 보인다.",
    "scn-g-shaft-stone": "수직 갱도 상부. 위쪽 석축에는 이끼가 끼어 미끄럽고 돌 틈마다 물방울이 맺혀 있다. 아래로 갈수록 석축이 끝나고 거친 암반이 드러난다. 설치된 사다리·발판·손잡이·쇠고리는 없다. 장비를 쓰려면 실제 하강 방법에서 안전하게 고정할 조건을 확인해야 한다.",
    # 이미 허용된 내부 판정 자료를 모델에 전달할 때만 적용됩니다. 공개 카드나
    # 대사에 이 GM 항목을 새로 추가하지 않으며 원본 계산·DC는 보존합니다.
    "scn-s2-check-descend": "하강. 설치된 사다리나 발판은 없다. 밧줄 없이 내려가려면 근력(운동) DC 15이며 실패하면 d6 × 10피트 낙하한다. 낙하 피해는 10피트당 1d6, 최대 20d6이다(SRD Falling). 밧줄과 피톤을 쓰면 판정 없이 내려간다. 60피트 턱에서 한 번 쉴 수 있다.",
}


# 원래 모듈이 밑줄 이름까지 그대로 다시 내보내도록
__all__ = [name for name in dir() if not name.startswith("__")]
