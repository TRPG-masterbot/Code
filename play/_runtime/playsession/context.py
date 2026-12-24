"""대화 맥락: NPC가 아는 의뢰·보고·물품 변경, 대화 상태, 모델 응답 기록."""
from playsession.base import *  # noqa: F401,F403  (상수·도우미·import를 원래 파일과 똑같이 씀)


class ContextMixin:

    def _confirmed_request_grants(self, speaker, request):
        """원본 수락 행동과 실제 지급 delta가 같은 기록만 의뢰의 지급 이력으로 읽습니다."""
        action_id = request.get("source_choice_id") or request.get("request_id")
        definition = self.content.choices.get(action_id, {})
        if (definition.get("interaction") != "accept" or definition.get("target_npc") != speaker
                or action_id not in self.engine.s.done or request.get("status") not in {"accepted", "completed"}):
            return []
        promised = sum(row.get("amount_cp", 0) for row in request.get("on_acceptance", [])
                       if row.get("kind") == "money" and type(row.get("amount_cp")) is int and row["amount_cp"] > 0)
        source_grant = sum(row["gold_cp"] for row in definition.get("effects", [])
                           if type(row.get("gold_cp")) is int and row["gold_cp"] > 0)
        if promised <= 0 or promised != source_grant:
            return []
        result, seen = [], set()
        for turn in self.turn_records:
            event = turn.get("engine") or {}
            delta = event.get("delta") or {}
            amount = delta.get("gold_cp_change")
            if action_id not in event.get("executed_action_ids", []) or type(amount) is not int or amount != source_grant:
                continue
            identity = (action_id, event.get("event_id") or turn.get("turn_id"))
            if identity in seen or identity[1] is None:
                continue
            seen.add(identity)
            result.append({"action_id": action_id, "request_id": request.get("request_id"),
                "turn_id": turn.get("turn_id"), "event_id": event.get("event_id"), "amount_cp": amount,
                "formatted_amount": fmt_money(amount), "issuer": speaker, "recipient": self.engine.hero.name,
                "kind": "acceptance_grant", "source": "recorded_acceptance_delta"})
        return result


    def _confirmed_reports_for(self, speaker):
        """실제로 실행한 보고의 수신자와 원본 효과만 NPC의 최신 지식으로 연결합니다."""
        card = self.npc_cards().get(speaker, {})
        if not card.get("id"):
            return []
        reports = []
        for index, entry in enumerate(self.engine.s.log):
            action_id = entry.get("choice")
            definition = self.content.choices.get(action_id, {})
            if (definition.get("operation") != "report" or definition.get("target_npc") != speaker
                    or entry.get("actor") not in {member.id for member in self.engine.s.party}):
                continue
            # 조건부 분기/AI 대사/다른 사람의 보고는 채굴하지 않습니다.
            texts = [effect["say"] for effect in definition.get("effects", [])
                     if isinstance(effect, dict) and isinstance(effect.get("say"), str)]
            if not texts:
                continue
            reports.append({"report_id": "report:" + str(index) + ":" + action_id,
                "confirmed": True, "source_log_index": index, "source_action_id": action_id,
                "recipient_speaker_id": card["id"], "topic": definition.get("report_topic", "world_report"),
                "public_text": "\n".join(texts), "facts": deepcopy(definition.get("report_facts", {}))})
        return reports


    def _completed_room_item_changes(self):
        """현재 방에서 완료한 물품 변경만 작은 읽기 자료로 복사합니다."""
        room = self.engine.s.room
        events = []
        available = None
        for turn in reversed(self.turn_records):
            if (not isinstance(turn, dict) or turn.get("kind") != "action"
                    or turn.get("status") != "completed"):
                continue
            event = turn.get("engine") or {}
            delta = event.get("delta") if isinstance(event, dict) else None
            if (not isinstance(delta, dict) or not isinstance(event.get("event_id"), str) or not event["event_id"]
                    or delta.get("room_before") != room or delta.get("room_after") != room):
                continue
            identifiers = event.get("executed_action_ids") or delta.get("executed_action_ids") or []
            if (not isinstance(identifiers, list) or not identifiers
                    or any(not isinstance(value, str) or not value for value in identifiers)):
                continue
            changes = []
            rows = delta.get("inventory_changes")
            for row in rows if isinstance(rows, list) else []:
                if not isinstance(row, dict):
                    continue
                identifier = row.get("item_id")
                quantity = row.get("quantity_change")
                current = self.engine.s.inventory.get(identifier, 0) if isinstance(identifier, str) else None
                if (not identifier or type(quantity) is not int or quantity == 0
                        or type(current) is not int or current < 0):
                    continue
                item = self.content.items.get(identifier)
                changes.append({"item_id": identifier,
                                "item_name": item.get("name") if isinstance(item, dict) and isinstance(item.get("name"), str) else None,
                                "quantity_change": quantity, "current_quantity": current})
            if not changes:
                continue
            if available is None:
                available = {row.id: row.label for row in self.choices()}
            actions = []
            for identifier in identifiers:
                definition = self.content.choices.get(identifier)
                purchase = (identifier.startswith("buy:") and identifier[4:] in self.content.items
                            and identifier[4:] in self.content.shop_order)
                once = bool(definition.get("once")) if isinstance(definition, dict) else False if purchase else None
                actions.append({"action_id": identifier,
                    "label": definition.get("label") if isinstance(definition, dict) else available.get(identifier),
                    "once": once,
                    "completed_once": identifier in self.engine.s.done if once is True else False if once is False else None,
                    "repeatable": not once if once is not None else None,
                    "currently_available": identifier in available})
            events.append({"event_id": event["event_id"],
                "source_actions": actions,
                "item_changes": changes})
            if len(events) == 4:
                break
        return {"room_id": room, "authority": "completed_engine_inventory_delta",
                "scope": "recent_up_to_four_item_change_actions_not_complete_history",
                "events": list(reversed(events))}


    def _conversation_context_fields(self, speaker):
        """자유 대화에도 화자와 본인 의뢰는 유지하고, 미표시 지식은 현재 화자에게만 전달합니다."""
        card = self.npc_cards().get(speaker, {})
        profile = card.get("dialogue") or {}
        contacts = []
        if card.get("id"):
            for identifier, receipt in self.engine.s.vars.get("campaign_introductions", {}).items():
                target = self.content.cards.get(identifier, {})
                if (not target or not isinstance(receipt, dict) or receipt.get("origin") != "controller_disclosure"
                        or receipt.get("silent") or receipt.get("source_npc_id") != card["id"] or receipt.get("target_npc_id") != identifier
                        or not self._introduced(identifier)):
                    continue
                place = self._person_place(target)
                contacts.append({"speaker_id": identifier, "name": npc_name(target), "room_id": place,
                    "room_name": MARKET_SPACES[place]["name"] if place in MARKET_SPACES else self.content.room_name(place),
                    "introduction_text": INTRODUCTION_CONTENT.get(identifier, ""),
                    "source_message_index": receipt.get("message_index")})
        owned = [row for row in self.disclosure_obligations if row.get("speaker_id") == card.get("id")]
        pending = [deepcopy(row) for row in owned if row.get("status") == "pending"]
        pending += [deepcopy(row) for row in owned if row.get("status") == "displayed"][-2:]
        requests, confirmed_grants = [], []
        for original in self.request_view():
            if original.get("issuer", {}).get("name") != speaker:
                continue
            request = deepcopy(original)
            grants = self._confirmed_request_grants(speaker, request)
            request["confirmed_grants"] = grants
            request["grant_history_status"] = "verified" if grants else "unverified"
            requests.append(request)
            confirmed_grants.extend(grants)
        speaker_profile = {"speaker_id": card.get("id"), "name": speaker,
                    "public_text": self._presentation_text(card.get("player_text", "")),
                    "role": profile.get("appearance"), "voice": profile.get("style"),
                    "disposition": profile.get("disposition"), "knowledge": deepcopy(profile.get("knowledge", {})),
                    "known_contacts": contacts}
        arrival = chapter_arrived_npcs(self.engine).get(card.get("id"))
        if arrival:
            # 뒤따라온 뒤에는 마을 첫 만남 카드 대신 합류 카드가 현재 모습과 태도를 정합니다.
            joined = self.content.cards.get(arrival, {})
            speaker_profile["public_text"] = self._presentation_text(joined.get("player_text", ""))
            speaker_profile["limitations"] = [
                "마을 의뢰와 모른다는 프로필 설명은 초기 상태다. 현재 장면에서 이 화자가 실제 참여한 확정 사건과 "
                "본인에게 확인된 보고가 명시한 범위만 우선한다. 의뢰 수락·지급·가족의 생사는 추정하지 않고 실제 기록을 따른다.",
                "지금 장면의 태도: " + (joined.get("gm_only_text") or joined.get("text", ""))]
        return {"speaker_profile": speaker_profile,
                "quest_context": {"issued_requests": requests, "confirmed_grants": confirmed_grants,
                    "confirmed_reports": self._confirmed_reports_for(speaker),
                    "interaction": self.interaction_context(speaker), "completion_authority": "engine",
                    "confirmed_item_handovers": [deepcopy(row) for row in (self.last_result or {}).get("item_handovers", [])
                                                if row.get("source_npc") == speaker]},
                "disclosure_obligations": pending, "world_policy": deepcopy(WORLD_PRESENTATION_POLICY),
                "completed_room_item_changes": self._completed_room_item_changes()}


    def _acknowledge_displayed_disclosures(self, result, blocks, message_start):
        """등록된 의무의 실제 표시 본문을 확인한 뒤에만 원장의 표시 상태를 바꿉니다."""
        by_id = {row["id"]: row for row in self.disclosure_obligations}
        for displayed in result.get("displayed_disclosures", []):
            if not isinstance(displayed, dict):
                continue
            obligation = by_id.get(displayed.get("id"))
            text = displayed.get("text")
            if (not obligation or obligation.get("status") != "pending" or not isinstance(text, str) or not text.strip()
                    or displayed.get("source_card_id") not in (None, obligation["source_card_id"])):
                continue
            index = next((index for index in range(message_start, len(self.messages))
                          if text in self.messages[index].get("content", "")), None)
            if index is None:
                continue
            obligation.update(status="displayed", display_message_index=index, displayed_text=text, semantic_verified=False)
            self.disclosure_state[obligation["id"]] = {"status": "displayed", "message_index": index,
                "source_card_id": obligation["source_card_id"], "semantic_verified": False}


    def discovery_view(self):
        """발견한 장소·인물·현재 행동을 화면과 모델이 같은 기준으로 읽습니다."""
        routes = self.map_locations()
        people = [{"name": row["name"], "card_id": row["card_id"], "here": place["current"],
                   "room_id": place["id"], "room_name": place["name"], "can_meet": row["can_meet"]}
                  for place in routes for row in place["npcs"]
                  if row["card_id"] in self._known_npcs()]
        clues = []
        for identifier in self.engine.player_known_cards(self.engine.hero.id):
            card = self.content.cards.get(identifier, {})
            if card.get("kind") in {"clue", "fact", "rumor"} and isinstance(card.get("player_text"), str):
                title = card.get("title") or card["player_text"].split("\n", 1)[0]
                clues.append({"id": identifier, "title": self._presentation_text(title[:100])})
        return {"current_room": self.current_place(),
                "people": people, "routes": routes,
                "actions": [{"id": row.id, "label": row.label, "check": row.check_text,
                             "requires": bool(self.content.choices.get(row.id, {}).get("requires"))}
                            for row in self.choices() if not row.id.startswith("npc:attack:")],
                "objective": self.progression_context(), "requests": self.request_view(), "clues": clues}


    def allowed_speakers(self):
        """현재 현장에서 공개되고 대화 가능한 원본 인물 ID만 허용합니다."""
        arrived = chapter_arrived_npcs(self.engine)
        return [{"speaker_id": card["id"], "name": name} for name, card in self.npc_cards().items()
                if self._person_present(card) and (card["id"] in self.engine.s.shown or card["id"] in arrived)
                and self._story_person_allowed(card)
                and self.engine.eligible(card["id"]) and self.engine.npc_can_talk(card["id"])]


    def dialogue_state(self, speaker="", input_kind=None):
        """실제 발화 기록으로 대화 단계를 구분합니다. 인물 설정은 입력 자료가 제공합니다."""
        card = self.npc_cards().get(speaker, {})
        player = {"kind": "player", "id": self.engine.hero.id, "name": self.engine.hero.name}
        spoken = bool(card) and any(row.get("role") == "assistant" and row.get("kind") != "narration"
            and (row.get("speaker_id") == card["id"] or row.get("speaker") == speaker)
            and isinstance(row.get("content"), str) and row["content"].strip() for row in self.messages)
        # 합류 카드로 뒤따라온 인물은 이미 일행과 아는 사이라 첫 만남으로 다루지 않습니다.
        spoken = spoken or (bool(card) and card["id"] in chapter_arrived_npcs(self.engine))
        phase = ("first_contact" if card and not spoken else
                 "action_result" if input_kind == "action" else "continue")
        return {"current_speaker": {"kind": "npc" if card else "gm", "speaker_id": card.get("id"), "name": speaker},
                "listener": player, "performer": deepcopy(player),
                "phase": phase,
                "performer_scope": "player_input_only",
                "last_input_kind": input_kind or self.last_input_kind,
                "last_confirmed_event_id": (self.last_result or {}).get("event_id"),
                "completed_item_events": [{key: deepcopy(transfer[key]) for key in
                    ("item_id", "quantity", "from", "to") if key in transfer}
                    for receipt in (self.last_result or {}).get("transaction_records", [])
                    if receipt.get("confirmed") is True for transfer in receipt.get("transfers", [])
                    if transfer.get("transfer_completed") is True]}


    def interaction_context(self, speaker):
        """공개된 현재 요청과 조건부 전달의 역할을 엔진 선언에서 읽습니다.

        새 인물 설정이나 RAG 근거를 만들지 않습니다. 실행 가능한 현재 요청 또는
        이미 수락한 요청만 다루고, 숨은 효과·후반 설명은 내보내지 않습니다.
        전달 예정과 전달 완료는 다릅니다. 완료는 현재 확정 영수증이 있을 때만 표시합니다.
        """
        card = self.npc_cards().get(speaker, {})
        if (not card or card.get("id") not in self.engine.s.shown
                or not self._person_present(card)):
            return {"requests": []}
        available = {row.id for row in self.engine.available_choices()}
        giver = {"kind": "npc", "speaker_id": card["id"], "name": speaker}
        recipient = {"kind": "player"}
        receipts = (self.last_result or {}).get("item_handovers", [])
        requests = []
        for identifier, parent in self.content.choices.items():
            accepted = identifier in self.engine.s.done
            if (parent.get("interaction") != "accept" or parent.get("target_npc") != speaker
                    or parent.get("room") != self.engine.s.room
                    or not (identifier in available or accepted)
                    or not accepted and identifier not in self.engine.s.vars.get("request_disclosures", {})):
                continue
            transfers = []
            for child_id in parent.get("auto_followups", [])[:4]:
                child = self.content.choices.get(child_id, {})
                declared = child.get("item_handover") or {}
                if (child.get("interaction") != "handover" or child.get("target_npc") != speaker
                        or child.get("room") != self.engine.s.room or child.get("once") is not True
                        or "check" in child or declared.get("source_card_id") != card["id"]):
                    continue
                item_id = declared.get("item_id")
                if item_id not in self.content.items:
                    continue
                gives = [effect for effect in child.get("effects", []) if effect.get("give") == item_id]
                quantity = gives[0].get("n", 1) if len(gives) == 1 else None
                if type(quantity) is not int or quantity < 1:
                    continue
                receipt = next((row for row in receipts if isinstance(row, dict) and row.get("confirmed") is True
                    and row.get("action_id") == child_id and row.get("item_id") == item_id), None)
                transfer = {"action_id": child_id, "relation": "conditional_handover_to_player",
                    "item_id": item_id, "item_name": self.content.items[item_id].get("name", item_id),
                    "expected_giver": deepcopy(giver), "recipient": deepcopy(recipient),
                    "planned_quantity": quantity, "player_current_quantity": self.engine.s.inventory.get(item_id, 0),
                    "status": "confirmed_completed" if receipt else
                        "current_receipt_unavailable" if accepted else "planned_after_acceptance",
                    "requires_engine_conditions": True}
                if receipt is not None:
                    transfer["confirmed_receipt"] = deepcopy(receipt)
                transfers.append(transfer)
            requests.append({"request_id": identifier, "request_issuer": deepcopy(giver),
                "request_acceptor": deepcopy(recipient), "purpose": parent.get("purpose"),
                "status": "accepted" if accepted else "offered", "conditional_transfers": transfers})
        return {"origin": "public_engine_interaction_declarations", "requests": requests}


    def _append_model_response(self, result, default_npc=""):
        """모델 블록의 ID를 서버 원본으로 다시 확인하고 화자별 메시지를 기록합니다."""
        current_stage("validation", detail="표시할 문장과 화자 확인", npc_name=default_npc)
        phase = self.dialogue_state(default_npc).get("phase")
        allowed = {row["speaker_id"]: row["name"] for row in self.allowed_speakers()}
        blocks = result.get("blocks")
        if blocks is None:
            card = self.npc_cards().get(default_npc, {})
            blocks = [{"kind": "speech" if card else "narration", "speaker_id": card.get("id"),
                       "text": result.get("text", "")}]
        if not isinstance(blocks, list) or not blocks:
            raise ValueError("표시할 대화 블록이 없습니다.")
        checked = []
        for block in blocks:
            if not isinstance(block, dict) or not isinstance(block.get("text"), str) or not block["text"].strip():
                raise ValueError("대화 블록의 본문을 확인할 수 없습니다.")
            kind, identifier = block.get("kind"), block.get("speaker_id")
            if kind == "narration" and identifier in (None, ""):
                identifier, name = None, ""
            elif kind == "speech" and identifier in allowed:
                name = allowed[identifier]
            else:
                raise ValueError("현재 장면에서 허용되지 않은 화자입니다.")
            checked.append({"kind": kind, "speaker_id": identifier, "speaker": name, "text": block["text"].strip()})
        current_stage("render", detail="확인된 대화 블록 반영", block_count=len(checked))
        message_start = len(self.messages)
        for block in checked:
            self.messages.append({"role": "assistant", "content": block["text"],
                                  **{key: block[key] for key in ("kind", "speaker_id", "speaker")}})
        self._acknowledge_displayed_disclosures(result, checked, message_start)
        counts = (phase != "first_contact" and not str(result.get("response_origin", "")).startswith("prepared_opening")
                  and result.get("response_origin") != "neutral_conversation_recovery")
        result["conversation_milestone"] = counts
        completed = self._campaign_dialogues()
        for block in checked:
            if (counts and block["kind"] == "speech" and block["speaker_id"] in CONVERSATION_MILESTONES
                    and self._can_address(self.content.cards[block["speaker_id"]])):
                completed.add(block["speaker_id"])
        self.engine.s.vars["campaign_dialogues"] = sorted(completed)
        # 할빅의 '설명 끝남'은 부탁 공개·의뢰 수락 같은 엔진 확정 행동으로만 기록합니다.
        # 자유 대화의 정보 답변(공격·돈 요구 등 엉뚱한 턴 포함)으로는 시설 안내를 붙이지 않습니다.
        if counts:
            self._publish_next_introduction(default_npc)
        self._update_discovery()
        return checked
