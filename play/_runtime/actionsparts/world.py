"""세계 관찰 표시, 하강 계획, 준비 장비 고르기."""
import re
from copy import deepcopy
from itertools import product
import json
from pathlib import Path
from actionsparts.intents import (
    CASTING_ITEMS, LIGHT_ITEMS, PROFILE_ID, STARTING_BAG, WORLD_CARD_OBSERVATIONS,
    WORLD_PRESENTATION_POLICY, WORLD_ROOM_OBSERVATIONS, descent_intent, plain_text,
)


def descend(game, message):
    """방법 질문이 아닌 하강 선언에서, 말한 장비로 바로 할 수 있는 안전한 방법이 하나면 그 ID를 돌려줍니다."""
    text = plain_text(message)
    intent = descent_intent(message)
    if not intent or intent["kind"] != "execute" or intent["style"] != "safe":
        return None
    flat = re.sub(r"\s+", "", text).casefold()
    said = set()
    for key, item in game.content.items.items():
        name = item.get("name", "")
        # '쐐기 (Iron Spikes)'는 한국어 이름과 괄호 속 영어 이름을 모두 봅니다.
        labels = {name.split("(", 1)[0].strip(), *re.findall(r"\(([^)]+)\)", name)}
        if any(label and re.sub(r"\s+", "", label).casefold() in flat for label in labels):
            said.add(key)
    if not said:
        return None
    plan = build_descent_plan(game, message)
    ready = [row for row in plan.get("methods", []) if row["satisfied"] and row["risk"] == "none"
             and any(said & set(option) for option in row["item_options"])]
    return ready[0]["id"] if len(ready) == 1 else None
WORLD_ACTION_LABELS = {"su_rope_down": "밧줄을 고정해 안전하게 내려간다",
                       "ws_descend": "우물 아래로 내려갈 방법을 정한다",
                       "ld_bricks": "벽돌 더미를 치우고 틈을 살핀다",
                       "sl_walk_past": "주변을 살피며 그대로 지나간다"}


def present_world_observation(engine, text, *, source_kind=None, source_id=None):
    """장소·카드·실행 ID에 묶인 완전한 출력 투영입니다. 감사 원문은 변경하지 않습니다."""
    if not isinstance(text, str):
        return text
    if source_kind == "card":
        return WORLD_CARD_OBSERVATIONS.get(source_id, text)
    if engine.s.room not in {"well_side", "shaft_upper", "ledge_60", "shaft_lower"}:
        return text
    if source_kind == "room":
        return WORLD_ROOM_OBSERVATIONS.get(engine.s.room, text)
    if source_kind == "action" and source_id == "ws_descend":
        return "선택한 하강 방법을 실행하기 위해 우물 안쪽의 수직 갱도 상부로 이동했다."
    if source_kind == "action" and source_id == "su_rope_down":
        return "밧줄을 단단히 고정한 뒤, 밧줄을 이용해 아래 턱으로 내려갔다."
    if source_kind == "action" and source_id == "ld_climb_up":
        return "암벽을 타고 위쪽 구간으로 올라갔다."
    return text


def world_action_label(identifier, fallback):
    return WORLD_ACTION_LABELS.get(identifier, fallback)


