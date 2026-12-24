"""입력 처리: 말·행동 보내기, 즉흥 행동 서술, NPC 공격·내쫓기, 휴식."""
from playsession.base import *  # noqa: F401,F403  (상수·도우미·import를 원래 파일과 똑같이 씀)


class SendingMixin:

    def send_speech(self, message):
        return self.send(message, input_kind="speech")


    def send_action(self, message):
        return self.send(message, input_kind="action")


    def send(self, message, input_kind=None):
        """현재 입력의 분류 기록이 다음 버튼 실행에 섞이지 않게 호출 동안만 연결합니다."""
        try:
            return self._send_body(message, input_kind)
        finally:
            self._active_route_diagnostics = None


    def _send_body(self, message, input_kind=None):
        if input_kind not in (None, "speech", "action"):
            raise ValueError("입력 종류는 말하기 또는 행동이어야 합니다.")
        if not isinstance(message, str):
            raise TypeError("입력은 문자열이어야 합니다.")
        message = message.strip()
        if not message or len(message) > 1200:
            raise ValueError("1~1200자로 말이나 행동을 입력하세요.")
        self._current_input_before = public_snapshot(self)
        current_stage("routing", detail="플레이어 입력 접수", player_input=message,
                      input_kind=input_kind, npc_name=self.npc)
        self.cancel_recommendations()
        turn_started = time.perf_counter()
        self._consume_suggestions()
        self.turn_intent = None
        self.turn_needs_information = self.turn_needs_state = False
        if message.startswith("**") and message.endswith("**") and message[2:-2].strip():
            input_kind = "action"
        self.last_input_kind = input_kind or "speech"
        self.messages.append({"role": "user", "content": message, "input_kind": self.last_input_kind,
                              "speaker_id": self.engine.hero.id, "speaker": self.engine.hero.name})
        if self.pending and input_kind != "speech" and message in {"굴린다", "굴려", "주사위 굴려", "실행", "확인", "네", "응"}:
            self.resolve_pending()
            return
        self.pending = None
        if message.startswith("/굴림 "):
            self.utility_dice(message[4:].strip())
            return
        if message.startswith("/행동 "):
            self.propose(message[4:].strip(), direct=True)
            return
        addressed = self._addressed_person(message)
        if addressed and not self._can_address(addressed[1]):
            text = "지금 이곳에서는 그 상대와 대화할 수 없습니다. 발견한 장소와 이동 경로를 확인해 주세요."
            if self._refusing(addressed[1]):
                text = self._refusal_text(addressed[1])
            self.messages.append({"role": "assistant", "content": text, "speaker": "", "kind": "narration"})
            self.last_status = "현재 장소의 대화 가능 여부를 확인했습니다."
            route_debug = {"kind": "locality_guard", "intent": "address", "model_calls": 0,
                           "target_card_id": addressed[1]["id"], "current_room": self.engine.s.room}
            self.debug = {"의도 해석": route_debug}
            self._record_turn_diagnostics("dialogue", message, {"npc_name": ""},
                {"text": text, "model_generated": False}, turn_started, route_debug=route_debug)
            self.refresh_suggestions()
            return
        if self.npc and not self._can_address(self.npc_cards().get(self.npc, {})):
            self.npc = ""  # 이전 장소의 대화 상대를 현재 화자로 이어 붙이지 않습니다.
        if addressed and addressed[0] != self.npc:
            self.talk_to(addressed[1]["id"])
        if message.startswith("/규칙 "):
            route, route_debug = "RULE", {"route": "RULE", "command": True}
        else:
            route, route_debug = self.route_message(message, input_kind=input_kind)
        route_debug.update(_turn_started=turn_started, _player_input=message,
                           input_before=deepcopy(self._current_input_before))
        current_stage("routing", detail="입력 경로 확인 완료", route=route,
                      elapsed_seconds=time.perf_counter() - turn_started,
                      routing_metadata={key: deepcopy(value) for key, value in route_debug.items()
                          if key in {"kind", "intent", "needs_information", "classification_calls", "mapper_calls",
                                     "classification_seconds", "mapper_seconds", "model_calls", "seconds"}})
        self._active_route_diagnostics = route_debug
        if route == "PREPARATION_INFO":
            self.plan_action(message, preview=True)
            return
        if route == "PLAN":
            if route_debug.get("descent_intent", {}).get("kind") == "clarify":
                self._controller_message(route_debug["descent_intent"]["reason"], origin="descent_not_executed")
            self.plan_action(message)
            return
        if route == "COMMIT_PLAN":
            try:
                self.execute_named_plan(message, route_debug["plan_style"], route_debug.get("method_id"))
            except ValueError as plan_error:
                self._controller_message(str(plan_error), origin="plan_not_committed", payload={"action_plan": self.action_plan_view()})
            return
        if route == "CATALOGUE":
            self.open_catalogue((route_debug.get("shopping") or {}).get("item_ids"))
            return
        if route == "PURCHASE":
            purchase = route_debug.get("shopping") or {}
            try:
                self.purchase_quantity(purchase["item_id"], purchase["quantity"])
            except ValueError as purchase_error:
                self._controller_message(str(purchase_error), origin="purchase_not_executed", payload={"requested_purchase": purchase})
            return
        if route_debug.get("blocked_action"):
            blocked = route_debug["blocked_action"]
            text = blocked["blocked_reason"]
            if blocked.get("next_action_id") in {choice.id for choice in self.choices()}:
                text += "\n\n다음 가능한 행동: " + blocked["next_action_label"]
                next_steps = [{"label": blocked["next_action_label"], "text": blocked["next_action_label"],
                               "action_id": blocked["next_action_id"], "source": "prerequisite"}]
            else:
                next_steps = []
            self.messages.append({"role": "assistant", "content": text})
            self.debug = {"의도 해석": route_debug}
            self.last_status = "선행 조건을 안내했습니다. 행동은 실행하지 않았습니다."
            # 미실행 턴에 직전 행동의 last_result를 다시 붙이지 않습니다.
            # 진단에서도 이번 요청의 위치·실행 ID가 실제 상태와 같아야 합니다.
            room = self.engine.s.room
            controller_event = {"event_id": None, "executed_action_ids": [],
                "state_after": self.rag_state(), "engine_delta": {
                    "executed_action_ids": [], "room_before": room, "room_after": room}}
            self._record_turn_diagnostics("action", message, {"npc_name": "", "controller_event": controller_event},
                {"text": text, "model_generated": False}, turn_started, route_debug=route_debug)
            self.refresh_suggestions(next_steps)
            if next_steps:
                # 이번에 요청한 행동의 선행 단계는 일반 장면 추천보다 우선합니다.
                self.suggestions = [self._suggestion_option(option) for option in next_steps]
            return
        if route.startswith("travel:"):
            self.debug = {"의도 해석": route_debug}
            self.travel_to(route[7:])
            return
        if route.startswith("meet:"):
            self.debug = {"의도 해석": route_debug}
            self.visit_npc(route[5:])
            return
        if route not in {"TALK", "LOOK", "RULE", "CLARIFY"}:
            self.debug = {"의도 해석": route_debug}
            # 목적지가 명확한 이동·대화 시작은 바로 진행합니다. 거래·판정은 확인을 유지합니다.
            harmless = route.startswith(("move:", "talk:", "npc:attack:")) or self.content.choices.get(route, {}).get("interaction") == "talk"
            definition = self.content.choices.get(route, {})
            acceptance = (route_debug.get("intent") == "accept" and definition.get("intent") == "accept"
                          and definition.get("target_npc") == self.npc)
            self._routed = message
            try:
                self.propose(route, direct=harmless or acceptance or input_kind == "action")
            finally:
                self._routed = None
            self.refresh_suggestions()
            return
        if route == "CLARIFY":
            context = self.scene_context()
            options = [person["label"] + "에게 말을 걸기" for person in context["people"]]
            options += [item["destination"] + " 쪽으로 가기" for item in context["exits"]]
            text = ("현재 가능한 행동과 연결되지 않아 실행하지 않았습니다. 지도나 가능한 행동에서 대상을 골라 주세요."
                    if route_debug.get("kind") in {"action", "look"} else
                    "어느 쪽으로 움직일까요?" if context["exits"] else "어떤 대상을 살피거나 말을 걸까요?")
            # 이미 실패한 같은 판정은 대상 불명 입력과 구별해 이유를 설명합니다.
            request_text = re.sub(r"[\W_]+", "", message).casefold()
            attempted = next((row for row in self.content.choices.values()
                if row["room"] == self.engine.s.room
                and re.sub(r"[\W_]+", "", row["label"]).casefold() == request_text), None)
            failed = bool(attempted and (attempted["id"], self.engine.hero.id) in self.engine.s.failed)
            if failed:
                text = "이미 실패한 판정입니다. 같은 조건에서 다시 굴릴 수 없습니다. 다른 방법을 선택해 주세요."
            elif (route_debug.get("kind") == "action" and not route_debug.get("navigation_resolution")
                    and not route_debug.get("blocked_action")):
                # 이동이 아닌 즉흥 행동은 거절하지 않고 상태를 바꾸지 않는 이야기로 풉니다.
                self.improvise(message, route_debug, turn_started)
                return
            if options:
                text += "\n\n" + " · ".join(options)
            self.messages.append({"role": "assistant", "content": text})
            self.debug = {"의도 해석": route_debug, "현재 장소": context}
            self.last_status = "대상을 확인합니다. 위치·물건·시간은 바꾸지 않았습니다."
            self.refresh_suggestions()
            return
        if route == "LOOK":
            self.debug = {"의도 해석": route_debug, "표시": "현재 장소의 공개 관찰 자료"}
            self.surroundings(message)
            return
        if route == "TALK" and not self.npc and not self.scene_focus_explicit:
            people = self.visible_people()
            refusing = [card for card in self.npc_cards().values() if self._refusing(card)]
            if refusing and not people:
                self._controller_message(self._refusal_text(refusing[0]), origin="npc_refusing",
                                         payload={"card_id": refusing[0]["id"]})
                self.refresh_suggestions()
                return
            if len(people) == 1:
                # 한 사람이 눈앞에 있으면 대화 선택 상자를 요구하지 않고 실제 만남부터 기록합니다.
                self.talk_to(people[0]["name"])
                route_debug["automatic_contact"] = people[0]["name"]
            elif len(people) > 1:
                self.messages.append({"role": "assistant", "content": "누구에게 말을 걸까요?\n\n" + " · ".join(person["label"] for person in people)})
                self.last_status = "현재 보이는 사람 중 대화할 상대를 확인합니다."
                self.debug = {"의도 해석": route_debug, "현재 장소": self.scene_context()}
                return
        route_debug["_turn_started"] = turn_started
        self._generate_dialogue(message, route, route_debug)


    def improvise(self, message, route_debug, started):
        """선택지에 없는 행동을 이야기로만 서술하고, 플레이어가 한 일로 기억에 남깁니다.
        소지품·돈·HP·위치·의뢰 기록은 바꾸지 않으며 NPC는 죽지 않습니다."""
        if "rest" in route_debug.get("state_topics", []):
            # 휴식은 엔진 규칙이 있는 행동이라 이야기로 넘기지 않고 지금 쉴 수 있는지 알립니다.
            self.resting(route_debug)
            return
        # 행동 선언이므로 상태 조회 화면(소지품·HP 표)으로 답하지 않습니다.
        route_debug["fact_scope"] = "world"
        record = self.engine.s.vars.setdefault("story_actions", [])
        record.append({"text": message, "room": self.content.room_name(self.engine.s.room),
                       "npc": self.npc or "", "scene": self.engine.s.scene})
        del record[:-12]
        route_debug.update(improvised=True, _turn_started=started)
        self._improvising = message
        self._attacks = self._count_attack() if route_debug.get("hostile") else 0
        try:
            self._generate_dialogue(message, "TALK", route_debug)
        finally:
            self._improvising = None
        if self._attacks >= 2:
            self._expel()
        self._attacks = 0


    def _count_attack(self):
        """현재 NPC에 대한 공격 횟수를 엔진의 인물 기록(vars['npcs'])에 쌓고 돌려줍니다."""
        card = self.npc_cards().get(self.npc)
        if not card:
            return 0
        record = self.engine.s.vars.setdefault("npcs", {}).setdefault(card["id"], {})
        record["attacks"] = record.get("attacks", 0) + 1
        record["attitude"] = "hostile"
        return record["attacks"]


    def _refusing(self, card):
        """이 장소에 있지만 내쫓은 뒤 아직 대화를 거부하는 인물인지 확인합니다."""
        record = self.engine.s.vars.get("npcs", {}).get(card["id"], {})
        return bool(self._person_present(card) and record.get("refusing"))


    def _refusal_text(self, card):
        """대화를 거부하는 인물에게 말을 걸었을 때 보여 줄 GM 서술입니다."""
        return josa(npc_name(card), "은") + " 당신을 외면한 채 대꾸하지 않는다. 다른 곳에 다녀온 뒤 다시 찾아가 보자."


    def _expel(self):
        """거듭 공격당한 NPC가 플레이어를 내쫓습니다. 들어온 곳으로 내보내고, 두 번 이동할 때까지 대화를 거부합니다.
        의뢰·선금·소지품은 그대로 둡니다."""
        card = self.npc_cards().get(self.npc)
        if not card:
            return
        record = self.engine.s.vars.setdefault("npcs", {}).setdefault(card["id"], {})
        moves = [choice.id for choice in self.choices() if choice.id.startswith("move:")]
        back = "move:" + str((self.engine.s.vars.get("arrival") or {}).get("from"))
        target = back if back in moves else (moves[0] if moves else None)
        # 모델 대사가 경고를 되풀이해도 내쫓김은 엔진이 실제로 실행하므로 GM 서술로 분명히 보여 줍니다.
        self.messages.append({"role": "assistant", "speaker": "", "kind": "narration",
                              "content": josa(npc_name(card), "이") + " 더는 참지 않고 당신을 밖으로 내몬다.",
                              "response_origin": "npc_expel"})
        self.npc = ""
        if target:
            self.propose(target, direct=True)
        # 이동한 뒤에 걸어야 방금의 내쫓김 이동이 거부 횟수에서 빠지지 않습니다.
        record["refusing"] = 2
        record["attacks"] = 1   # 다시 대화가 열려도 한 번 더 공격하면 바로 내쫓습니다.


    def resting(self, route_debug):
        """쉬겠다는 입력에 지금 가능한 휴식 선택지나 쉴 수 없는 이유를 엔진 기준으로 답합니다."""
        engine = self.engine
        rows = []
        for choice in self.choices():
            effects = self.content.choices.get(choice.id, {}).get("effects", [])
            if choice.id.startswith("rest:") or any("long_rest" in effect for effect in effects):
                rows.append(choice.label)
        here = self.content.rooms[engine.s.room].get("rest")
        if engine.s.combat:
            text = "전투 중에는 쉴 수 없습니다."
        elif rows:
            text = "지금 할 수 있는 휴식: " + " · ".join(rows) + "\n\n선택지에서 골라 주세요."
        elif here:
            text = "여기서는 쉴 수 있지만, 지금은 회복할 HP나 자원이 없어 쉴 필요가 없습니다."
        else:
            places = [self.content.room_name(room) for room in self.content.rooms
                      if self.content.rooms[room].get("rest") and room in engine.s.visited]
            text = "여기서는 쉴 수 없습니다."
            if places:
                text += " 들렀던 곳 중 쉴 수 있는 곳: " + " · ".join(places)
        self.messages.append({"role": "assistant", "content": text})
        self.debug = {"의도 해석": route_debug, "휴식 판단": text}
        self.last_status = "휴식 가능 여부를 확인했습니다. 시간·HP는 바꾸지 않았습니다."
        self.refresh_suggestions()
