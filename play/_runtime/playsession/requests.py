"""장소·인물 확인, NPC 부탁(의뢰) 표시·수락, 상점 목록·구매, 행동 계획."""
from playsession.base import *  # noqa: F401,F403  (상수·도우미·import를 원래 파일과 똑같이 씀)


class RequestsMixin:

    def npc_cards(self):
        """원본 카드의 표시 이름으로 NPC 카드를 찾습니다. 카드 내용은 바꾸지 않습니다."""
        return {npc_name(card): card for card in self.content.cards.values() if npc_name(card)}


    def current_place(self):
        """엔진 지역 ID는 유지하고 현재 들어가 있는 대장간·여관만 구분합니다."""
        native = self.engine.s.room
        place = self.engine.s.vars.get("presentation_place", "village_market:forge") if native == "village_market" else native
        if place not in MARKET_SPACES and native == "village_market":
            place = "village_market:forge"
        return {"id": place, "native_id": native,
                "name": MARKET_SPACES[place]["name"] if place in MARKET_SPACES else self.content.room_name(native)}


    def _person_place(self, card):
        return next((key for key, value in MARKET_SPACES.items() if value["npc_id"] == card.get("id")), card.get("room"))


    def _place_aliases(self, identifier):
        """지도 이름만 정규화합니다. 원본 장소·경로·실행 조건은 바꾸지 않습니다."""
        declared = self.content.rooms.get(identifier, {}).get("navigation_aliases", [])
        declared = declared if isinstance(declared, (list, tuple)) else []
        return list(dict.fromkeys(value.strip() for value in
            [*PLACE_NAME_ALIASES.get(identifier, ()), *declared] if isinstance(value, str) and value.strip()))


    def _person_present(self, card):
        return card.get("room") == self.engine.s.room and self._person_place(card) == self.current_place()["id"]


    def _place_allowed(self, place):
        if place not in MARKET_SPACES:
            return self._story_room_allowed(place)
        if not self._story_room_allowed("village_market"):
            return False
        card = self.content.cards[MARKET_SPACES[place]["npc_id"]]
        return self._story_person_allowed(card)


    def _request_candidates(self, speaker=None):
        """현재 실제로 마주한 NPC의 원본 수락 선언만 찾습니다."""
        speaker = self.npc if speaker is None else speaker
        card = self.npc_cards().get(speaker, {})
        if not card or not self._person_present(card) or card["id"] not in self.engine.s.shown:
            return []
        legal = {row.id for row in self.engine.available_choices()}
        return [row for row in self.content.choices.values() if row.get("interaction") == "accept"
                and row.get("target_npc") == speaker and row.get("room") == self.engine.s.room
                and (row["id"] in legal or row["id"] in self.engine.s.done)]


    def _request_quest(self, definition):
        changed = {effect["var"] for effect in definition.get("effects", []) if "var" in effect}
        def referenced(value):
            if isinstance(value, dict):
                return ({value["var"]} if "var" in value else set()) | set().union(*(referenced(x) for x in value.values()))
            if isinstance(value, list):
                return set().union(*(referenced(x) for x in value))
            return set()
        return next((quest for scene in self.content.scenes for quest in scene.get("quest_log", {}).values()
                     if changed & referenced(quest.get("accepted_when"))), {})


    def request_view(self):
        """화면에 실제로 표시한 부탁만 제안·진행·완료 상태로 반환합니다."""
        records = self.engine.s.vars.get("request_disclosures", {})
        result = []
        for identifier, record in records.items():
            definition = self.content.choices.get(identifier, {})
            if definition.get("interaction") != "accept" or not isinstance(record, dict):
                continue
            row = deepcopy(record)
            quest = self._request_quest(definition)
            accepted = identifier in self.engine.s.done
            row["status"] = ("completed" if accepted and quest.get("completed_when")
                             and self.engine.cond(quest["completed_when"]) else "accepted" if accepted else "offered")
            result.append(row)
        return result


    def _confirmed_offer(self, speaker=None):
        name = self.npc if speaker is None else speaker
        return next((row for row in self.request_view() if row["issuer"]["name"] == name), None)


    def _request_record(self, definition):
        speaker = definition["target_npc"]
        card = self.npc_cards()[speaker]
        quest = self._request_quest(definition)
        effects = definition.get("effects", [])
        grants = [{"kind": "money", "amount_cp": row["gold_cp"]} for row in effects
                  if type(row.get("gold_cp")) is int and row["gold_cp"] > 0]
        return {"event_id": "offer:" + token_urlsafe(8), "request_id": definition["id"],
                "source_choice_id": definition["id"], "issuer": {"name": speaker, "speaker_id": card["id"]},
                "status": "offered", "title": quest.get("title") or speaker + "의 부탁",
                "purpose": quest.get("summary") or definition.get("purpose") or definition["label"],
                "acceptance_label": definition["label"], "on_acceptance": grants}


    def present_request(self, identifier):
        """제안 내용을 실제로 표시한 뒤에만 수락을 엽니다. 원본 효과는 실행하지 않습니다."""
        definition = next((row for row in self._request_candidates() if row["id"] == identifier), None)
        if not definition or identifier in self.engine.s.done or self.pending or self.engine.s.pending or self.engine.s.combat:
            raise ValueError("지금 들을 수 있는 부탁이 아닙니다.")
        existing = self.engine.s.vars.setdefault("request_disclosures", {})
        if identifier in existing:
            return
        record = self._request_record(definition)
        # 제안과 수락은 별도 사건입니다. 여기서는 돈·물품 효과를 실행하지 않습니다.
        text = "**의뢰 제안 · " + record["title"] + "**\n\n" + record["purpose"]
        if record["on_acceptance"]:
            text += "\n\n수락 시 준비금: " + " · ".join(fmt_money(row["amount_cp"]) for row in record["on_acceptance"])
        self.messages.append({"role": "assistant", "speaker": "", "kind": "narration", "content": text,
                              "offer_event_id": record["event_id"]})
        existing[identifier] = record
        self.audit.append({"kind": "offer", "text": text, "data": deepcopy(record)})
        self.revision += 1
        # 부탁을 듣는 자리에서는 대장간·여관 같은 준비 장소를 지도에만 조용히 엽니다.
        # 할빅의 안내 대사는 의뢰를 수락한 뒤 확정 결과와 함께 붙습니다.
        self._publish_next_introduction(self.npc, silent=True)
        display_event = {"event_id": record["event_id"], "executed_action_ids": [],
                         "outcome": {"status": "offered", "action_id": definition["id"]}}
        self._record_turn_diagnostics("action", "부탁의 내용을 듣는다",
            {"confirmed_offer": record, "controller_event": display_event, "npc_name": self.npc},
            {"text": text, "model_generated": False, "response_origin": "controller_offer_display"}, time.perf_counter())
        if self.api and callable(self.api.get("generate_from_handoff")):
            # 의뢰 카드는 생성 실패에도 남습니다. 자세한 부탁은 현재 NPC가 설명합니다.
            self.turn_intent, self.turn_needs_information = "listen", True
            self._generate_dialogue("부탁하시는 일과 그 이유, 준비 조건을 말씀해 주세요.", "TALK",
                {"kind": "offer", "intent": "listen", "needs_information": True, "needs_state": False,
                 "_turn_started": time.perf_counter()})
        self.refresh_suggestions()
        self.last_status = "부탁의 내용을 확인했습니다. 수락 여부를 선택할 수 있습니다."


    def dialogue_affordances(self):
        """대사와 화면이 같은 현재 서비스·공개 장비 조건을 참고합니다."""
        services = []
        # 상인이 재고를 추측하지 않도록 실제 남은 수량을 함께 넘깁니다.
        stock = {row["item_id"]: row["stock"] for row in self.catalogue_rows()}
        for choice in self.choices():
            definition = self.content.choices.get(choice.id, {})
            if choice.id.startswith("buy:") or any("long_rest" in effect for effect in definition.get("effects", [])):
                row = {"id": choice.id, "label": choice.label,
                       "kind": "purchase" if choice.id.startswith("buy:") else "rest"}
                left = stock.get(choice.id[4:]) if choice.id.startswith("buy:") else None
                if left is not None:
                    row["stock"] = left
                    row["label"] += f" · 남은 재고 {left}개"
                services.append(row)
        place = MARKET_SPACES.get(self.current_place().get("id"), {})
        if place.get("service") == "shop":
            services.insert(0, {"id": "shop:catalogue", "label": "판매 목록과 현재 재고 확인", "kind": "catalogue"})
        # 미발견 장소의 하강 조건을 미리 읽어 오지 않습니다. 화면과 같은 공개 범위입니다.
        checks = [{"label": row["label"], "requirements": row["requirement"],
                   "available": row["satisfied"], "missing": [] if row["satisfied"] else [row["requirement"]]}
                  for row in equipment_rows(self)]
        return {"services": services, "services_complete": True, "equipment_checks": checks}


    def confirmed_information(self, scope):
        """게임이 답을 가진 조회는 생성 문장으로 다시 추측하지 않고 표시합니다.

        NPC의 성격·사건 대화는 이 경로에 들어오지 않습니다. 조회만 하므로 구매,
        장비 사용·회복·의뢰 수락 효과를 실행하지 않으며, 미공개 조건도 읽지 않습니다.
        """
        conditions = self.dialogue_affordances()
        if scope == "services":
            rows = ["**현재 이용할 수 있는 도움 · " + self.current_place()["name"] + "**"]
            rows += ["- " + row["label"] for row in conditions["services"]]
            rows.append("목록에 없는 서비스는 현재 이용할 수 없습니다." if conditions["services"] else
                        "이곳에서 지금 이용할 수 있는 판매·휴식 항목은 없습니다.")
            return "\n\n".join(rows)
        owned = " · ".join(self.content.items[key]["name"] + " " + str(count) + "개"
                            for key, count in self.engine.s.inventory.items() if count > 0)
        if scope == "requirements":
            rows = ["**현재 확인한 장비 조건**", "현재 가방: " + (owned or "없음")]
            rows += [row["label"] + "\n" + row["requirements"] for row in conditions["equipment_checks"]]
            if not conditions["equipment_checks"]:
                rows.append("아직 이 장소에서 확인한 장비 조건이 없습니다. 필요한 물건이 없다는 뜻은 아닙니다. "
                            "이동할 곳을 살펴본 뒤 그 행동의 장비 조건을 확인하세요.")
            return "\n\n".join(rows)
        return ("**현재 상태**\n\n현재 장소: " + self.current_place()["name"]
                + f"\n\nHP {self.engine.hero.hp}/{self.engine.hero.max_hp} · 소지금 " + fmt_money(self.engine.s.gold_cp)
                + "\n\n현재 가방: " + (owned or "없음"))


    def _controller_message(self, text, *, origin, payload=None, event=None):
        """조회/계획도 진단에 남기되 직전 실행 결과를 이번 실행처럼 재사용하지 않습니다."""
        self.messages.append({"role": "assistant", "speaker": "", "kind": "narration", "content": text,
                              "response_origin": origin})
        controller_event = event or {"confirmed": False, "event_id": None, "executed_action_ids": [],
            "state_before": deepcopy(self._current_input_before), "engine_delta": {
                "room_before": self.engine.s.room, "room_after": self.engine.s.room, "executed_action_ids": []}}
        data = {**(payload or {}), "controller_event": controller_event, "npc_name": ""}
        self._record_turn_diagnostics("action", self.messages[-2].get("content", "조회") if len(self.messages) > 1 else "조회",
            data, {"text": text, "response_origin": origin, "model_generated": False, "stage_metrics": []}, time.perf_counter())
        self.last_generation_seconds = 0.0


    def catalogue_rows(self):
        """현재 판매자·현재 상점의 실제 상품/가격/재고만 읽습니다."""
        binding = next((row for row in TRANSACTION_BINDINGS.get("shops", [])
            if row.get("room_id") == self.engine.s.room
            and self._person_present(self.content.cards.get(row.get("seller_card_id"), {}))), None)
        if not binding:
            return []
        return [{"item_id": key, "name": self.content.items[key]["name"],
                 "price_cp": self.content.items[key].get("price_cp"),
                 "stock": self.engine.s.stock.get(key, self.content.items[key].get("stock")),
                 "owned_quantity": self.engine.s.inventory.get(key, 0), "seller_id": binding["seller_card_id"]}
                for key in self.content.shop_order]


    def open_catalogue(self, item_ids=None):
        """필요하다는 말은 구매가 아니라 실제 상품 목록을 여는 요청입니다."""
        rows = self.catalogue_rows()
        if not rows:
            text = "현재 장소에는 이용할 수 있는 판매 목록이 없습니다. 알아낸 지도에서 대장간으로 이동해 확인하세요."
            self._controller_message(text, origin="catalogue_unavailable")
            return []
        binding = next(row for row in TRANSACTION_BINDINGS["shops"] if row["seller_card_id"] == rows[0]["seller_id"])
        action = binding["menu_action_id"]
        if action in {row.id for row in self.choices()}:
            # 목록을 여는 엔진 행동의 결과 화면에 요청한 상품을 함께 전달합니다.
            # 전체 목록을 먼저 쓰고 필터한 목록을 다시 덧붙이지 않습니다.
            previous_filter = getattr(self, "_catalogue_requested_items", None)
            self._catalogue_requested_items = tuple(item_ids or ())
            try:
                self.propose(action, direct=True)
            finally:
                self._catalogue_requested_items = previous_filter
            if binding["menu_card_id"] in self.engine.s.shown:
                return [row for row in rows if not item_ids or row["item_id"] in item_ids]
        if binding["menu_card_id"] not in self.engine.s.shown:
            self._controller_message("판매자에게 먼저 말을 걸어 현재 판매 목록을 확인하세요.", origin="catalogue_unavailable")
            return []
        selected = [row for row in rows if not item_ids or row["item_id"] in item_ids]
        lines = ["**판매 목록 · " + self.current_place()["name"] + "**"]
        for row in selected:
            stock = "제한 없음" if row["stock"] is None else str(row["stock"]) + "개"
            price = fmt_money(row["price_cp"]) if type(row["price_cp"]) is int else "확인되지 않음"
            lines.append(row["name"] + " · " + price + " · 재고 " + stock)
        lines.append("원하는 상품과 수량을 말하거나 구매 행동을 선택하세요. 목록 확인만으로 결제하지 않습니다.")
        self._controller_message("\n\n".join(lines), origin="controller_catalogue", payload={"catalogue": selected})
        return selected


    def purchase_quantity(self, item_id, quantity=1):
        """총금액·재고를 먼저 확인한 뒤 원본 1개 거래를 수량만큼 정확히 실행합니다."""
        if type(quantity) is not int or not 1 <= quantity <= 20:
            raise ValueError("한 번에 구매할 수량은 1~20개로 골라 주세요.")
        rows = self.catalogue_rows()
        binding = next((entry for entry in TRANSACTION_BINDINGS["shops"]
                        if rows and entry["seller_card_id"] == rows[0]["seller_id"]), None)
        if binding and binding["menu_card_id"] not in self.engine.s.shown:
            rows = self.open_catalogue([item_id])
        row = next((row for row in rows if row["item_id"] == item_id), None)
        action_id = "buy:" + item_id
        if not row or type(row["price_cp"]) is not int or action_id not in {choice.id for choice in self.choices()}:
            raise ValueError("현재 이 상품을 구매할 수 없습니다. 판매 목록과 재고를 확인하세요.")
        total = row["price_cp"] * quantity
        if self.engine.s.gold_cp < total:
            raise ValueError("소지금이 부족합니다. 필요한 금액은 " + fmt_money(total) + "입니다.")
        if row["stock"] is not None and row["stock"] < quantity:
            raise ValueError("현재 재고보다 많은 수량입니다.")
        self.cancel_action_plan()
        before_money, before_quantity = self.engine.s.gold_cp, self.engine.s.inventory.get(item_id, 0)
        receipts = []
        self._collecting_purchase_receipts = True
        try:
            for _ in range(quantity):
                self.propose(action_id, direct=True)
                receipts.append(deepcopy(self.last_result))
        finally:
            self._collecting_purchase_receipts = False
        if (self.engine.s.inventory.get(item_id, 0) - before_quantity != quantity
                or before_money - self.engine.s.gold_cp != total):
            raise RuntimeError("실제 거래 결과가 요청한 수량과 다릅니다. 거래 진단을 확인하세요.")
        aggregate = deepcopy(receipts[-1])
        aggregate["event_id"] = "purchase-batch:" + str(receipts[0].get("event_id")) + ":" + str(quantity)
        for key in ("executed_action_ids", "transaction_records", "public_event_records"):
            aggregate[key] = [deepcopy(value) for receipt in receipts for value in receipt.get(key, [])]
        aggregate["state_before"] = deepcopy(receipts[0].get("state_before"))
        aggregate["engine_delta"] = {**aggregate.get("engine_delta", {}),
            "state_before": deepcopy((receipts[0].get("engine_delta") or {}).get("state_before")),
            "executed_action_ids": aggregate["executed_action_ids"],
            "gold_cp_change": -total,
            "inventory_changes": [{"item_id": item_id, "item_name": row["name"], "quantity_change": quantity}]}
        self._controller_message("구매 완료: " + row["name"] + " " + str(quantity) + "개 · 총 " + fmt_money(total),
            origin="controller_quantity_purchase", payload={"purchase": {"item_id": item_id, "quantity": quantity, "total_cp": total}},
            event=aggregate)
        return {"item_id": item_id, "quantity": quantity, "total_cp": total}


    def action_plan_view(self):
        plan = deepcopy(self.action_plan)
        if plan and plan.get("revision") != self.revision and plan.get("status") != "committed":
            plan["status"] = "stale"
        return plan


    def plan_action(self, message, *, preview=False):
        """준비 질문은 조회로 답하고, 실행할 방법이 있을 때만 계획을 보관합니다."""
        plan = build_descent_plan(self, message)
        methods = plan.get("methods", [])
        if methods and not preview:
            plan.update(id="plan:" + token_urlsafe(8), revision=self.revision, status="planning",
                        selected_method_id=None, commit_required=True, changes_state=False)
            self.action_plan = plan
        elif not preview:
            self.action_plan = None
        lines = ["**" + ("하강 방법·준비물" if preview else "행동 준비 · " + plan["goal"]) + "**"]
        if plan.get("blocked_reason"):
            lines.append(plan["blocked_reason"])
        for method in methods:
            requirements = " 또는 ".join(method["requirements"]) or "별도 준비물 조건 없음"
            check = method.get("check") or {}
            risk = " · 판정 DC " + str(check["dc"]) + ", 실패 시 추락 위험" if check.get("dc") else " · 판정 없음"
            lines.append(method["label"] + "\n" + requirements + risk + (" · 준비됨" if method["satisfied"] else " · 조건 미충족"))
        if methods and not preview:
            lines.append("방법을 고른 뒤 실행을 확정하세요.")
        self._controller_message("\n\n".join(lines),
            origin="controller_preparation_info" if preview or not methods else "controller_action_plan",
            payload={"preparation_info": plan} if preview or not methods else {"action_plan": plan})
        return deepcopy(plan) if preview or not methods else self.action_plan_view()


    def select_action_method(self, method_id, revision=None):
        plan = self.action_plan
        if not plan or plan.get("revision") != self.revision or revision is not None and revision != self.revision:
            raise ValueError("이전 상태의 계획입니다. 현재 조건으로 다시 확인하세요.")
        method = next((row for row in plan["methods"] if row["id"] == method_id), None)
        if not method:
            raise ValueError("현재 계획에 없는 방법입니다.")
        plan["selected_method_id"] = method_id
        plan["status"] = "ready" if method["satisfied"] else "planning"
        return self.action_plan_view()


    def cancel_action_plan(self, plan_id=None, revision=None):
        if plan_id is not None and (not self.action_plan or self.action_plan["id"] != plan_id):
            raise ValueError("현재 계획이 아닙니다.")
        if revision is not None and (not self.action_plan or self.action_plan["revision"] != revision):
            raise ValueError("이전 상태의 계획입니다.")
        self.action_plan = None


    def commit_action_plan(self, plan_id, method_id=None, revision=None):
        plan = self.action_plan
        if not plan or plan["id"] != plan_id or plan.get("status") == "committed":
            raise ValueError("현재 실행할 수 있는 계획이 아닙니다.")
        self.select_action_method(method_id or plan.get("selected_method_id"), revision=revision)
        fresh = build_descent_plan(self)
        method = next((row for row in fresh["methods"] if row["id"] == plan["selected_method_id"]), None)
        if not method or not method["satisfied"]:
            raise ValueError("선택한 방법의 현재 조건을 충족하지 않습니다. 준비물과 방법을 다시 확인하세요.")
        plan["status"] = "committed"
        self._committing_action_plan = True
        try:
            for action in method["action_ids"]:
                if action not in {row.id for row in self.choices()} or self.engine.s.pending or self.engine.s.combat:
                    raise ValueError("상황이 바뀌어 실행을 멈췄습니다. 현재 장소와 조건을 확인하세요.")
                self.propose(action, direct=not self._needs_roll(action))
                if self.pending or self.engine.s.pending:
                    break
        finally:
            self._committing_action_plan = False
        return self.action_plan_view()


    def execute_named_plan(self, message, style, method=None):
        plan = self.action_plan_view()
        if not plan or plan.get("status") in {"stale", "committed"}:
            plan = self.plan_action(message)
        if method:
            method_id = method
        elif style == "selected":
            method_id = plan.get("selected_method_id")
        else:
            candidates = [row for row in plan.get("methods", []) if row["satisfied"]
                          and (row["risk"] == "none" if style == "safe" else row["risk"] != "none")]
            method_id = candidates[0]["id"] if len(candidates) == 1 else None
        if not method_id:
            raise ValueError("실행할 방법을 하나로 정하지 못했습니다. 준비 조건과 방법을 확인하고 선택해 주세요.")
        return self.commit_action_plan(plan["id"], method_id, revision=plan["revision"])