def build_descent_plan(game, message=""):
    """관찰한 하강 구간의 방법·장비·위험만 조회합니다. 선택·굴림·이동은 하지 않습니다."""
    engine, content, state = game.engine, game.content, game.engine.s
    if state.pending or state.combat or state.ended:
        return {"goal": "하강 방법 확인", "methods": [], "blocked_reason": "현재 판정·전투를 먼저 마쳐 주세요."}
    entrances, candidates, hint = [], [], None
    if state.room == "well_side":
        hint = well_preparation_hint(game)
        if not hint:
            return {"goal": "하강 방법 확인", "methods": [], "blocked_reason": "우물 입구를 먼저 살펴 실제로 이어진 구간을 확인하세요."}
        entrances = [row["id"] for row in content.choices_in_room(state.room)
                     if row.get("operation") == "enter" and row.get("next_action_id") == "ws_open_well"]
        identifiers = [row["action_id"] for row in hint["safe_descent_methods"] + hint["risk_descent_alternatives"]]
        candidates = [content.choices[key] for key in dict.fromkeys(identifiers)]
    else:
        candidates = [row for row in content.choices_in_room(state.room)
                      if re.search(r"내려|하강", row.get("label", "")) and _entered_rooms(row)]
    available = {row.id for row in engine.available_choices()}
    methods = []
    for choice in candidates:
        options = _positive_item_options(choice.get("requires"), engine)
        items = [sorted(option) for option in options]
        ready = bool(engine.cond(choice.get("requires")))
        first = entrances[:1]
        steps = first + [choice["id"]]
        requirements = [" + ".join(content.items[key]["name"] for key in option) for option in items if option]
        methods.append({"id": choice["id"], "label": world_action_label(choice["id"], choice["label"]), "action_ids": steps,
            "requirements": requirements, "item_options": items, "satisfied": ready and all(key in available for key in first),
            "risk": "fall" if choice.get("check") else "none", "check": deepcopy(choice.get("check")),
            "source_action_id": choice["id"], "changes_state": False})
    # 이미 고정한 밧줄은 원본 출구 조건을 따라 다시 이용할 수 있습니다.
    if entrances and state.vars.get("rope_anchored"):
        # 지상으로 돌아온 뒤에도 설치한 자기 밧줄은 남아 있습니다. 입구 진입과
        # 상부의 실제 출구를 한 계획으로 연결하되 단계마다 실행 직전 재검사합니다.
        entry = content.choices[entrances[0]]
        for upper in _entered_rooms(entry):
            room = content.rooms.get(upper, {})
            for target in content.exits(upper):
                condition = room.get("exit_requires", {}).get(target)
                if target == state.room or not condition or not engine.cond(condition):
                    continue
                if "rope_anchored" not in json.dumps(condition, ensure_ascii=False):
                    continue
                methods.append({"id": "reuse_rope:" + target,
                    "label": "이미 고정한 밧줄로 내려간다: " + content.room_name(target),
                    "action_ids": entrances[:1] + ["move:" + target],
                    "requirements": ["이미 고정한 밧줄"], "item_options": [],
                    "satisfied": all(key in available for key in entrances[:1]),
                    "risk": "none", "check": None, "source_action_id": "move:" + target,
                    "changes_state": False})
    destinations = {target for choice in candidates for target in _entered_rooms(choice)}
    if not entrances:
        for target in destinations:
            identifier = "move:" + target
            if identifier in available:
                methods.append({"id": identifier, "label": content.room_name(target) + "으로 이어진 길을 이용한다",
                    "action_ids": [identifier], "requirements": [], "item_options": [], "satisfied": True,
                    "risk": "none", "check": None, "source_action_id": identifier, "changes_state": False})
    return {"goal": "하강 방법 확인", "methods": methods, "commit_required": True,
            "changes_state": False, "world_policy": deepcopy(WORLD_PRESENTATION_POLICY),
            "purchase_options": deepcopy((hint or {}).get("purchase_options", [])),
            "lighting": deepcopy((hint or {}).get("lighting", {})),
            "blocked_reason": None if methods else "현재 장소에는 확인한 하강 경로가 없습니다. 내려가려는 장소로 이동해 입구를 먼저 살펴보세요."}


def apply_preparation_loadout(engine):
    """원본 시작 장비 뒤 새게임 가방만 바꿉니다. 적용했으면 True입니다.

    무기·방어구·주문·슬롯·숙련·금액은 그대로 둡니다. 기존 주문책·성표는
    별도 장착 기록으로 옮깁니다. 미휴대 물품을 판매하거나 추가 금액을 주지
    않습니다. 불러온 게임·체크포인트·이미 진행한 상태에는 재지급하지 않습니다.
    """
    state, hero = engine.s, engine.hero
    setup = state.vars.get("setup")
    if not isinstance(setup, dict) or setup.get("starting_equipment_applied") is not True:
        raise ValueError("원본 시작 장비를 먼저 적용해야 합니다.")
    profile = setup.get("preparation_profile")
    if isinstance(profile, dict) and profile.get("id") == PROFILE_ID:
        return False
    if (state.log or state.done or state.minutes or state.room != engine.c.start_room
            or state.scene != engine.c.start_scene or state.pending or state.combat or state.ended):
        return False
    if any(identifier not in engine.c.items for identifier in STARTING_BAG):
        raise ValueError("현재 원본에 식량·응급 처치 도구가 정의되어 있지 않습니다.")
    original_setup, original_bag = deepcopy(setup), deepcopy(state.inventory)
    equipped = deepcopy(setup.get("equipped_items") or {})
    moved = {}
    for identifier, quantity in original_bag.items():
        if identifier in CASTING_ITEMS or identifier.startswith("arcane_focus_"):
            equipped[identifier] = equipped.get(identifier, 0) + quantity
            moved[identifier] = quantity
    # tools는 소유한 도구이고 tool_profs는 숙련입니다. 가방에서 뺀 도구가
    # Character.tools를 통해 여전히 사용 가능한 것으로 남지 않게 합니다.
    original_tools = list(hero.tools)
    hero.tools = [identifier for identifier in hero.tools
                  if identifier not in engine.c.items or identifier in STARTING_BAG or identifier in equipped]
    state.inventory = deepcopy(STARTING_BAG)
    kit_uses = engine.c.items["healers_kit"].get("uses")
    if type(kit_uses) is int and kit_uses > 0:
        state.vars["healers_kit_uses"] = STARTING_BAG["healers_kit"] * kit_uses
    setup["equipped_items"] = equipped
    setup["preparation_profile"] = {
        "id": PROFILE_ID, "applied_once": True, "starting_bag": deepcopy(STARTING_BAG),
        "original_startup": original_setup, "original_carried_items": original_bag,
        "casting_items_moved_to_equipment": moved, "original_owned_tools": original_tools,
        "supply_adjustment": {key: quantity - original_bag.get(key, 0)
                              for key, quantity in STARTING_BAG.items()},
        "not_carried_from_original_bag": {key: quantity for key, quantity in original_bag.items()
                                          if key not in STARTING_BAG and key not in moved},
        "source": "output_adapter_user_selected_starting_bag",
        "note": "가방은 식량 2개·응급 처치 도구 1개. 기본 장착과 시작 금액은 원본대로 유지한다."}
    return True


