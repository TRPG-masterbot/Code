"""화면에 보일 선택지: 열린 조사 행동, 눈치로 알아챈 행동, 하강 방법."""
from playsession.base import *  # noqa: F401,F403  (상수·도우미·import를 원래 파일과 똑같이 씀)


class ChoicesMixin:

    def rag_state(self):
        s, h = self.engine.s, self.engine.hero
        variables = deepcopy(s.vars)
        variables.pop(ROOM_ENTRY_OBSERVATIONS_KEY, None)
        return {"scene": s.scene, "cls": h.cls, "flags": sorted(s.flags), "visited": sorted(s.visited),
                # 팀 시나리오 v5는 room으로 현재 방을 필터링합니다. 화면의 가상 대장간·
                # 여관 ID가 아닌 원본 엔진 방 ID를 전달하고 기존 current_room도 유지합니다.
                "room": s.room, "current_room": s.room, "inventory": dict(s.inventory), "gold_cp": s.gold_cp,
                "money": fmt_money(s.gold_cp), "vars": variables,
                "hero": {"name": h.name, "hp": h.hp, "max_hp": h.max_hp, "ac": self.engine.armor_class(h),
                         "level": h.level, "conditions": list(h.conditions), "abilities": dict(h.abilities),
                         "proficiency_bonus": h.proficiency_bonus, "resources": deepcopy(h.resources),
                         "hit_dice": {"remaining": h.hd_left, "max": h.hd_max, "die": h.hit_die}},
                "rule_search_mode": self.rule_mode,
                "combat": {"encounter": s.combat["enc"], "round": s.combat["round"],
                           "turn": deepcopy(s.combat.get("turn", {}))} if s.combat else None}


    def talk_to(self, name):
        self.cancel_recommendations()
        if not name:
            self.npc = ""
            self.scene_focus_explicit = True
            self.last_status = "장면을 대상으로 이야기합니다."
            self.refresh_suggestions()
            return
        cards = self.npc_cards()
        name = next((actual for actual, card in cards.items()
                     if name in {card["id"], self._person_label(card)} and card["room"] == self.engine.s.room), name)
        if (name not in cards or not self._person_present(cards[name]) or not self._story_person_allowed(cards[name])
                or not self.engine.eligible(cards[name]["id"]) or not self.engine.npc_can_talk(cards[name]["id"])):
            raise ValueError("현재 장소에서 만날 수 없는 인물입니다.")
        if self.engine.developer:
            self.engine.s.vars["developer_used"] = True
            self.audit.append({"kind": "developer", "text": "개발자 모드에서 인물을 만났습니다.",
                               "data": {"card_id": cards[name]["id"]}})
        self.npc = name
        self.scene_focus_explicit = False
        self._notice_person(name)
        # 합류 카드로 이미 만난 인물은 초기 마을 프로필을 다시 공개하지 않습니다.
        events = ([] if cards[name]["id"] in chapter_arrived_npcs(self.engine)
                  else self.engine._show(cards[name]["id"]))
        self._record(events, choice_id="talk:" + cards[name]["id"],
                     player_input=name + "에게 말을 건다")
        self.last_status = f"대화 상대: {name}. 기존 대화 이력을 유지합니다."
        self.refresh_suggestions()


    def shown(self):
        """화면에 보일 선택지입니다. 일반 플레이는 단서로 열린 조사 행동만, 개발자 모드는 전부 보입니다."""
        views = self.choices()
        if not self.engine.developer:
            # 인물과 묶인 행동(대화 카드의 action_ids, interaction 표시)은 그 인물 조건으로 이미 걸러집니다.
            talkers = {identifier for card in self.content.cards.values()
                       for identifier in (card.get("dialogue") or {}).get("action_ids", [])}
            opened = set(self.engine.s.vars.get("revealed_actions", []))
            # 우물가 하강 방법(descend:)은 원래 행동 ws_descend가 보일 때만 보인다
            key = lambda view: "ws_descend" if view.id.startswith("descend:") else view.id
            # 사람을 상대하는 행동(질문·부탁 등)은 대화 목록에 있어도 그 사람과 말을 튼 뒤에 열린다 (_notice_person)
            person = lambda view: bool(self._people(self.content.choices[key(view)]))
            views = [view for view in views if key(view) not in self.content.choices
                     or self.content.choices[key(view)].get("interaction") or key(view) in opened
                     or ((key(view) in talkers or self.carried(self.content.choices[key(view)].get("requires")))
                         and not person(view))]
            # 'OO를 찾아간다'(이동+말 걸기)는 같은 장소로 가는 이동이 보이면 겹치므로 뺀다
            moves = {view.id[5:] for view in views if view.id.startswith("move:")}
            views = [view for view in views if not (view.id.startswith("meet:")
                     and self.content.cards.get(view.id[5:], {}).get("room") in moves)]
        if not (self.pending or self.engine.s.pending or self.engine.s.combat or self.engine.s.ended):
            views.append(ChoiceView("look:surroundings", "주변을 둘러본다", [], ""))
        return views


    def here(self):
        """대화 기록에 붙일 지금 장소·장면입니다. '대화를 이어간다'가 이 장소의 직전 이야기만 고르는 데 씁니다."""
        return {"room": self.engine.s.room, "scene": self.engine.s.scene}


    def lately(self, limit=4):
        """이 장소에 도착한 뒤 화면에 나온 서술·대사 중 최근 몇 개입니다. 도착 기록이 다른 장소면 비웁니다."""
        arrival = self.engine.s.vars.get("arrival") or {}
        if arrival.get("room") != self.engine.s.room:
            return []
        rows = []
        for row in self.messages[arrival.get("index", len(self.messages)):]:
            text = row.get("content") if row.get("role") == "assistant" else None
            if isinstance(text, str) and text.strip():
                rows.append({"speaker": row.get("speaker") or "GM", "text": self._presentation_text(text)[:300],
                             "kind": row.get("kind") or "narration",
                             "response_origin": row.get("response_origin") or "displayed_message",
                             "semantic_verified": False})
        return rows[-limit:]


    def asked(self, choice_id):
        """이번 클릭이나 이번 입력이 이 행동을 고른 경우에만 그 문장을 상대에게 한 말로 씁니다.
        오류로 끝난 이전 입력이 마지막에 남아 있어도 대화에 끼워 넣지 않습니다."""
        last = self.messages[-1] if self.messages and self.messages[-1].get("role") == "user" else {}
        text = last.get("content", "")
        if last.get("action_id") == choice_id or (text and text == getattr(self, "_routed", None)):
            return text
        return ""


    def carried(self, rule):
        """행동 조건에 지금 가진 물건이 들어 있는지 봅니다. 손에 든 물건 자체를 단서로 칩니다."""
        if isinstance(rule, dict):
            if isinstance(rule.get("item"), str) and self.engine.s.has_item(rule["item"]):
                return True
            return any(self.carried(value) for key, value in rule.items() if key != "not")
        if isinstance(rule, list):
            return any(self.carried(value) for value in rule)
        return False


    def reveal(self, identifiers):
        """단서로 알게 된 조사 행동을 열린 기록에 더합니다. 저장 파일에도 함께 남습니다."""
        record = self.engine.s.vars.setdefault("revealed_actions", [])
        for identifier in identifiers:
            if identifier in self.content.choices and identifier not in record:
                record.append(identifier)


    def _people(self, row):
        """행동이 걸린 인물 이름들: 인물 카드의 대화 행동 목록, 조건의 {"shown": 인물 카드}, target_npc. 없으면 빈 집합 = 물건·장소 조사."""
        found = {name for name, card in self.npc_cards().items()
                 if row["id"] in (card.get("dialogue") or {}).get("action_ids", [])}
        stack = [row.get("requires")]
        while stack:
            cond = stack.pop()
            if isinstance(cond, list):
                stack.extend(cond)
            elif isinstance(cond, dict):
                shown = cond.get("shown")
                card = self.content.cards.get(shown, {}) if shown else {}
                if card.get("kind") == "npc" and npc_name(card):
                    found.add(npc_name(card))
                stack.extend(value for key, value in cond.items() if key != "not")
        target = row.get("target_npc")
        if target:
            found.add(target)
        return found


    def _noticed(self, row):
        """조사 행동을 저절로 알아챘는지. 눈치 기술(감지·통찰·조사) 판정이면 일행 최고 수동 점수가 DC 이상일 때만."""
        check = row.get("check")
        if not check:
            return True
        options = check.get("options") or [check]
        if not all(option.get("skill") in NOTICE_SKILLS for option in options):
            return True                              # 설득·운동처럼 일부러 하는 행동은 가리지 않는다
        members = [member for member in self.engine.s.party if not member.down] or [self.engine.hero]
        best = max(self.engine.check_mod(member, self.engine.best_option(member, check))[0] for member in members)
        return 10 + best >= check["dc"]


    def _notice_person(self, name):
        """그 인물과 이야기하면, 이 장소에서 그 사람을 상대하는 행동 중 눈치로 알아챈 것을 엽니다."""
        self.reveal(row["id"] for row in self.content.choices_in_room(self.engine.s.room)
                    if name in self._people(row) and self._noticed(row))


    def surroundings(self, message):
        """현재 장소를 둘러보고, 이 장소의 물건·장소 조사 행동 중 눈치로 알아챈 것을 엽니다.
        사람을 살피는 행동은 그 사람과 이야기할 때 열립니다 (_notice_person)."""
        self.reveal(row["id"] for row in self.content.choices_in_room(self.engine.s.room)
                    if not self._people(row) and self._noticed(row))
        context = self.scene_context()
        texts = [context["observation"], self.scene_opportunities()]
        reference = "\n\n".join(value for value in texts if isinstance(value, str) and value.strip())
        if reference:
            # 관찰 자료도 같은 행동 결과 출력 경로에서 이번 차례에 한 번만 표현합니다.
            self._record([Event("scene_cue", reference)], player_input=message)
        else:
            self.last_status = "현재 장소에서 새로 표현할 공개 관찰 자료가 없습니다."
        self.refresh_suggestions()


    def choices(self):
        views = [row for row in self.engine.available_choices() if self._story_choice_allowed(row.id)]
        if self.engine.s.combat or self.engine.s.pending or self.engine.s.ended:
            return views
        ids = {view.id for view in views}
        for definition in self._request_candidates():
            if definition["id"] not in self.engine.s.vars.get("request_disclosures", {}) and definition["id"] not in self.engine.s.done:
                identifier = "offer:" + definition["id"]
                views.append(ChoiceView(identifier, "부탁의 내용을 듣는다", [], ""))
                ids.add(identifier)
        if self.engine.s.room == "village_market":
            for place, info in MARKET_SPACES.items():
                if place != self.current_place()["id"] and self._place_allowed(place):
                    views.append(ChoiceView("travel:" + place, info["name"] + "으로 이동한다", [], ""))
        # 최초 만남의 일회성 선택지가 끝나도 같은 장소의 인물에게 다시 말을 걸 수 있습니다.
        arrived = chapter_arrived_npcs(self.engine)
        # 지금 대화 상대는 빼고 만든다 (누르면 인사부터 다시 함. 대화는 채팅으로 이어 가면 된다)
        for name, card in self.npc_cards().items():
            approach = self._approach(card)
            if (name != self.npc and self._person_present(card) and (card["id"] in self.engine.s.shown or card["id"] in arrived)
                    and self.engine.eligible(card["id"]) and self.engine.npc_can_talk(card["id"])
                    and approach not in ids):
                exchanged = any(row.get("role") == "assistant" and row.get("conversation_milestone") is True
                                for row in self.histories.get(name, []))
                label = josa(name, "와") + " 대화를 이어간다" if exchanged else name + "에게 말을 건다"
                views.append(ChoiceView("talk:" + card["id"], label, [self.engine.hero.id], self.engine.hero.id))
        _, paths = self._public_paths()
        # 다음으로 안내된 인물은 원본 장면 행동과 동일한 실제 이동·만남으로 연결합니다.
        progress = self.progression_context()
        target = self.npc_cards().get(progress["next_npc"], {})
        next_meet = "meet:" + target.get("id", "")
        if (target and target["room"] in paths and target["id"] in self._known_npcs()
                and self._story_person_allowed(target) and self.engine.npc_can_talk(target["id"])
                and not self._person_present(target) and next_meet not in ids):
            views.append(ChoiceView(next_meet, josa(npc_name(target), "을") + " 찾아간다", [], ""))
            ids.add(next_meet)
        for row in self.content.rooms[self.engine.s.room].get("suggestions", []):
            identifier = row.get("action_id", "")
            card = self.content.cards.get(identifier[5:], {}) if identifier.startswith("meet:") else {}
            if (npc_name(card) and card["id"] in self._known_npcs()
                    and card["room"] in paths and self.engine.cond(row.get("requires"))
                    and self.engine.npc_can_talk(card["id"]) and identifier not in ids):
                views.append(ChoiceView(identifier, row.get("label", josa(npc_name(card), "을") + " 찾아간다"), [], ""))
                ids.add(identifier)
        if not self.engine.developer:
            public = []
            for view in views:
                definition = self.content.choices.get(view.id, {})
                target = definition.get("target_npc")
                card = self.npc_cards().get(target, {})
                if (card and card["id"] not in self._known_npcs()
                        and view.id != self._approach(card)):
                    continue
                approach = next((card for card in self.npc_cards().values()
                    if view.id == self._approach(card) and (card["id"] not in self._known_npcs()
                        or card["id"] not in self.engine.s.shown and self._stranger(card) != self._person_label(card))), None)
                label = (self._stranger(approach) + "에게 말을 건다" if approach else
                         "이동: " + self._room_label(view.id[5:]) if view.id.startswith("move:") else self._public_text(view.label, executable_label=True))
                if label is not None:
                    copied = deepcopy(view)
                    copied.label = label
                    public.append(copied)
            views = public
        result = [deepcopy(view) for view in views if self._story_choice_allowed(view.id)]
        for view in result:
            view.label = world_action_label(view.id, view.label)
        return self._descent_choices(result)


    def _descend(self, method_id):
        """선택지로 고른 하강 방법을 실행합니다: 우물 안으로 들어간 뒤 그 방법의 원본 행동(밧줄 고정·맨손 하강)을 이어서.

        판정이 있는 방법은 확인 글 없이 굴림 대기로 두고, 웹 서버가 누른 즉시 굴립니다 (일반 판정 선택지와 같음)."""
        method = next((row for row in build_descent_plan(self).get("methods", []) if row["id"] == method_id), None)
        if not method or not method["satisfied"]:
            raise ValueError("선택한 방법의 현재 조건을 충족하지 않습니다. 준비물과 방법을 다시 확인하세요.")
        self.action_plan = None
        self._committing_action_plan = True
        try:
            for action in method["action_ids"]:
                if action not in {row.id for row in self.choices()} or self.engine.s.pending or self.engine.s.combat:
                    raise ValueError("상황이 바뀌어 실행을 멈췄습니다. 현재 장소와 조건을 확인하세요.")
                self.propose(action, direct=True)
                if self.pending or self.engine.s.pending:
                    break
        finally:
            self._committing_action_plan = False


    def _descent_choices(self, views):
        """우물가의 '내려갈 방법을 정한다' 하나를, 지금 바로 할 수 있는 하강 방법 선택지로 바꿉니다.

        밧줄+쐐기(또는 등반 장비)가 있으면 안전한 밧줄 하강이 먼저, 맨손 하강은 판정·추락 위험을 함께 보여 줍니다.
        방법·조건·판정은 build_descent_plan(원본 장면 2 행동)을 그대로 씁니다."""
        if self.engine.s.room != "well_side" or not any(view.id == "ws_descend" for view in views):
            return views
        if getattr(self, "_committing_action_plan", False):      # 고른 방법을 실행하는 중에는 원래 행동(ws_descend)이 필요
            return views
        ready = [row for row in build_descent_plan(self).get("methods", []) if row["satisfied"]]
        if not ready:
            return views
        ready.sort(key=lambda row: row["risk"] != "none")          # 안전한 방법 먼저
        hero = self.engine.hero
        rows = []
        for view in views:
            if view.id != "ws_descend":
                rows.append(view)
                continue
            for method in ready:
                check = method.get("check")
                text, label = "", method["label"]
                if check:
                    mod, name = self.engine.check_mod(hero, self.engine.best_option(hero, check))
                    text = f"{name} DC {check['dc']}, {hero.name} {mod:+d}"
                    label += " (실패하면 추락)"
                rows.append(ChoiceView("descend:" + method["id"], label, [], "", text))
        return rows


    def _needs_roll(self, choice_id):
        ch = self.content.choices.get(choice_id, {})
        return bool(ch.get("check")) or choice_id.startswith(("cmb:attack:", "cmb:cast:", "cmb:holy:", "cmb:escape", "cmb:unarmed:", "cmb:subdue:"))
