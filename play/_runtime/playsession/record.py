"""엔진 사건 기록과 확정 결과 표시 자료 만들기."""
from playsession.base import *  # noqa: F401,F403  (상수·도우미·import를 원래 파일과 똑같이 씀)


class RecordMixin:

    def _story_say_texts(self):
        """장면 효과에 선언된 문장만 구분해 주사위·함정의 계산 안내와 나눕니다."""
        if not hasattr(self, "_declared_story_says"):
            declared = set()

            def collect(value):
                if isinstance(value, dict):
                    for field in ("say", "end_scene"):
                        if isinstance(value.get(field), str):
                            declared.add(value[field])
                    for child in value.values():
                        collect(child)
                elif isinstance(value, list):
                    for child in value:
                        collect(child)

            collect(self.content.scenes)
            collect(self.content.effect_sets)
            self._declared_story_says = declared
        return self._declared_story_says


    def _record(self, events, transaction_record=None, choice_id=None, player_input="", engine_delta=None,
                opening_scene=False, before_state=None):
        """엔진 사건과 공개 지식을 기록한 뒤 이야기 표현만 출력 모델에 맡깁니다.

        새 게임의 도입은 장면 정의를 표시합니다. 공개된 원본 카드·장면 문장은
        감사 기록과 참고 자료에 남깁니다. 출력 모델이 실패하면 실제 공개된 부분만
        보존합니다. 수치·주사위·거래·함정의 계산 안내는 확정 결과로 표시합니다.
        """
        started, message_start = time.perf_counter(), len(self.messages)
        self.cancel_recommendations()
        events = list(events)
        if getattr(self.content, "campaign_chapter_source", None) == "scenario_rag_preview":
            self.engine._campaign_sync_people()
        self._update_discovery(choice_id)
        movement_scene = any(event.kind == "move" for event in events)
        quiet_transit = self._travel_transit and movement_scene and not any(
            event.kind in {"check", "damage", "trap", "combat", "end"} for event in events)
        opening_text = ""
        if opening_scene and movement_scene:
            room = self.content.rooms[self.engine.s.room]
            intro = room.get("opening_narration")
            if isinstance(intro, str) and intro.strip():
                # 시작 도입은 재방문·일반 대화와 분리해 원문 순서대로 한 번 표시합니다.
                opening_text = intro
                arrival = room.get("arrival_hook")
                if isinstance(arrival, str) and arrival.strip():
                    opening_text += "\n\n" + arrival
                else:
                    # 먼저 다가오는 인물이 없으면, 이곳에 있는 인물의 등장 문장을 도입 뒤에 붙인다 ('여인이 서 있다')
                    people = [person["presence"] for person in self.scene_context()["people"] if person["presence"]]
                    if people:
                        opening_text += "\n\n" + "\n\n".join(people)
        opening_inserted = False
        if movement_scene and not self.engine.s.combat and not quiet_transit:
            room = self.content.rooms[self.engine.s.room]
            key = "arrival_hook:" + self.engine.s.room
            parts = []
            arrival_hook = ""
            introduced = set()
            if room.get("arrival_hook") and key not in self.engine.s.once_done:
                self.engine.s.once_done.add(key)
                parts.append(room["arrival_hook"])
                arrival_hook = room["arrival_hook"]
                if room.get("auto_meet"):
                    introduced.add(room["auto_meet"])
            opportunities = self.scene_opportunities(exclude_card_ids=introduced)
            if opportunities:
                parts.append(opportunities)
            if parts:
                events.append(Event("scene_cue", "\n\n".join(parts), {"arrival_hook": arrival_hook}))
        public, public_records, narratives = [], [], []
        for event in events:
            card_id = event.data.get("id") if event.kind == "card" else None
            card = self.content.cards.get(card_id, {}) if card_id else {}
            text = event.text
            if npc_name(card):
                self.npc = npc_name(card)
                self.scene_focus_explicit = False
            story = (event.kind in {"card", "scene_cue", "interaction"}
                     or event.kind in {"say", "end"} and event.text in self._story_say_texts())
            if opening_text and story:
                # 최초 배경은 위 도입으로 표시하고, 공개 사건·감사 기록은 그대로 남깁니다.
                pass
            elif story and not quiet_transit:
                reference = {"kind": event.kind,
                             "source_id": choice_id or "", "knowledge_only": event.kind == "card"}
                if card_id:
                    reference.update(source_card_id=card_id,
                                     known_by=deepcopy(event.data.get("known_by", [])),
                                     public_text=self._public_card_event_text(event))
                else:
                    reference["text"] = event.text
                narratives.append(reference)
            elif event.kind != "flag" and not quiet_transit and not getattr(self, "_collecting_purchase_receipts", False):
                self.messages.append({"role": "assistant", "content": text,
                                      "speaker": "", **({"response_origin": "confirmed_authored_say"}
                                                        if event.kind == "say" else {})})
                if event.kind == "move" and opening_text and not opening_inserted:
                    self.messages.append({"role": "assistant", "content": opening_text, "speaker": ""})
                    opening_inserted = True
            self.audit.append({"kind": event.kind, "text": text, "data": deepcopy(event.data)})
            if event.kind not in {"flag", "card"}:
                public.append(event.text)
                public_records.append({"kind": event.kind, "text": event.text, "data": deepcopy(event.data)})
        self.revision += 1
        if self.npc and (not self._person_present(self.npc_cards()[self.npc])
                         or not self.engine.npc_can_talk(self.npc_cards()[self.npc]["id"])):
            self.npc = ""
        if events:
            witness = self.npc if (self.npc and self.npc_cards()[self.npc]["room"] == self.engine.s.room
                and self.engine.npc_can_talk(self.npc_cards()[self.npc]["id"])) else ""
            self.last_result = {"confirmed": True, "event_id": f"game:{self.revision}",
                "state_before": deepcopy(before_state or (engine_delta or {}).get("state_before")),
                "public_events": public, "public_event_records": public_records,
                "state_after": self.rag_state(), "witness_npc": witness}
            self.last_result["revealed_card_ids"] = [event.data["id"] for event in events
                if event.kind == "card" and event.data.get("id") in self.content.cards]
            if engine_delta is not None:
                self.last_result["engine_delta"] = deepcopy(engine_delta)
            records = (transaction_record if isinstance(transaction_record, list) else
                       [transaction_record] if transaction_record is not None else [])
            if records:
                self.last_result["transaction_records"] = deepcopy(records)
                parties = {name for record in records for name in record.get("knowledge_npcs", [])}
                self.last_result["witness_npc"] = next(iter(parties)) if len(parties) == 1 else ""
            self.last_result["executed_action_ids"] = list((engine_delta or {}).get(
                "executed_action_ids", [choice_id] if choice_id else []))
            self.last_result["item_handovers"] = [deepcopy(record["item_handover"])
                for record in records if record.get("confirmed") is True and record.get("item_handover")]
            reply_ids = set()
            if not movement_scene:
                reply_ids.update(identifier for identifier in self.last_result["revealed_card_ids"]
                                 if npc_name(self.content.cards[identifier]))
                target = self.content.choices.get(choice_id, {}).get("target_npc")
                if target in self.npc_cards():
                    reply_ids.add(self.npc_cards()[target]["id"])
                owner = self._action_respondent(choice_id)
                if owner:
                    reply_ids.add(owner["id"])
                if isinstance(choice_id, str) and choice_id.startswith("talk:"):
                    reply_ids.add(choice_id[5:])
                for record in records:
                    reply_ids.update(self.npc_cards()[name]["id"] for name in record.get("knowledge_npcs", [])
                                     if name in self.npc_cards())
            self.last_result["reply_speakers"] = [{"speaker_id": identifier, "name": npc_name(self.content.cards[identifier])}
                for identifier in sorted(reply_ids) if identifier in self.content.cards
                and self._can_address(self.content.cards[identifier])]
        # 검증된 구매·숙박도 실제 상호작용입니다. 인사만 듣고 건너뛰는 경우와
        # 구분하며, 완료 안내를 표시한 뒤에만 바로 다음 대상을 공개합니다.
        completion = self._confirmed_result_display(choice_id)
        if not completion and not movement_scene:
            self._register_disclosure_obligations(events, choice_id)
        if completion and completion["sources"]:
            actor = self.npc_cards().get(completion["speaker"], {})
            if actor.get("id") in CONVERSATION_MILESTONES:
                completed = self._campaign_dialogues() | {actor["id"]}
                self.engine.s.vars["campaign_dialogues"] = sorted(completed)
        # 이번 호출의 자료만 사용하며 다음 행동으로 표시 대기를 넘기지 않습니다.
        if narratives or completion:
            action = player_input or self.content.choices.get(choice_id, {}).get("label") or "현재 장소를 확인한다"
            rendered = self._render_action_result(narratives, action, choice_id, movement_scene=movement_scene)
            record_displayed_choice_observations(self.engine, public_records, choice_id=choice_id,
                                                messages=self.messages, message_start=message_start)
            self._publish_preparation_thought(choice_id, movement_scene)
            return rendered
        if events and (choice_id or player_input):
            record_displayed_choice_observations(self.engine, public_records, choice_id=choice_id,
                                                messages=self.messages, message_start=message_start)
            shown = "\n\n".join(row["content"] for row in self.messages[message_start:])
            self._record_turn_diagnostics("action", player_input, {"npc_name": ""},
                {"text": shown, "model_generated": False}, started)
        return {"generated": False, "error": None, "narrative_count": 0}


    def _publish_preparation_thought(self, choice_id, movement_scene=False):
        """실제 우물 관찰과 현재 가방을 근거로 준비 생각을 한 번 표시합니다.

        장비를 사거나 지급하지 않습니다. 필요한 물품이 바뀌면 다시 안내하며,
        이동 중간 경유지·미완료 조사·대화만으로 새로운 장소를 공개하지 않습니다.
        """
        definition = self.content.choices.get(choice_id, {})
        inspected = definition.get("operation") == "inspect"
        if not inspected and not movement_scene:
            return
        hint = well_preparation_hint(self, choice_id if inspected else None)
        if not hint:
            return
        fingerprint = hashlib.sha256(hint["text"].encode("utf-8")).hexdigest()
        previous = self.engine.s.vars.get("preparation_advice_last", {})
        if previous.get("fingerprint") == fingerprint:
            return
        text = "**" + self.engine.hero.name + "의 생각**\n\n" + hint["text"]
        index = len(self.messages)
        self.messages.append({"role": "assistant", "speaker": "", "kind": "narration",
            "content": text, "response_origin": "player_preparation_thought"})
        record = {"fingerprint": fingerprint, "message_index": index,
            "source_action_id": hint["source_action_id"], "event_id": (self.last_result or {}).get("event_id")}
        self.engine.s.vars["preparation_advice_last"] = record
        self.audit.append({"kind": "preparation_thought", "text": text,
                           "data": {**deepcopy(record), "preparation": deepcopy(hint)}})
        self.debug["탐사 준비 안내"] = deepcopy(hint)
        if inspected and hint.get("suggested_locations"):
            # 관찰한 준비 필요와 실제 상점 자료가 일치할 때만 장소를 알립니다.
            self._publish_observed_introduction(choice_id)


    def _confirmed_result_display(self, choice_id):
        """이번 엔진 로그·차이·영수증이 맞는 중요한 완료만 표시 자료로 만듭니다."""
        event = self.last_result or {}
        executed = event.get("executed_action_ids", [])
        delta = event.get("engine_delta") or {}
        if (event.get("confirmed") is not True or not choice_id or choice_id not in executed
                or delta.get("executed_action_ids") != executed or self.engine.s.pending
                or delta.get("room_before") != self.engine.s.room or delta.get("room_after") != self.engine.s.room):
            return None
        tail = self.engine.s.log[-len(executed):] if executed else []
        if ([row.get("choice") for row in tail] != executed
                or any(row.get("actor") not in (None, self.engine.hero.id) for row in tail)):
            return None
        definition = self.content.choices.get(choice_id, {})
        owner = self.npc_cards().get(definition.get("target_npc"), {})
        accepted = (definition.get("interaction") == "accept" and "check" not in definition
                    and choice_id in self.engine.s.done and owner and self._can_address(owner))
        lines, sources = [], []
        speaker = npc_name(owner) if accepted else ""
        if accepted:
            quest = self._request_quest(definition)
            lines.extend(["의뢰 수락: " + (quest.get("title") or definition["label"]),
                          "부탁한 사람: " + speaker + " · 수행할 사람: " + self.engine.hero.name])
            purpose = quest.get("summary") or definition.get("purpose")
            if purpose:
                lines.append("목표: " + purpose)
            grants = sum(row.get("gold_cp", 0) for row in definition.get("effects", [])
                         if type(row.get("gold_cp")) is int and row["gold_cp"] > 0)
            if grants and delta.get("gold_cp_change") == grants:
                lines.append("지급 완료: " + speaker + " → " + self.engine.hero.name + " · " + fmt_money(grants))
            sources.append({"kind": "confirmed_acceptance", "action_id": choice_id,
                            "issuer_id": owner["id"], "performer_id": self.engine.hero.id})
        service_owner = self._action_respondent(choice_id)
        rests = [effect["long_rest"] for effect in definition.get("effects", []) if isinstance(effect.get("long_rest"), dict)]
        rest_completed = any(row.get("kind") == "rest" for row in event.get("public_event_records", []))
        if (len(rests) == 1 and rest_completed and service_owner and self._can_address(service_owner)
                and self.engine.s.vars.get("last_long_rest_end") == self.engine.s.minutes):
            rate = rests[0].get("cost_cp_per_person")
            cost = rate * sum("dead" not in member.conditions for member in self.engine.s.party) if type(rate) is int else None
            if cost is not None and delta.get("gold_cp_change") == -cost:
                speaker = npc_name(service_owner)
                lines.extend(["서비스 이용 완료: " + definition["label"],
                              "제공한 사람: " + speaker + " · 이용한 사람: " + self.engine.hero.name,
                              "결제 완료: " + self.engine.hero.name + " → " + speaker + " · " + fmt_money(cost)])
                sources.append({"kind": "confirmed_service", "action_id": choice_id,
                                "provider_id": service_owner["id"], "paid_cp": cost})
        changes = {row["item_id"]: row.get("quantity_change") for row in delta.get("inventory_changes", [])}
        for receipt in event.get("transaction_records", []):
            index = receipt.get("source_log_index")
            action = receipt.get("action_id")
            if (receipt.get("confirmed") is not True or action not in executed or type(index) is not int
                    or not 0 <= index < len(self.engine.s.log) or self.engine.s.log[index].get("choice") != action
                    or self.engine.s.log[index].get("actor") not in (None, self.engine.hero.id)):
                continue
            verified = []
            for transfer in receipt.get("transfers", []):
                giver, receiver = transfer.get("from", {}), transfer.get("to", {})
                giver_card = self.content.cards.get(giver.get("card_id"), {})
                item, quantity = transfer.get("item_id"), transfer.get("quantity")
                if (transfer.get("transfer_completed") is not True or receiver.get("kind") != "player"
                        or receiver.get("id") != self.engine.hero.id or type(quantity) is not int or quantity <= 0
                        or changes.get(item) != quantity or self.engine.s.inventory.get(item, 0) != transfer.get("player_quantity")
                        or not giver_card or npc_name(giver_card) != giver.get("name") or not self._can_address(giver_card)):
                    continue
                verified.append(transfer)
                lines.append("물품 전달 완료: " + giver["name"] + " → " + self.engine.hero.name
                             + " · " + self.content.items.get(item, {}).get("name", item) + " " + str(quantity) + "개")
                speaker = speaker or giver["name"]
            if not verified:
                continue
            for payment in receipt.get("payments", []):
                amount = payment.get("gold_cp")
                if (payment.get("payment_completed") is True and type(amount) is int
                        and amount == delta.get("gold_cp_change") and payment.get("from", {}).get("id") == self.engine.hero.id):
                    lines.append("결제 완료: " + self.engine.hero.name + " → "
                                 + payment.get("to", {}).get("name", "거래 상대") + " · " + fmt_money(abs(amount)))
            handover = receipt.get("item_handover") or {}
            if (handover.get("confirmed") is True and handover.get("action_id") == action
                    and handover.get("item_id") in {row["item_id"] for row in verified}
                    and isinstance(handover.get("explanation"), str)):
                lines.append("물품 참고 정보: " + handover["explanation"])
            sources.append(deepcopy(receipt))
        summary = [line for line in lines if line.startswith(("의뢰 수락:", "물품 전달 완료:", "지급 완료:", "결제 완료:", "서비스 이용 완료:"))]
        text = ("의뢰 수락됨: " + (self._request_quest(definition).get("title") or definition["label"])) if accepted else "**실행 완료**\n\n" + "\n".join(summary)
        if accepted:
            # 수락과 함께 실행된 행동(물건 건네기 등)의 데이터 서술을 영수증 아래에 같이 보여 줍니다.
            says = [row["text"] for row in event.get("public_event_records", [])
                    if row.get("kind") == "say" and isinstance(row.get("text"), str)]
            text = "\n\n".join([text] + says)
        return {"text": text, "details": lines,
                "speaker": speaker, "sources": sources} if lines else None