def _positive_item_options(condition, engine):
    """원본 조건의 양수 물품 조합만 읽습니다. 그 외 조건은 엔진으로 확인합니다."""
    if condition is None:
        return [frozenset()]
    if not isinstance(condition, dict) or len(condition) != 1:
        return []
    if "item" in condition:
        return [frozenset([condition["item"]])] if condition["item"] in engine.c.items else []
    if "all" in condition:
        children = [_positive_item_options(row, engine) for row in condition["all"]]
        if not children or any(not rows for rows in children):
            return []
        return list(dict.fromkeys(frozenset().union(*rows) for rows in product(*children)))[:32]
    if "any" in condition:
        return list(dict.fromkeys(option for row in condition["any"]
                                  for option in _positive_item_options(row, engine)))[:32]
    try:
        return [frozenset()] if engine.cond(condition) else []
    except (KeyError, TypeError, ValueError):
        return []


def _entered_rooms(choice):
    return list(dict.fromkeys(row["enter"] for key in ("effects", "success", "failure")
                             for row in choice.get(key, []) if isinstance(row.get("enter"), str)))


def _shop_options(game, missing_options):
    """판매 목록·현재 재고·가격을 확인합니다. 알지 못하는 인물은 이름을 공개하지 않습니다."""
    content, state = game.content, game.engine.s
    path = Path(__file__).parent.with_name("transaction_bindings.json")
    bindings = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    shops = []
    for row in bindings.get("shops", []):
        menu = content.choices.get(row.get("menu_action_id"), {})
        seller = content.cards.get(row.get("seller_card_id"), {})
        if (not seller or menu.get("room") != row.get("room_id")
                or not any(effect.get("show") == row.get("menu_card_id") for effect in menu.get("effects", []))):
            continue
        place = game._person_place(seller) if hasattr(game, "_person_place") else row["room_id"]
        shops.append({"room_id": row["room_id"], "location_id": place,
                      "seller_card_id": row["seller_card_id"], "source_seller_name": row["seller_npc"],
                      "seller_name": row["seller_npc"] if row["seller_card_id"] in state.shown else None,
                      "source_menu_action_id": row["menu_action_id"], "source_menu_card_id": row["menu_card_id"]})
    options = []
    for missing in missing_options:
        products = []
        for identifier in sorted(missing):
            item = content.items[identifier]
            stock = state.stock.get(identifier, item.get("stock"))
            price = item.get("price_cp")
            if (identifier not in content.shop_order or type(price) is not int or price < 0
                    or stock is not None and (type(stock) is not int or stock <= 0)):
                break
            products.append({"item_id": identifier, "name": item["name"], "quantity": 1, "price_cp": price})
        else:
            total = sum(row["price_cp"] for row in products)
            options.append({"items": products, "total_cp": total, "affordable": state.gold_cp >= total,
                            "shops": deepcopy(shops)})
    return sorted(options, key=lambda row: (row["total_cp"], len(row["items"])))


