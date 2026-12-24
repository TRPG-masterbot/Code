"""자유 입력의 종류를 고르고, 행동이면 실제 행동 ID로 잇는다."""
from playsession.base import *  # noqa: F401,F403  (상수·도우미·import를 원래 파일과 똑같이 씀)


class RoutingMixin:

    def route_message(self, message, input_kind=None):
        """자료·행동 목록 없이 말의 종류를 고르고, 행동일 때만 실제 ID를 연결합니다."""
        started = time.perf_counter()
        current_stage("routing", detail="입력 종류와 실행 경로 확인", player_input=message,
                      input_kind=input_kind, npc_name=self.npc)
        self.turn_needs_information = self.turn_needs_state = False
        reason = nonexecution_reason(message)
        shopping = shopping_intent(self, message)
        commit_style = plan_commit_style(message, self.action_plan_view())
        request_imperative = imperative_action_request(message)
        action_input = input_kind == "action" or request_imperative
        common = {"state_topics": [], "model_calls": 0, "classification_calls": 0, "mapper_calls": 0,
                  "classification_seconds": 0.0, "mapper_seconds": 0.0, "seconds": 0.0}
        if shopping and shopping["kind"] in {"catalogue", "purchase", "clarify"}:
            route = {"catalogue": "CATALOGUE", "purchase": "PURCHASE", "clarify": "CLARIFY"}[shopping["kind"]]
            self.turn_intent = "ask" if route == "CATALOGUE" else "action"
            return route, {**common, "route": route, "kind": "action" if route == "PURCHASE" else "knowledge",
                "intent": self.turn_intent, "shopping": shopping, "nonexecution_reason": reason,
                "blocked_action": {"id": "purchase", "blocked_reason": shopping["reason"]} if shopping.get("reason") else None}
        descent = descent_intent(message)
        if descent:
            metadata = {**common, "descent_intent": descent,
                        "nonexecution_reason": None if descent["kind"] == "execute" else descent["reason"]}
            if descent["kind"] == "information":
                self.turn_intent, self.turn_needs_information = "ask", True
                return "PREPARATION_INFO", {**metadata, "route": "PREPARATION_INFO", "kind": "knowledge",
                    "intent": "ask", "needs_information": True, "fact_scope": "requirements"}
            if descent["kind"] == "decline":
                self.turn_intent = "decline"
                return "CLARIFY", {**metadata, "route": "CLARIFY", "kind": "action", "intent": "decline",
                    "blocked_action": {"id": "descent", "blocked_reason": descent["reason"]}}
            if descent["kind"] in {"plan", "clarify"}:
                self.turn_intent = "plan"
                return "PLAN", {**metadata, "route": "PLAN", "kind": "plan", "intent": "plan"}
            if descent["kind"] == "execute":
                method = descend(self, message) if descent["style"] == "safe" else None
                self.turn_intent = "action"
                return "COMMIT_PLAN", {**metadata, "route": "COMMIT_PLAN", "kind": "action", "intent": "action",
                    "plan_style": "named" if method else descent["style"], "method_id": method}
        if commit_style:
            return "COMMIT_PLAN", {**common, "route": "COMMIT_PLAN", "kind": "action", "intent": "action", "plan_style": commit_style}
        if descent_request(message) and reason not in {"decline", "quoted_command"}:
            method = None if reason else descend(self, message)
            if method:
                # 장비를 말하고 내려가겠다고 하면, 그 장비로 준비된 방법을 바로 실행합니다.
                return "COMMIT_PLAN", {**common, "route": "COMMIT_PLAN", "kind": "action", "intent": "action",
                                       "plan_style": "named", "method_id": method}
            if reason:
                self.turn_intent, self.turn_needs_information = "ask", True
                return "PREPARATION_INFO", {**common, "route": "PREPARATION_INFO", "kind": "knowledge",
                    "intent": "ask", "needs_information": True, "fact_scope": "requirements", "nonexecution_reason": reason}
            return "PLAN", {**common, "route": "PLAN", "kind": "plan", "intent": "plan", "nonexecution_reason": reason}
        if reason:
            self.turn_intent = "decline" if reason == "decline" else "ask"
            self.turn_needs_information = reason not in {"decline", "quoted_command"}
            scope = "services" if re.search(r"가격|얼마|비용|숙박비|재고|판매", message) else "world"
            return "TALK", {**common, "route": "TALK", "kind": "knowledge", "intent": self.turn_intent,
                "needs_information": self.turn_needs_information, "fact_scope": scope, "nonexecution_reason": reason}
        if explicit_acceptance(message):
            offers = [row for row in self._request_candidates() if row["id"] not in self.engine.s.done]
            if len(offers) == 1:
                identifier = offers[0]["id"]
                route = identifier if identifier in self.engine.s.vars.get("request_disclosures", {}) else "offer:" + identifier
                self.turn_intent = "accept" if route == identifier else "listen"
                return route, {**common, "route": route, "kind": "accept", "intent": self.turn_intent,
                               "commit_authority": "explicit_player_declaration"}
        if input_kind == "speech" and not request_imperative:
            self.turn_intent, self.turn_needs_information = "say", _information_question(message)
            return "TALK", {"route": "TALK", "kind": "speech", "intent": "say", "state_topics": [],
                            "needs_information": self.turn_needs_information,
                            "model_calls": 0, "classification_calls": 0, "mapper_calls": 0,
                            "classification_seconds": 0.0, "mapper_seconds": 0.0, "seconds": 0.0}
        locations = self.map_locations()
        # 화면에 있는 행동을 그대로 선택한 입력은 현재 선택지의 ID와 직접 연결합니다.
        # 자유 입력의 새로운 목적지 결정 권한을 모델에게 넘기는 경로와 구분합니다.
        normal = lambda value: re.sub(r"[\W_]+", "", value).casefold()
        exact = [row.id for row in self.choices() if normal(row.label) == normal(message)] if not _question_form(message) else []
        explicit = ({"action_id": exact[0]} if len(exact) == 1 else None)
        explicit = (explicit or self._explicit_public_navigation(message, locations)
                    or self._resolve_navigation_request(message, locations))
        if explicit:
            self.turn_intent = "action"
            return explicit["action_id"], {"route": explicit["action_id"], "kind": "action", "intent": "action",
                "state_topics": [], "model_calls": 0, "classification_calls": 0, "mapper_calls": 0,
                "classification_seconds": 0.0, "mapper_seconds": 0.0, "seconds": 0.0,
                "blocked_action": explicit.get("blocked_action"),
                "navigation_resolution": {"source": "target_and_operation", "action_id": explicit["action_id"],
                    **{key: explicit[key] for key in ("target", "direction", "candidates") if key in explicit}}}
        recent = [{"role": row["role"], "content": row["content"]}
                  for row in native_conversation_history(self.histories.get(self.npc, []))[-2:]]
        system = (
            '플레이어의 현재 발언을 분류한다. JSON으로 반환한다: '
            '{"kind":"social|listen|accept|decline|farewell|knowledge|state|action|look|rule|clarify","needs_information":false,"fact_scope":"world|state|services|requirements|conversation","state_topics":[],"hostile":false}. '
            'social=일상 대화, decline=거절, farewell=작별, knowledge=설정·사건 질문, '
            'listen=현재 상대의 이야기나 부탁 설명을 들어보겠다는 응답, accept=현재 상대가 부탁한 일을 맡겠다는 약속, '
            'state=실제 상태 확인, action=행동 실행, '
            'look=주변 관찰, rule=규칙 질문, clarify=대상 확인. '
            'needs_information은 말투나 의도와 별개로 설정·사건·이유·조건의 사실이 필요한지다. 설명을 요청하면 listen이어도 true다. '
            'fact_scope는 답에 필요한 사실의 종류다: services=현재 가게·시설의 제공 서비스/판매/가격, '
            'requirements=행동에 필요한 장비·자원·능력치의 선행조건, state=자기 소지품/수치, '
            'world=인물·사건·장소·의뢰 내용·조사 대상·위험 설명, conversation=사실 확인 없는 잡담. '
            'state_topics는 직접 확인하는 엔진 상태 범위다: money, items, hp, rest, resources. 해당 없으면 빈 배열이다. '
            'hostile은 플레이어가 현재 NPC에게 실제로 폭력을 가하는 행동(때리기·공격·무기 휘두르기 등)이면 true, 말로만 위협하거나 다른 대상이면 false다.\n'
            + '현재 NPC: ' + self.npc + '\n이전 대화: ' + json.dumps(recent, ensure_ascii=False))
        if not self.api:
            return "TALK", {"route": "TALK", "no_model": True, "model_calls": 0,
                            "classification_calls": 0, "mapper_calls": 0, "mapper_seconds": 0.0, "state_topics": []}
        preparation_seconds = time.perf_counter() - started
        classification_started = time.perf_counter()
        raw = ("" if action_input else self.api["generate_answer"](
            [{"role": "system", "content": system}, {"role": "user", "content": message}],
            max_new_tokens=96, sample=False).strip())
        classification_seconds = time.perf_counter() - classification_started

        def read_object(value):
            try:
                result = json.loads(value.removeprefix("```json").removeprefix("```").removesuffix("```").strip())
                return result if isinstance(result, dict) else {}
            except ValueError:
                return {}

        classified = {"kind": "action", "state_topics": []} if action_input else read_object(raw)
        kind = classified.get("kind")
        known_state_topics = ("money", "items", "hp", "rest", "resources")
        raw_topics = classified.get("state_topics")
        if isinstance(raw_topics, list) and all(isinstance(topic, str) and topic in known_state_topics for topic in raw_topics):
            state_topics = list(dict.fromkeys(raw_topics))
        else:
            state_topics = []
        routes = {"social": ("TALK", "inform", False, False), "decline": ("TALK", "decline", False, False),
            "listen": ("TALK", "listen", False, False),
            "accept": ("TALK", "accept", False, False),
            "farewell": ("TALK", "farewell", False, False), "knowledge": ("TALK", "ask", True, False),
            "state": ("TALK", "ask", True, True), "action": ("CLARIFY", "action", True, True),
            "look": ("LOOK", "action", False, False), "rule": ("RULE", "ask", True, False),
            "clarify": ("CLARIFY", "action", False, False)}
        classification_valid = isinstance(kind, str) and kind in routes
        kind = kind if classification_valid else "clarify"
        classified_kind, question_form = kind, _question_form(message)
        information_override = kind in {"social", "clarify"} and _information_question(message)
        if information_override:
            kind = "knowledge"
        if question_form and kind in {"action", "look"} and input_kind != "action":
            kind = "knowledge"
        selected, intent, info, state = routes[kind]
        # '듣겠다'와 '사실 설명이 필요하다'는 동시에 성립할 수 있습니다.
        info = info or classified.get("needs_information") is True or _information_question(message)
        mapper_raw, mapper_seconds, mapper_calls = "", 0.0, 0
        navigation_resolution = None
        blocked_action = None
        confirm = False
        if kind in {"listen", "accept"}:
            if kind == "accept" and not explicit_acceptance(message):
                undisclosed = [row["id"] for row in self._request_candidates()
                               if row["id"] not in self.engine.s.vars.get("request_disclosures", {})]
                if undisclosed:
                    # 부탁을 아직 안 들었으면 수락 대신 듣기로 보냅니다. 듣기는 상태를 바꾸지 않습니다.
                    kind = "listen"
                else:
                    # 정해진 수락 문장이 아니면 행동 연결 모델로 현재 의뢰와 한 번 더 대조합니다.
                    kind, selected, intent, confirm = "action", "CLARIFY", "action", True
        if kind in {"listen", "accept"}:
            offers = [row.id for row in self.choices() if self.content.choices.get(row.id, {}).get("intent") == "accept"
                      and self.content.choices[row.id].get("target_npc") == self.npc]
            undisclosed = [row["id"] for row in self._request_candidates()
                           if row["id"] not in self.engine.s.vars.get("request_disclosures", {})]
            if len(undisclosed) == 1:
                selected, intent = "offer:" + undisclosed[0], "listen"
            elif kind == "accept" and len(offers) == 1:
                selected = offers[0]
            else:
                # 설명을 아직 듣지 않은 수락은 대화를 이어 가며 보상·물품을 미리 지급하지 않습니다.
                selected = "TALK"
        if kind in {"action", "look"}:
            choices = self.choices()
            if self.npc:
                current = self.npc_cards()[self.npc]
                repeated = {self._approach(current), "talk:" + current["id"]}
                choices = [choice for choice in choices if choice.id not in repeated]
            locations = self.map_locations()
            meetings = [{"id": "meet:" + person["card_id"], "label": josa(person["name"], "을") + " 찾아가 이야기한다",
                         "destination": room["name"], "check": ""}
                        for room in locations for person in room["npcs"]
                        if person["can_meet"] and person["name"] != self.npc]
            travels = [{"id": "travel:" + room["id"], "label": room["name"] + "까지 이동한다",
                        "destination": room["name"], "target": room["name"], "operation": "travel", "check": ""}
                       for room in locations if room["reachable"] and not room["current"]]
            explicit_action = message.startswith("**") and message.endswith("**") and bool(message[2:-2].strip())
            action_rows = []
            for choice in choices:
                definition = self.content.choices.get(choice.id, {})
                action_rows.append({"id": choice.id, "label": choice.label, "check": choice.check_text,
                    **{key: public for key in ("interaction", "intent", "target_npc", "purpose", "target", "operation")
                       if key in definition and (public := self._public_text(definition[key])) is not None}})
            offers = [row for row in action_rows if row.get("intent") == "accept" and row.get("target_npc") == self.npc]
            blocked = []
            available_ids = {row["id"] for row in action_rows}
            _, public_paths = self._public_paths()
            for definition in self.content.choices.values():
                room_id = definition["room"]
                if (definition["id"] in available_ids or not definition.get("target")
                        or not definition.get("operation") or room_id not in public_paths):
                    continue
                if room_id == self.engine.s.room and not definition.get("blocked_reason"):
                    continue
                public = {key: self._public_text(definition[key]) for key in
                    ("id", "label", "purpose", "target", "operation", "blocked_reason") if key in definition}
                if any(value is None for value in public.values()):
                    continue
                blocked.append(public)
                if room_id != self.engine.s.room:
                    blocked[-1]["blocked_reason"] = "이 행동은 " + self._room_label(room_id) + "에서 할 수 있습니다. 먼저 그 장소로 이동해야 합니다."
                    next_id = "move:" + public_paths[room_id][0]
                else:
                    next_id = definition.get("next_action_id")
                if next_id in available_ids:
                    blocked[-1].update(next_action_id=next_id,
                        next_action_label=next(row["label"] for row in action_rows if row["id"] == next_id))
            surrounding = {"id": "look:surroundings", "label": "현재 장소의 주변 전체를 둘러본다",
                           "target": self.content.room_name(self.engine.s.room), "operation": "observe_surroundings"}
            data = {"npc": self.npc, "recent_dialogue": recent, "explicit_action": explicit_action,
                "available_actions": action_rows + meetings + travels + [surrounding], "current_offers": offers,
                "blocked_actions": blocked}
            mapper_system = (
                '현재 플레이어의 의도를 실제 가능한 행동 목록에 연결한다. JSON으로 반환한다: '
                '{"action_id":"현재 목록의 정확한 ID 또는 빈 문자열","intent":"action|accept|ask|hypothetical|joke|decline",'
                '"offer_id":"수락한 current_offers의 ID 또는 빈 문자열","blocked_action_id":"원하는 blocked_actions의 ID 또는 빈 문자열",'
                '"travel":true|false}. travel은 플레이어가 그 장소로 가거나 그 인물을 만나러 가겠다는 말일 때만 true다. '
                '대상 이름이 들어 있어도 그 대상에게 다른 행동(공격·선물·관찰 등)을 하는 말이면 false이고, 이동·만남 ID를 고르지 않는다. '
                'intent는 실행(action), 의뢰 수락(accept), 질문(ask), 가정(hypothetical), 농담(joke), 거절(decline)을 구분한다. '
                '대상·목적이 맞는 현재 목록의 ID를 선택하고, 수락한 의뢰는 offer_id, 조건이 막힌 행동은 blocked_action_id에 연결한다. '
                '일치하는 행동이나 의뢰가 없으면 해당 ID는 빈 문자열이다.\n현재 자료:\n'
                + json.dumps(data, ensure_ascii=False))
            mapped = self._explicit_public_navigation(message, locations) if kind == "action" else None
            if mapped is not None:
                navigation_resolution = {"source": "public_entity", "action_id": mapped["action_id"]}
            else:
                mapper_started = time.perf_counter()
                mapper_raw = self.api["generate_answer"]([{"role": "system", "content": mapper_system},
                    {"role": "user", "content": message}], max_new_tokens=160, sample=False).strip()
                mapper_seconds, mapper_calls = time.perf_counter() - mapper_started, 1
                mapped = read_object(mapper_raw)
            identifier, intent = mapped.get("action_id"), mapped.get("intent")
            allowed = ({choice.id for choice in choices} | {meeting["id"] for meeting in meetings}
                       | {travel["id"] for travel in travels} | {surrounding["id"]})
            selected = identifier if isinstance(identifier, str) and identifier in allowed else "CLARIFY"
            confirmed = confirm and intent == "accept" and identifier in {row["id"] for row in offers}
            if (isinstance(identifier, str) and not confirmed and (identifier.startswith("buy:")
                    or self.content.choices.get(identifier, {}).get("interaction") == "accept")):
                selected = "TALK" if self.npc else "CLARIFY"
                intent = "ask"
                blocked_action = {"id": identifier, "blocked_reason": "구매·의뢰 수락은 상품/수량 또는 수락 의사를 명확히 말한 뒤 실행합니다. 지금은 실행하지 않았습니다."}
            if (mapper_calls and isinstance(identifier, str) and self._changes_location(identifier)
                    and mapped.get("travel") is False):
                # 이름만 같고 가려는 말이 아니면(예: 그 인물을 공격) 이동하지 않고 즉흥 행동으로 넘깁니다.
                identifier, selected = "", "CLARIFY"
                blocked = [row for row in blocked if row["id"] != mapped.get("action_id")]
            if (mapper_calls and isinstance(identifier, str) and self._changes_location(identifier)
                    and not self.named(message, identifier, locations)):
                # 합법 ID라는 사실만으로는 요청한 목적지라는 보장이 없습니다.
                # 대상·방향 또는 현재 화면의 정확한 행동을 확인하지 못한 이동은
                # 모델이 다른 장소/방법으로 대체 실행하지 못하게 다시 선택받습니다.
                selected = "CLARIFY"
                blocked_action = {"id": identifier,
                    "blocked_reason": "이동할 대상과 방법을 확정하지 못했습니다. 지도나 현재 가능한 행동에서 정확히 골라 주세요. 위치는 바꾸지 않았습니다."}
                navigation_resolution = {"source": "unconfirmed_model_navigation", "rejected_action_id": identifier}
            # 찾아가서 묻겠다는 선언의 내포 질문은 이동 의도를 취소하지 않습니다.
            if request_imperative and not question_form and selected not in {"CLARIFY", "TALK"} and intent == "ask":
                intent = "action"
            if (kind == "action" and not question_form and intent == "ask"
                    and selected.startswith(("meet:", "travel:", "move:"))):
                intent = "action"
            if intent in {"action", "accept"} and blocked_action is None:
                matched_offer = [row["id"] for row in offers if row["id"] == mapped.get("offer_id")]
                if matched_offer or selected == "CLARIFY" and intent == "accept" and len(offers) == 1:
                    selected = matched_offer[0] if matched_offer else offers[0]["id"]
                    intent = "accept"
                if selected in {"CLARIFY", "look:surroundings"} and blocked_action is None:
                    blocked_action = next((row for row in blocked if row["id"] == mapped.get("blocked_action_id")), None)
                    if blocked_action is None:
                        blocked_action = next((row for row in blocked if row["id"] == identifier), None)
                    if blocked_action is not None:
                        selected = "CLARIFY"
            if not isinstance(intent, str) or intent not in {"action", "accept", "ask", "hypothetical", "joke", "decline"}:
                selected, intent = "CLARIFY", "action"
            elif intent not in {"action", "accept"}:
                # 질문이 아닌 행동 선언(예: 때린다)은 대화로 돌리지 않고 즉흥 행동으로 넘깁니다.
                acting = explicit_action or (kind == "action" and not question_form and intent != "ask")
                selected = ("CLARIFY" if acting and selected == "CLARIFY"
                            else "TALK" if self.npc and input_kind != "action" else "CLARIFY")
            if confirm and selected not in {row["id"] for row in offers}:
                kind, selected, intent, blocked_action = "social", "TALK", "inform", None
            if intent == "joke":
                info = state = False
            if selected == "look:surroundings":
                selected = "LOOK"
        uncertain = selected == "CLARIFY" and bool(self.npc) and kind not in {"action", "look"}
        if request_imperative and selected == "CLARIFY" and blocked_action is None and self.npc:
            selected, intent, info = "TALK", "ask", True
        if uncertain:
            # 분류만 불확실한 질문은 현재 인물과 확인합니다. 이 경로는 행동을 실행하지 않습니다.
            selected, intent = "TALK", "clarify"
            if classification_valid:
                info = state = True
        state = state or bool(state_topics)
        if (self.content.choices.get(selected, {}).get("interaction") == "accept"
                and not explicit_acceptance(message) and not confirm):
            blocked_action = {"id": selected, "blocked_reason": "수락 의사를 명확히 밝히지 않아 의뢰를 수락하지 않았습니다."}
            selected, intent = "CLARIFY", "ask"
        self.turn_intent, self.turn_needs_information, self.turn_needs_state = intent, info, state
        return selected, {"route": selected, "kind": kind, "raw_route": raw, "raw_mapper": mapper_raw,
            "classified_kind": classified_kind, "question_form": question_form,
            "information_request_override": information_override,
            "intent": intent, "needs_information": info, "needs_state": state, "state_topics": state_topics,
            "needs_services": classified.get("fact_scope") == "services" or classified.get("needs_services") is True,
            "fact_scope": classified.get("fact_scope") if classified.get("fact_scope") in
                {"world", "state", "services", "requirements", "conversation"} else "world",
            "blocked_action": blocked_action,
            "navigation_resolution": navigation_resolution,
            "request_imperative": request_imperative,
            "hostile": bool(self.npc) and classified.get("hostile") is True,
            "input_uncertain": uncertain,
            "model_calls": int(not action_input) + mapper_calls,
            "classification_calls": int(not action_input), "mapper_calls": mapper_calls,
            "preparation_seconds": round(preparation_seconds, 3),
            "classification_seconds": round(classification_seconds, 3), "mapper_seconds": round(mapper_seconds, 3),
            "seconds": round(time.perf_counter() - started, 3)}
