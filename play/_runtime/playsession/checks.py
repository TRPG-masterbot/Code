"""행동 제안과 판정: 판정 방법 고르기, 물품 전달, 주사위 굴림 실행."""
from playsession.base import *  # noqa: F401,F403  (상수·도우미·import를 원래 파일과 똑같이 씀)


class ChecksMixin:

    def propose(self, choice_id, direct=False):
        if choice_id == "look:surroundings" and not self._travel_blocked():
            self.surroundings("주변을 둘러본다")
            return
        available = {c.id: c for c in self.choices()}
        if choice_id not in available:
            raise ValueError("현재 실행할 수 없는 행동입니다.")
        item = self.content.items.get(choice_id[4:]) if choice_id.startswith("buy:") else None
        if item and self.engine.s.gold_cp < item["price_cp"]:
            # 돈 부족 표시로 남긴 상품은 확인·시간 경과 없이 이유만 알립니다.
            raise ValueError(f"돈이 모자라 {item['name']}을(를) 살 수 없습니다. "
                             f"(가격 {fmt_money(item['price_cp'])}, 가진 돈 {fmt_money(self.engine.s.gold_cp)})")
        # 숨은 행동도 플레이어가 직접 하면 그때부터 열린 것으로 봅니다.
        self.reveal([choice_id])
        if self.engine.s.room == "well_side" and not getattr(self, "_committing_action_plan", False):
            entries = [row for row in self.content.choices_in_room("well_side") if row.get("operation") == "enter"]
            destinations = {effect["enter"] for row in entries for effect in row.get("effects", []) if "enter" in effect}
            if choice_id in {row["id"] for row in entries} or choice_id in {"move:" + room for room in destinations}:
                self.plan_action("우물 아래로 내려갈 방법을 확인한다")
                return
        if choice_id.startswith("descend:"):                      # 우물가에서 고른 하강 방법을 바로 실행
            self._descend(choice_id[len("descend:"):])
            return
        if choice_id.startswith("offer:"):
            self.present_request(choice_id[6:])
            return
        if choice_id.startswith("travel:"):
            self.travel_to(choice_id[7:])
            return
        if self.engine.developer:
            self.engine.s.vars["developer_used"] = True
            self.audit.append({"kind": "developer", "text": "개발자 모드에서 행동을 실행했습니다.",
                               "data": {"action_id": choice_id}})
        if choice_id.startswith("meet:"):
            self.visit_npc(choice_id[5:])
            return
        self.pending = {"type": "choice", "choice": choice_id, "label": available[choice_id].label,
                        "revision": self.revision, "roll": self._needs_roll(choice_id),
                        "actor_id": available[choice_id].recommended or self.engine.hero.id,
                        "check_text": available[choice_id].check_text,
                        "request": self.asked(choice_id)}
        methods = self.pending_check_options()
        if methods:
            self.pending["method_index"] = next(row["index"] for row in methods if row["recommended"])
        if direct and not self.pending["roll"]:
            self.resolve_pending()
        else:
            text = available[choice_id].check_text or "선택한 행동을 실행합니다."
            self.messages.append({"role": "assistant", "content": f"**행동 확인** · {available[choice_id].label}\n{text}\n아래 버튼으로 실행하거나 ‘실행’이라고 입력하세요."})
            self.last_status = "행동을 확인한 뒤 실행할 수 있습니다."
            self._capture_developer_checkpoint("판정 대기 · " + available[choice_id].label)


    def pending_check_options(self):
        """현재 가능한 판정의 원본 수단과 자기 수정치만 보여 줍니다."""
        pending = self.pending
        if not pending or pending.get("type") != "choice":
            return []
        if pending.get("revision") != self.revision:
            raise ValueError("게임 상태가 바뀌었습니다. 판정을 다시 선택하세요.")
        available = {row.id: row for row in self.choices()}
        view = available.get(pending["choice"])
        if view is None:
            raise ValueError("현재 실행할 수 없는 판정입니다.")
        check = self.content.choices.get(pending["choice"], {}).get("check")
        if not check:
            return []
        actor_id = pending.get("actor_id", self.engine.hero.id)
        if actor_id not in view.actors:
            raise ValueError("이 캐릭터는 현재 판정에 참여할 수 없습니다.")
        rows = self.engine.check_options(self.engine.s.member(actor_id), check)
        best = max(rows, key=lambda row: row["modifier"])["index"]
        selected = pending.get("method_index", best)
        self.engine.selected_check(self.engine.s.member(actor_id), check, selected)
        return [{key: row[key] for key in ("index", "label", "modifier", "dc", "formula")}
                | {"recommended": row["index"] == best, "selected": row["index"] == selected}
                for row in rows]


    def select_check_method(self, index, *, choice_id=None, revision=None):
        """굴림 전 선택만 바꾸며 게임 상태·방법 번호를 실행 직전 다시 확인합니다."""
        rows = self.pending_check_options()
        if (not rows or type(index) is not int or index not in {row["index"] for row in rows}
                or choice_id is not None and choice_id != self.pending["choice"]
                or revision is not None and revision != self.revision):
            raise ValueError("현재 판정에 없는 방법이거나 이전 화면의 선택입니다.")
        self.pending["method_index"] = index
        self.last_status = "판정 방법을 골랐습니다. 굴리면 이 방법으로 한 번 판정합니다."


    def _action_receipt(self, before, events):
        """구매 장부는 기존대로 기록하고, 고유 물품 전달은 이번 출력용으로 검증합니다."""
        purchase = record_action(self.transaction_ledger, before, self.engine, events)
        if purchase is not None:
            return purchase
        action_id = before["action_id"]
        definition = self.content.choices.get(action_id, {})
        declared = definition.get("item_handover") or {}
        card = self.content.cards.get(declared.get("source_card_id"), {})
        item_id = declared.get("item_id")
        source_npc = definition.get("target_npc")
        index = before["log_length"]
        if (definition.get("interaction") != "handover" or not isinstance(item_id, str)
                or not source_npc or npc_name(card) != source_npc
                or before["active_npc"] != source_npc or not before["available"]
                or card.get("room") != before["room_id"] or self.engine.s.room != before["room_id"]
                or len(self.engine.s.log) != index + 1 or self.engine.s.log[index].get("choice") != action_id
                or not isinstance(declared.get("explanation"), str) or not declared["explanation"].strip()):
            return None
        gives = [effect for effect in definition.get("effects", []) if effect.get("give") == item_id]
        quantity = gives[0].get("n", 1) if len(gives) == 1 else None
        if (type(quantity) is not int or quantity < 1 or definition.get("once") is not True
                or action_id not in self.engine.s.done
                or self.engine.s.inventory.get(item_id, 0) - before["inventory"].get(item_id, 0) != quantity
                or not any(event.kind == "item" and event.data.get("item") == item_id for event in events)):
            return None
        transfer = {"item_id": item_id, "item_name": self.content.items.get(item_id, {}).get("name", item_id),
            "quantity": quantity, "player_quantity": self.engine.s.inventory.get(item_id, 0),
            "transfer_completed": True, "npc_current_quantity": None, "npc_custody_status": "not_tracked",
            "from": npc_party(source_npc, card["id"]), "to": player_party(self.engine)}
        shown = {effect.get("show") for effect in definition.get("effects", []) if "show" in effect}
        clue_ids = [event.data["id"] for event in events if event.kind == "card"
                    and event.data.get("id") in shown
                    and self.content.cards.get(event.data.get("id"), {}).get("kind") == "clue"]
        handover = {**deepcopy(declared), "action_id": action_id, "source_npc": source_npc,
                    "item_name": transfer["item_name"], "quantity": transfer["quantity"],
                    "from": deepcopy(transfer["from"]), "to": deepcopy(transfer["to"]),
                    "knowledge_card_ids": clue_ids, "confirmed": True}
        return {"kind": "handover", "entry_id": f"handover:{index}", "source_log_index": index,
                "action_id": action_id, "confirmed": True, "knowledge_npcs": [source_npc],
                "transfers": [deepcopy(transfer)], "payments": [], "item_handover": handover}


    def _automatic_handovers(self, parent_id):
        """장면이 선언한 같은 상대의 무판정 물품 전달만 기존 엔진 선택으로 이어갑니다."""
        parent = self.content.choices.get(parent_id, {})
        if parent.get("interaction") != "accept" or parent.get("target_npc") != self.npc:
            return [], [], []
        events, receipts, executed = [], [], []
        for identifier in parent.get("auto_followups", [])[:4]:
            child = self.content.choices.get(identifier, {})
            effects = child.get("effects", [])
            if (identifier in executed or identifier not in {row.id for row in self.engine.available_choices()}
                    or child.get("interaction") != "handover" or child.get("target_npc") != self.npc
                    or child.get("room") != self.engine.s.room or "check" in child
                    or not child.get("item_handover") or self.engine.s.pending or self.engine.s.combat
                    or any(len(effect) != 1 or not set(effect) <= {"flag", "give", "show", "say"}
                           for effect in effects)):
                continue
            before = before_action(self.engine, self.npc, identifier, TRANSACTION_BINDINGS)
            child_events = self.engine.choose(identifier)
            receipt = self._action_receipt(before, child_events)
            events.extend(child_events)
            executed.append(identifier)
            if receipt is not None:
                receipts.append(receipt)
        return events, receipts, executed


    def can_force_pending_roll(self):
        """개발자 버튼은 실제 플레이어 판정·명중 굴림이 있는 행동에만 보입니다."""
        pending = self.pending
        if (not self.engine.developer or not pending or not pending.get("roll")
                or pending.get("revision") != self.revision):
            return False
        if pending.get("type") == "free_check":
            return pending.get("ability") in ABILITY_KO
        if pending.get("type") != "choice":
            return False
        identifier = pending.get("choice", "")
        if identifier not in {row.id for row in self.choices()}:
            return False
        if self.content.choices.get(identifier, {}).get("check"):
            try:
                return any(row["selected"] for row in self.pending_check_options())
            except ValueError:
                return False
        if identifier.startswith(("cmb:attack:", "cmb:unarmed:", "cmb:subdue:", "cmb:escape")):
            return True
        if identifier.startswith("cmb:cast:"):
            spell = self.content.rules.get("spells", {}).get(identifier.split(":")[2], {})
            return spell.get("kind") == "attack"
        return False


    def resolve_pending_developer(self, success):
        """일반 실행 경로의 다음 대상 굴림 결과만 명시적으로 바꾸고 즉시 해제합니다."""
        self.engine.require_developer()
        if type(success) is not bool or not self.can_force_pending_roll():
            raise ValueError("현재 선택한 판정·공격 굴림에서만 성공·실패를 시험할 수 있습니다.")
        pending = self.pending
        original_success = self.engine.next_success
        self.engine.next_success = False
        self.engine.pending_roll_override = {"success": success,
            "actor_id": pending.get("actor_id", self.engine.hero.id)}
        self.audit.append({"kind": "developer", "text": "현재 굴림의 테스트 결과를 지정했습니다.",
            "data": {"forced_success": success, "choice_id": pending.get("choice"),
                     "revision": self.revision}})
        try:
            return self.resolve_pending()
        finally:
            self.engine.pending_roll_override = None
            self.engine.next_success = original_success


    def resolve_pending(self):
        if not self.pending:
            raise ValueError("대기 중인 행동이나 주사위 판정이 없습니다.")
        pending = self.pending
        if pending["revision"] != self.revision:
            raise ValueError("게임 상태가 바뀌었습니다. 현재 행동을 다시 선택하세요.")
        if pending.get("type") == "choice":
            methods = self.pending_check_options()
            if methods and not any(row["selected"] for row in methods):
                raise ValueError("판정 방법을 먼저 선택하세요.")
        resolution = None
        if pending.get("choice") in {"inspire:yes", "inspire:no"}:
            resolution = inspiration_choice_source(self.engine)
            if resolution is None:
                raise ValueError("다시 굴릴 원래 판정의 실행 기록을 확인할 수 없습니다.")
        action_before = public_snapshot(self)
        self._capture_developer_checkpoint("실행 전 · " + pending.get("label", "현재 행동"))
        self.pending = None
        before_values = {"room": self.engine.s.room, "gold_cp": self.engine.s.gold_cp,
                         "inventory": dict(self.engine.s.inventory), "hp": self.engine.hero.hp}
        transaction_records, executed_action_ids = [], []
        if pending["type"] == "choice":
            definition = self.content.choices.get(pending["choice"], {})
            target = definition.get("target_npc")
            if target and definition.get("interaction") in {"accept", "handover"}:
                card = self.npc_cards().get(target, {})
                if (not card or not self._person_present(card)
                        or card["id"] not in self.engine.s.shown
                        or not self.engine.eligible(card["id"]) or not self.engine.npc_can_talk(card["id"])):
                    raise ValueError("현재 장소에서 부탁이나 물품을 주고받을 상대를 확인할 수 없습니다.")
                # 명시한 상대에게 하는 행동은 이전 대화창 선택과 관계없이 그 상대에 연결합니다.
                self.npc, self.scene_focus_explicit = target, False
            action_snapshot = before_action(self.engine, self.npc, pending["choice"], TRANSACTION_BINDINGS)
            if pending["choice"].startswith("talk:"):
                card = self.content.cards.get(pending["choice"][5:], {})
                if not npc_name(card):
                    raise ValueError("대화할 인물을 확인할 수 없습니다.")
                name = npc_name(card)
                self.talk_to(name)
                if pending.get("request"):
                    self.histories.setdefault(name, []).append({"role": "user", "content": pending["request"], **self.here()})
                exchanged = any(row.get("role") == "assistant" and row.get("conversation_milestone") is True
                                for row in self.histories.get(name, []))
                events = [Event("interaction", josa(name, "와") + " 대화를 이어간다." if exchanged else name + "에게 이야기를 시작한다.")]
            else:
                events = self.engine.choose(pending["choice"], actor_id=pending.get("actor_id"),
                                            method_index=pending.get("method_index"))
                if resolution is not None:
                    completed = inspiration_choice_source(self.engine, len(self.engine.s.log) - 1)
                    if completed is None or completed["choice_id"] != resolution["choice_id"]:
                        raise ValueError("영감 판정의 실제 결과 기록을 확인할 수 없습니다.")
                    resolution = completed
                for name, card in self.npc_cards().items():
                    if self._approach(card) == pending["choice"]:
                        self.npc = name
            # 부모 기록을 자식 실행 전에 확인하여 각 log 위치와 실제 수량 차이를 보존합니다.
            receipt = self._action_receipt(action_snapshot, events)
            if receipt is not None:
                transaction_records.append(receipt)
            executed_action_ids.append(pending["choice"])
            follow_events, follow_receipts, follow_ids = self._automatic_handovers(pending["choice"])
            events.extend(follow_events)
            transaction_records.extend(follow_receipts)
            executed_action_ids.extend(follow_ids)
            for event in events:
                card = self.content.cards.get(event.data.get("id"), {}) if event.kind == "card" else {}
                if npc_name(card) and pending.get("request"):
                    self.histories.setdefault(npc_name(card), []).append({"role": "user", "content": pending["request"], **self.here()})
        else:
            _, event = self.engine.roll_check(self.engine.hero, {"ability": pending["ability"], "dc": 15})
            events = [event, Event("status", "자유 판정 결과를 기록했습니다. 시나리오 보상·이동·단서는 해당 행동으로 확인합니다.")]
        inventory = self.engine.s.inventory
        changes = [{"item_id": item_id, "item_name": self.content.items.get(item_id, {}).get("name", item_id),
                    "quantity_change": inventory.get(item_id, 0) - before_values["inventory"].get(item_id, 0)}
                   for item_id in sorted(set(inventory) | set(before_values["inventory"]))
                   if inventory.get(item_id, 0) != before_values["inventory"].get(item_id, 0)]
        delta = {"executed_action_id": pending.get("choice"), "room_before": before_values["room"],
                 "state_before": action_before,
                 "executed_action_ids": executed_action_ids,
                 "method_index": pending.get("method_index"),
                 "room_after": self.engine.s.room, "gold_cp_change": self.engine.s.gold_cp - before_values["gold_cp"],
                 "inventory_changes": changes, "hp_change": self.engine.hero.hp - before_values["hp"],
                 "engine_pending": bool(self.engine.s.pending)}
        if resolution is not None:
            delta["resolved_action_id"] = resolution["choice_id"]
        outcome = self._record(events, transaction_records,
                               choice_id=resolution["choice_id"] if resolution else pending.get("choice"),
                               player_input=pending.get("request") or pending.get("label", "행동을 실행한다"),
                               engine_delta=delta)
        if not outcome.get("error") and not outcome.get("generated"):
            self.last_status = "행동 결과를 게임 상태에 반영했습니다."
        # 인물에게 다가가 인사를 주고받으면, 다음 내 차례부터 그 사람을 상대하는 행동이 열린다 (예: 메라의 노래 듣기)
        greeted = next((name for name, card in self.npc_cards().items()
                        if self._approach(card) == pending.get("choice")), None)
        if greeted and not outcome.get("error"):
            self._notice_person(greeted)
        if pending.get("choice", "").startswith("npc:attack:") and self.engine.s.combat:
            unarmed = next((choice.id for choice in self.choices() if choice.id.startswith("cmb:unarmed:")), None)
            if unarmed:
                self.propose(unarmed, direct=False)
        self.refresh_suggestions()
        if any(event.kind == "move" for event in events):
            self._auto_meet_target()


    def free_check(self, ability):
        self.engine.require_developer()
        if ability not in ABILITY_KO:
            raise ValueError("알 수 없는 능력치입니다.")
        if self.engine.s.combat:
            raise ValueError("전투 중에는 현재 전투 행동을 선택하세요.")
        self.pending = {"type": "free_check", "ability": ability, "revision": self.revision,
                        "label": f"{ABILITY_KO[ability]} 자유 판정", "roll": True,
                        "check_text": "테스트용 보통 난이도 DC 15 · 캐릭터 능력 수정치 적용"}
        self.messages.append({"role": "assistant", "content": f"{ABILITY_KO[ability]} 판정이 준비됐습니다. DC 15입니다. 🎲 굴린다를 누르세요."})
        self.last_status = "자유 판정은 결과만 기록하며 시나리오 사건을 대신 확정하지 않습니다."


    def utility_dice(self, expr):
        self.engine.require_developer()
        match = DICE_EXPR.fullmatch(expr)
        if not match or not 1 <= int(match[1] or 1) <= 20 or not 2 <= int(match[2]) <= 100:
            raise ValueError("주사위는 1~20개, 2~100면 범위로 입력하세요. 예: 1d20, 2d6+3")
        total, rolls = self.engine.dice.roll(expr)
        self._record([Event("check", f"🎲 {expr}: {rolls} → 합계 {total}", {"expression": expr, "rolls": rolls, "total": total})])
        self.last_status = "일반 주사위 결과입니다. 별도의 행동 성공·실패 판정은 아닙니다."