def well_preparation_hint(game, inspected_action_id=None):
    """실제 우물 관찰 뒤 준비물의 사실·플레이어 생각을 돌려줍니다. 상태는 바꾸지 않습니다.

    밧줄 없는 판정 하강과 판정 없는 장비 하강을 구분합니다. 광원은 원본에
    활성 조건이 없으면 권고로만 쓰며, 암시야와 구현된 조명 주문을 대안으로
    남깁니다. 특정 인물 대사나 새로운 강제 구매 조건은 만들지 않습니다.
    """
    engine, content = game.engine, game.content
    state = engine.s
    identifier = inspected_action_id or "ws_open_well"
    inspection = content.choices.get(identifier, {})
    if (not inspection or inspection.get("operation") != "inspect" or inspection.get("room") != state.room
            or identifier not in state.done or state.pending or state.combat or state.ended):
        return None
    shown = [row["show"] for row in inspection.get("effects", []) if row.get("show")]
    if shown and not any(engine.hero.id in state.shown.get(card_id, []) for card_id in shown):
        return None
    # 관찰한 입구에서 이어지는 첫 하강 구간의 정의만 읽습니다. 먼 장면의
    # 물품·보상·등장인물이나 원본 비밀 카드를 끌어오지 않습니다.
    entrances = [row for row in content.choices_in_room(state.room)
                 if row.get("next_action_id") == identifier and row.get("operation") == "enter"]
    destination_ids = {room for row in entrances for room in _entered_rooms(row)}
    candidates = [row for room in destination_ids for row in content.choices_in_room(room)
                  if any(target != state.room for target in _entered_rooms(row))]
    if not candidates:
        return None
    safe, risky = [], []
    for choice in candidates:
        if choice.get("actor", "any") != "party" and not engine._actor_pool(choice):
            continue
        options = _positive_item_options(choice.get("requires"), engine)
        if not options:
            continue
        if choice.get("check"):
            risky.append({"action_id": choice["id"], "check": deepcopy(choice["check"]),
                          "currently_condition_ready": bool(engine.cond(choice.get("requires")))})
        elif any(options):
            safe.append({"action_id": choice["id"], "item_options": [sorted(row) for row in options]})
    item_options = list(dict.fromkeys(frozenset(row) for action in safe for row in action["item_options"]))
    missing_options = [frozenset(item for item in option if not state.has_item(item)) for option in item_options]
    installed_rope = bool(state.vars.get("rope_anchored"))
    safe_ready = installed_rope or bool(missing_options) and any(not option for option in missing_options)
    purchases = _shop_options(game, [option for option in missing_options if option])
    suggested = []
    for shop in purchases[0]["shops"] if purchases else []:
        suggested.append({"id": shop["location_id"], "name": "대장간",
            "npc_name": shop["source_seller_name"], "npc_card_id": shop["seller_card_id"],
            "native_room_id": shop["room_id"], "source_menu_action_id": shop["source_menu_action_id"],
            "source_menu_card_id": shop["source_menu_card_id"],
            "discovery_basis": "player_observed_preparation_need_and_source_shop",
            "introduced_by_npc": False})
    hero = engine.hero
    spells = content.rules.get("spells", {})
    light_spells = [identifier for identifier in [*hero.cantrips, *hero.spells]
                    if spells.get(identifier, {}).get("kind") in {"light", "illumination"}]
    lighting = {"darkvision_ft": hero.darkvision, "light_spells": light_spells,
                "owned_light_items": [key for key in sorted(LIGHT_ITEMS) if state.has_item(key)],
                "active_light_state": "not_defined_by_source", "mandatory_purchase": False}
    if installed_rope:
        thought = "이미 고정한 밧줄이 남아 있다. 가방에서 장비를 다시 꺼내지 않고 설치한 밧줄로 내려갈 수 있다."
    elif safe_ready:
        thought = "우물 아래는 깊고 어둡다. 챙긴 장비를 어떻게 고정해 내려갈지 먼저 확인해야겠다."
    elif purchases:
        thought = "우물 아래는 깊고 어둡다. 안전하게 내려가려면 밧줄과 고정 장비를 갖춰야 하니, 부족한 준비물은 마을 대장간에서 알아보자."
    else:
        thought = "우물 아래는 깊고 어둡다. 가진 장비와 내려갈 방법부터 차분히 확인해야겠다."
    return {"kind": "player_preparation_thought", "text": thought, "source_action_id": identifier,
            "safe_descent_methods": safe, "safe_descent_equipment_ready": safe_ready,
            "safe_descent_missing_options": [sorted(row) for row in missing_options],
            "risk_descent_alternatives": risky, "purchase_options": purchases, "lighting": lighting,
            "suggested_locations": suggested,
            "scope": "observed_entrance_and_first_descent_segment", "changes_state": False}


# 원래 모듈이 밑줄 이름까지 그대로 다시 내보내도록
__all__ = [name for name in dir() if not name.startswith("__")]
