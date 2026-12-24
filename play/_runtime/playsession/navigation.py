"""이동·만남 요청 해석: 대상·방향을 좁히고 말 거는 상대를 구분한다."""
from playsession.base import *  # noqa: F401,F403  (상수·도우미·import를 원래 파일과 똑같이 씀)


class NavigationMixin:

    def _resolve_navigation_request(self, message, locations):
        """이동 대상·방향을 먼저 좁혀 엉뚱한 합법 행동으로 대체되는 일을 막습니다.

        미공개 이름은 사용자가 직접 입력한 대상과의 일치 여부만 확인합니다.
        막혔을 때 숨은 장소 목록을 공개하거나 개발자 모드로 조건을 우회하지 않습니다.
        """
        request = _navigation_request(message)
        if request is None:
            return None
        target, direction = request["target"], request["direction"]

        def stop(reason, definition=None, candidates=()):
            blocked = {"id": (definition or {}).get("id", "navigation"), "blocked_reason": reason}
            next_id = (definition or {}).get("next_action_id")
            available = {row.id: row for row in self.choices()}
            if next_id in available:
                blocked.update(next_action_id=next_id, next_action_label=available[next_id].label)
            return {"action_id": "CLARIFY", "intent": "action", "blocked_action": blocked,
                    "target": target, "direction": direction, "candidates": list(candidates)}

        if self._travel_blocked():
            return stop("현재 전투·판정·확인 대기를 먼저 마쳐 주세요. 위치는 바꾸지 않았습니다.")
        if request.get("origin"):
            current = self.current_place()
            origin = re.sub(r"[\W_]+", "", request["origin"]).casefold()
            current_names = {"현재방", "현재장소", "이곳", "여기", "지금있는곳", "지금장소", "지금방"}
            current_names.update(re.sub(r"[\W_]+", "", re.sub(r"\([^)]*\)", "", name)).casefold()
                for name in [current["name"], self.content.room_name(self.engine.s.room), *self._place_aliases(current["id"])])
            if origin not in current_names:
                return stop("입력한 출발지가 현재 장소와 다릅니다. 현재 지도에서 이동할 목적지를 확인해 주세요.")
        available = {row.id for row in self.choices()}
        known_people = {person["card_id"] for place in locations for person in place["npcs"] if person["can_meet"]}
        role_targets = [card for name, card in self.npc_cards().items() if card["id"] in known_people
                        and any(re.sub(r"\s+", "", target) == re.sub(r"\s+", "", alias)
                                for alias in [name, *public_roles(card)])]
        if direction == "meet" or direction == "travel" and role_targets:
            targets = [card for name, card in self.npc_cards().items()
                       if target == name or target.endswith(" " + name)]
            targets = list({card["id"]: card for card in [*targets, *role_targets]}.values())
            if len(targets) == 1:
                card = targets[0]
                legal = any(person["card_id"] == card["id"] and person["can_meet"]
                            for room in locations for person in room["npcs"])
                if legal:
                    local = "talk:" + card["id"]
                    identifier = local if self._person_present(card) and local in available else "meet:" + card["id"]
                    return {"action_id": identifier, "intent": "action", "target": target, "direction": direction}
            return stop("지금 그 인물을 찾아가 대화할 수 없습니다. " + self.progression_context()["summary"])
        if direction != "travel":
            # '아래로 내려간다'는 방 이름과 비슷한 아무 이동이 아니라 현재의 하강 행동입니다.
            marker = {"down": "내려", "up": "올라|기어오", "enter": "들어", "exit": "나간|나갑|나가"}[direction]
            base = re.sub(r"(?:의)?\s*(?:아래|밑|위|안쪽|안|내부)\s*$", "", target).strip()
            matches = []
            for definition in self.content.choices.values():
                if not re.search(marker, definition.get("label", "")):
                    continue
                score = max(_navigation_target_score(base, definition.get("target", "")),
                            _navigation_target_score(base, definition.get("label", ""))) if base else 1
                if score and (base or definition.get("room") == self.engine.s.room):
                    matches.append((definition, score))
            local = [(row, score) for row, score in matches if row.get("room") == self.engine.s.room]
            pool = local or matches
            if pool:
                best = max(score for _, score in pool)
                pool = [row for row, score in pool if score == best]
                legal = [row for row in pool if row["id"] in available]
                if len(legal) == 1:
                    return {"action_id": legal[0]["id"], "intent": "action", "target": target,
                            "direction": direction, "candidates": [row["id"] for row in pool]}
                if len(pool) == 1:
                    definition = pool[0]
                    if definition.get("room") != self.engine.s.room:
                        reason = "그 행동은 현재 장소에서 할 수 없습니다. " + self.progression_context()["summary"]
                    elif not self._story_choice_allowed(definition["id"]):
                        reason = self.progression_context()["summary"]
                    else:
                        reason = definition.get("blocked_reason") or "현재 조건에서 실행할 수 없는 행동입니다. 장비·실행 조건을 확인해 주세요."
                    return stop(reason, definition)
                return stop("방향은 확인했지만 방법이 여러 가지입니다. 현재 가능한 행동에서 방법을 골라 주세요.",
                            candidates=[row["id"] for row in pool])
            # 들어가기·나가기는 같은 이름의 공개 방으로 이동하는 표현일 수도 있습니다.
            if direction not in {"enter", "exit"}:
                return stop("현재 장소에서 그 방향으로 실행할 행동을 확인할 수 없습니다. 가능한 행동에서 대상을 골라 주세요.")

        # 내부 이름도 비교하되 반환·안내는 공개된 지도 후보에 한정합니다.
        names = {rid: self.content.room_name(rid) for rid in self.content.rooms if rid != "village_market"}
        names.update({rid: row["name"] for rid, row in MARKET_SPACES.items()})
        # 전체 지명(3) > 등록된 동일 장소 별칭(2) > 이름 일부(1).
        # 현재 장소도 동일하게 비교하므로 우물가에서 '우물'을 입력해도 광장으로
        # 되돌리지 않습니다. 잠긴 높은 점수의 목적지를 낮은 점수로 대체하지 않습니다.
        scored = [(rid, max(_navigation_target_score(target, name),
            2 if any(_navigation_target_score(target, alias) == 3 for alias in self._place_aliases(rid)) else 0))
            for rid, name in names.items()]
        scored = [(rid, score) for rid, score in scored if score]
        if not scored:
            return stop("이동할 목적지를 확인할 수 없습니다. 지도에서 목적지를 골라 주세요.")
        best = max(score for _, score in scored)
        targets = [rid for rid, score in scored if score == best]
        public = {row["id"]: row for row in locations}
        legal = [rid for rid in targets if rid in public and public[rid]["reachable"]]
        if len(targets) == 1 and len(legal) == 1:
            room = public[legal[0]]
            if room["current"]:
                return stop("이미 그 장소에 있습니다. 현재 가능한 행동이나 대화 대상을 골라 주세요.")
            return {"action_id": "travel:" + legal[0], "intent": "action", "target": target,
                    "direction": direction, "candidates": targets}
        onward = [rid for rid in legal if not public[rid]["current"]]
        if not onward:
            return stop("지금은 그 목적지로 이동할 수 없습니다. " + self.progression_context()["summary"])
        labels = [public[rid]["name"] for rid in legal]
        return stop("목적지가 여러 곳과 겹칩니다. 지도에서 정확한 장소를 골라 주세요."
                    + ("\n\n공개된 후보: " + " · ".join(labels) if labels else ""), candidates=legal)


    def _explicit_public_navigation(self, message, locations):
        """명확한 만남·이동 선언의 공개 이름을 현재 지도 ID로 연결합니다.

        이름과 ID는 공개 지도에서만 가져옵니다. 질문·복합 행동·모호한 대상은
        이 경로가 결정하지 않으며 기존 의도 해석과 엔진 조건 검사를 유지합니다.
        """
        if self._travel_blocked() or _question_form(message):
            return None
        text = message.strip()
        if text.startswith("**") and text.endswith("**"):
            text = text[2:-2].strip()
        text = text.rstrip(".!。！").strip()
        lead = r"(?:(?:나는|내가|저는|제가|우리는|우리가|일행은|일행이|그럼|그러면|이제|먼저|일단|다시|직접)\s+)*"
        go = _TRAVEL_GO
        travel = r"(?:" + go + r"|이동한다|이동합니다|이동하겠다|이동하겠습니다|이동할게요|향한다|향합니다|향하겠습니다)"
        meet = r"(?:만난다|만납니다|만나요|만나겠다|만나겠습니다|만나볼게요|이야기한다|이야기합니다|대화한다|대화합니다|말을\s*건다|말을\s*겁니다)"
        meeting = r"(?:" + meet + r"|(?:만나러|찾으러|이야기하러|대화하러|말을\s*걸러)\s*" + travel + r"|찾아\s*" + go + r"|" + travel + r")"
        matches = []
        for room in locations:
            if not room["reachable"]:
                continue
            for person in room["npcs"]:
                if not person["can_meet"] or person["name"] == self.npc:
                    continue
                role = ""
                titles = {role, role.split()[-1] if role else ""} - {""}
                title = (r"(?:(?:" + "|".join(re.escape(value) for value in sorted(titles)) + r")\s+)?") if titles else ""
                pattern = (lead + title + re.escape(person["name"]) + r"(?:님)?\s*(?:을|를|에게|한테|께|와|과)?\s*" + meeting)
                if re.fullmatch(pattern, text):
                    matches.append("meet:" + person["card_id"])
            if not room["current"]:
                pattern = lead + re.escape(room["name"]) + r"\s*(?:으로|로|에|까지|쪽으로)?\s*" + travel
                if re.fullmatch(pattern, text):
                    matches.append("travel:" + room["id"])
        matches = list(dict.fromkeys(matches))
        return {"action_id": matches[0], "intent": "action", "offer_id": "", "blocked_action_id": ""} if len(matches) == 1 else None


    def _addressed_person(self, message):
        """다른 인물을 화제로 삼는 말과, 그 인물에게 직접 말 거는 선언을 구별합니다."""
        text = message.strip().strip("*").strip()
        if re.search(r"(?:만나러|찾아|이야기하러|대화하러|말을\s*걸러).*"
                     r"(?:간다|갑니다|가요|가겠|갈게|가본|가봅|가볼|이동|향한|향합)", text):
            return None  # 찾아가는 선언은 발견된 경로를 실제로 이동한 뒤 만납니다.
        for name, card in self.npc_cards().items():
            target = re.escape(name) + r"(?:\s*(?:님|씨))?"
            if imperative_action_request(message) and re.search(target + r"\s*(?:에게|한테|께)\s*", text):
                return name, card
            # 조사 뒤의 목적어도 허용합니다. '할빅에 대해'라는 화제와 직접 수신자는 구분합니다.
            address = (target + r"\s*(?:에게|한테|께|와|과)\s*(?:[^.!?。！？\n]{0,120}?)"
                       r"(?:말을\s*(?:건|걸|겁)|대화(?:한|하겠|할)|이야기(?:한|하겠|할)|질문(?:한|하겠|할)|물어(?:본|보겠|볼)|묻(?:는|겠|습니다))")
            vocative = r"^" + target + r"\s*[,，!！:]"
            if re.search(address, text) or re.search(vocative, text):
                return name, card
        return None


    def _can_address(self, card):
        """모델 호출 전에 현재 장소·공개·생존·대화 조건을 함께 확인합니다."""
        return bool(self._person_present(card) and self._story_person_allowed(card)
                    and self.engine.eligible(card["id"]) and self.engine.npc_can_talk(card["id"]))


    def _changes_location(self, identifier):
        """일반 이동 ID와 분기 효과의 방 변경까지 같은 실행 경계로 취급합니다."""
        if identifier.startswith(("move:", "travel:", "meet:")):
            return True

        def contains_enter(value):
            if isinstance(value, dict):
                return isinstance(value.get("enter"), str) or any(contains_enter(child) for child in value.values())
            return isinstance(value, list) and any(contains_enter(child) for child in value)

        return contains_enter(self.content.choices.get(identifier, {}))


    def named(self, message, identifier, locations):
        """모델이 고른 이동·만남 ID가 입력에서 마지막으로 말한 목적지와 같은지 확인합니다."""
        names = {}
        for room in locations:
            # 현재·막힌 장소도 이름은 세어, 마지막에 말한 곳이 그곳이면 이동하지 않습니다.
            key = "travel:" + room["id"] if room["reachable"] and not room["current"] else "place:" + room["id"]
            names[key] = [room["name"], *self._place_aliases(room["id"])]
            for person in room["npcs"]:
                if person["can_meet"]:
                    names["meet:" + person["card_id"]] = [person["name"]]
        if identifier not in names:
            return False
        text = re.sub(r"\s+", "", message)
        spans = []
        for key, labels in names.items():
            for label in labels:
                word = re.sub(r"\s+", "", label)
                for found in re.finditer(re.escape(word), text):
                    spans.append((found.start(), found.end(), key))
        # '우물 광장' 안의 '우물'처럼 더 긴 이름 속 짧은 이름은 따로 세지 않습니다.
        spans = [span for span in spans if not any(
            other[0] <= span[0] and span[1] <= other[1] and other[1] - other[0] > span[1] - span[0]
            for other in spans)]
        if not spans:
            return False
        last = max(spans, key=lambda span: span[1])
        return last[2] == identifier
