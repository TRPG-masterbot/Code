"""발견·지도·이동: 발견 기록, 공개 이름 가리기, 지도 장소, 경로 이동, 현재 장면 인물."""
from playsession.base import *  # noqa: F401,F403  (상수·도우미·import를 원래 파일과 똑같이 씀)


class DiscoveryMixin:

    def _approach(self, card):
        """현재 장면에 실제로 정의된 인물 공개 행동을 찾습니다."""
        return next((row["id"] for row in self.content.choices.values()
            if row.get("room") == card.get("room") and row.get("interaction") == "talk"
            and any(effect.get("show") == card.get("id") for effect in row.get("effects", []))), None)


    def nearby_npcs(self):
        return [(person["label"], person["card_id"]) for person in self.visible_people()]


    def _discovery(self):
        """발견은 저장된 사실이며 모델 발언이나 플레이어의 추측으로 추가하지 않습니다."""
        return self.engine.s.vars.setdefault("discovery", {"rooms": [], "npcs": [], "paths": {}})


    def _update_discovery(self, choice_id=None):
        """방문·공개 카드·실행된 시나리오 주석만 발견 기록에 반영합니다."""
        record = self._discovery()
        rooms, people = set(record.get("rooms", [])), set(record.get("npcs", []))
        rooms.update(self.engine.s.visited)
        public = self.engine.player_known_cards(self.engine.hero.id)
        sources = [self.content.cards[cid] for cid in public if cid in self.content.cards]
        sources.extend(self.content.choices[cid] for cid in self.engine.s.done
                       if cid in self.content.choices and self.content.choices[cid].get("discover"))
        if choice_id in self.content.choices:
            sources.append(self.content.choices[choice_id])
        for source in sources:
            if npc_name(source):
                people.add(source["id"])
            annotation = source.get("discover", {})
            if isinstance(annotation, dict):
                rooms.update(rid for rid in annotation.get("rooms", []) if rid in self.content.rooms)
                self.reveal(annotation.get("actions", []))
                for cid in annotation.get("npcs", []):
                    card = self.content.cards.get(cid, {})
                    if not self._story_person_allowed(card):
                        continue
                    if (npc_name(card) and card.get("owner") == "all"
                            and card.get("reveal_after", 1) <= self.engine.s.scene
                            and (not card.get("req_flag") or card["req_flag"] in self.engine.s.flags)):
                        people.add(cid)
                        rooms.add(card["room"])
        current = self.content.rooms[self.engine.s.room]
        rooms.update(rid for rid in current.get("open_exits", []) if rid in self.content.rooms)
        paths = record.setdefault("paths", {})
        for number, destination in enumerate(self.content.exits(self.engine.s.room), 1):
            if self.engine.cond(current.get("exit_requires", {}).get(destination)):
                name = self.content.room_name(destination)
                paths[destination] = current.get("exit_labels", {}).get(destination) or (
                    name if name in current.get("look_text", "") else f"눈앞에 이어진 길 {number}")
        # 컨트롤러가 실제 공개한 소개는 여러 선택 장소를 함께 가리킬 수 있습니다.
        for identifier in self.engine.s.vars.get("campaign_introductions", {}):
            card = self.content.cards.get(identifier, {})
            if card and self._introduced(identifier):
                people.add(identifier)
                rooms.add(card["room"])
        # 현재 장면의 직접 안내 대상도 같은 공개 조건으로 확인합니다.
        progress = self.progression_context()
        target = self.npc_cards().get(progress["next_npc"], {})
        if target and self._story_person_allowed(target):
            people.add(target["id"])
            rooms.add(target["room"])
        people = {cid for cid in people if cid in self.content.cards
                  and self._story_person_allowed(self.content.cards[cid])}
        rooms = {rid for rid in rooms if self._story_room_allowed(rid)}
        record["paths"] = {rid: label for rid, label in paths.items() if self._story_room_allowed(rid)}
        record.update(rooms=sorted(rooms), npcs=sorted(people))


    def _known_npcs(self):
        return {cid for cid in (set(self._discovery().get("npcs", [])) | set(self.engine.s.shown)
                               | set(chapter_arrived_npcs(self.engine)))
                if npc_name(self.content.cards.get(cid, {}))
                and self._story_person_allowed(self.content.cards[cid])}


    def _room_label(self, room_id):
        record = self._discovery()
        if room_id in record.get("rooms", []) or room_id in self.engine.s.visited:
            return self.content.room_name(room_id)
        return record.get("paths", {}).get(room_id, "아직 알지 못하는 곳")


    def _person_label(self, card):
        return npc_name(card) if card["id"] in self._known_npcs() else "낯선 사람"


    def _public_text(self, text, *, executable_label=False):
        """화면·행동 연결에 전달할 라벨에서 미발견 고유명을 제외합니다."""
        if not isinstance(text, str):
            return text
        for name, card in self.npc_cards().items():
            if card["id"] not in self._known_npcs() and name in text:
                if card["room"] != self.engine.s.room:
                    if executable_label:
                        text = text.replace(name, "그 사람")
                        continue
                    return None
                text = text.replace(name, self._person_label(card))
        known, _ = self._public_paths()
        for room_id in self.content.rooms:
            name = self.content.room_name(room_id)
            if name in text and room_id not in self.engine.s.visited and room_id not in self._discovery().get("rooms", []):
                if room_id not in known:
                    if executable_label:
                        text = text.replace(name, "앞쪽 공간")
                        continue
                    return None
                text = text.replace(name, self._room_label(room_id))
        return text


    def _presentation_text(self, text):
        """생성용 사본에서만 미발견 고유명을 가립니다. 사건·수치·원문 기록은 보존합니다."""
        if not isinstance(text, str):
            return text
        text = present_world_observation(self.engine, text)
        public = self._public_text(text)
        if public is not None:
            return public
        for name, card in self.npc_cards().items():
            if card["id"] not in self._known_npcs():
                text = text.replace(name, "낯선 사람")
        discovered = set(self._discovery().get("rooms", [])) | set(self.engine.s.visited)
        for room_id in self.content.rooms:
            if room_id not in discovered:
                text = text.replace(self.content.room_name(room_id), self._room_label(room_id))
        return text


    def progression_options(self):
        """조건을 만족한 공개 시나리오의 다음 행동만 대화의 근거로 제공합니다."""
        available = {choice.id: choice for choice in self.choices()}
        result = []
        for option in self._guided_suggestions():
            identifier = option.get("action_id")
            if identifier:
                result.append({"id": identifier, "label": option["text"],
                    "source": {"kind": "progression", "room_id": self.engine.s.room}})
        for row in self.content.rooms[self.engine.s.room].get("suggestions", []):
            identifier = row.get("action_id")
            if (identifier in available and self.engine.cond(row.get("requires"))
                    and (not row.get("npc_name") or row["npc_name"] == self.npc)
                    and self._story_choice_allowed(identifier)):
                result.append({"id": identifier, "label": available[identifier].label,
                    "source": {"kind": "authored_scene_option", "room_id": self.engine.s.room,
                               "trigger": row.get("trigger", "")}})
        return result


    def _guided_suggestions(self):
        """공개된 선택 장소와 현재 행동을 제안하며 방문 순서는 강제하지 않습니다."""
        progress = self.progression_context()
        if self.engine.s.scene != 1:
            return []
        stage, action = progress["stage"], progress["next_action_id"]
        available = {row.id: row for row in self.choices()}
        if stage in {"optional_preparation", "well_exploration"}:
            options = []
            if self.engine.s.room == "well_side":
                local = "ws_descend" if "well_entrance_known" in self.engine.s.flags else "ws_open_well"
                if local in available:
                    options.append({"text": available[local].label, "action_id": local, "source": "progression"})
            for place in self.map_locations():
                if place["reachable"] and not place["current"] and any(
                        place["id"] == row["room_id"] for row in progress["allowed_guidance"]):
                    options.append({"text": place["name"] + "으로 간다", "action_id": "travel:" + place["id"],
                                    "source": "optional_destination"})
            return options
        if progress.get("introduction_pending"):
            return []
        alternatives = []
        if ("sq_accept_help" in self.engine.s.done or self.engine.s.vars.get("sera_help_accepted")) and self.engine.s.room != "well_side":
            if any(row["id"] == "well_side" and row["reachable"] for row in self.map_locations()):
                alternatives.append({"text": "우물가로 간다", "action_id": "travel:well_side", "source": "optional_destination"})
        if action.startswith("meet:"):
            card = self.npc_cards().get(progress["next_npc"], {})
            if self._person_present(card):
                action = self._approach(card) if self._approach(card) in available else "talk:" + card.get("id", "")
        if action not in available:
            return alternatives
        text = available[action].label
        if action.startswith("offer:"):
            text = "부탁의 내용을 듣는다"
        elif action.startswith("meet:"):
            text = josa(progress["next_npc"], "을") + " 찾아간다"
        return [{"text": text, "action_id": action, "source": "progression"}, *alternatives]


    def _public_paths(self):
        """방문·출처 안내·직접 관찰한 출구만 경로 탐색에 사용합니다."""
        record = self._discovery()
        known = {rid for rid in set(self.engine.s.visited) | set(record.get("rooms", []))
                 | set(record.get("paths", {})) | {self.engine.s.room} if self._story_room_allowed(rid)}
        # 전체 지형을 여는 조작은 보라색 개발자 이동 도구에만 둡니다.
        paths, queue = {self.engine.s.room: []}, deque([self.engine.s.room])
        while queue:
            origin = queue.popleft()
            room = self.content.rooms[origin]
            for destination in self.content.exits(origin):
                if (destination in known and destination not in paths
                        and self.engine.cond(room.get("exit_requires", {}).get(destination))):
                    paths[destination] = paths[origin] + [destination]
                    queue.append(destination)
        return known, paths


    def _travel_blocked(self):
        return bool(self.pending or self.engine.s.pending or self.engine.s.combat or self.engine.s.ended)


    def map_locations(self):
        """공개 장소와 만날 수 있는 인물만 반환하며 실제 이동은 실행하지 않습니다."""
        known, paths = self._public_paths()
        blocked = self._travel_blocked()
        locations = []
        for room_id in self.content.rooms:
            if room_id not in known:
                continue
            reachable = room_id in paths and not blocked
            people = []
            for name, card in self.npc_cards().items():
                if (card["room"] != room_id or not self._story_person_allowed(card) or (
                        card.get("owner") != "all" or card.get("reveal_after", 1) > self.engine.s.scene
                        or card.get("req_flag") and card["req_flag"] not in self.engine.s.flags
                        or card["id"] not in self._known_npcs() and room_id != self.engine.s.room)):
                    continue
                people.append({"name": self._person_label(card), "card_id": card["id"],
                               "can_meet": reachable and self.engine.npc_can_talk(card["id"])})
            locations.append({"id": room_id, "name": self._room_label(room_id), "aliases": self._place_aliases(room_id),
                              "current": room_id == self.engine.s.room, "reachable": reachable, "npcs": people})
        projected = []
        for location in locations:
            if location["id"] != "village_market":
                projected.append({**location, "native_id": location["id"]})
                continue
            for place, info in MARKET_SPACES.items():
                if not self._place_allowed(place):
                    continue
                projected.append({"id": place, "native_id": "village_market", "name": info["name"],
                    "aliases": self._place_aliases(place),
                    "current": self.current_place()["id"] == place,
                    "reachable": location["reachable"],
                    "npcs": [row for row in location["npcs"] if row["card_id"] == info["npc_id"]]})
        return projected


    def _move_local_place(self, place):
        if place not in MARKET_SPACES or self.engine.s.room != "village_market" or not self._place_allowed(place):
            raise ValueError("지금 들어갈 수 있는 장소가 아닙니다.")
        if self._travel_blocked():
            raise ValueError("현재 판정이나 전투를 먼저 마쳐 주세요.")
        if place == self.current_place()["id"]:
            return
        before = self.current_place()["id"]
        self.engine.s.vars["presentation_place"] = place
        self.npc = ""
        self._record([Event("move", "== " + MARKET_SPACES[place]["name"] + " ==",
                            {"from_place": before, "to_place": place, "native_room": "village_market"})],
                     player_input=MARKET_SPACES[place]["name"] + "으로 이동한다")
        self._auto_meet_target()


    def _auto_meet_target(self):
        """목적지에서 현재 안내 대상과 첫 만남만 연결합니다. 수락·지급은 하지 않습니다.
        방 데이터에 "meet_on_arrival": false가 있으면 연결하지 않고, 등장 문장 뒤 플레이어가 말을 걸게 둡니다."""
        if self.content.rooms[self.engine.s.room].get("meet_on_arrival") is False:
            return
        if self._travel_transit or self._travel_blocked() or any(row.get("kind") in {"check", "damage", "trap", "combat", "end"}
                for row in (self.last_result or {}).get("public_event_records", [])):
            return
        name = self.progression_context().get("next_npc")
        card = self.npc_cards().get(name, {})
        if not card or not self._person_present(card):
            local = [self.content.cards[row["card_id"]] for row in self.visible_people()
                     if row["card_id"] not in self.engine.s.shown]
            card = local[0] if len(local) == 1 else {}
        if not card or card["id"] in self.engine.s.shown or not self._can_address(card):
            return
        approach = self._approach(card)
        if approach in {row.id for row in self.choices()}:
            self.propose(approach, direct=True)


    def travel_to(self, room_id, npc_name=None):
        """공개 경로를 한 칸씩 실제 실행하고, 요청한 인물은 도착 후 접근합니다."""
        if self._travel_blocked():
            raise ValueError("현재 전투·판정·확인 대기를 먼저 마쳐 주세요.")
        room_id = "village_market:forge" if room_id == "village_market" else room_id
        locations = {row["id"]: row for row in self.map_locations()}
        destination = locations.get(room_id)
        if not destination or not destination["reachable"]:
            raise ValueError("현재 공개된 경로로 갈 수 없는 장소입니다.")
        card = next((card for card in self.npc_cards().values() if npc_name in
                     {card["id"], self._person_label(card)}), None) if npc_name else None
        if npc_name and (not card or not any(person["card_id"] == card["id"] and person["can_meet"] for person in destination["npcs"])):
            raise ValueError("그 장소에서 만날 수 있는 인물이 아닙니다.")
        native = destination.get("native_id", room_id)
        _, paths = self._public_paths()
        executed = []
        steps = paths[native]
        try:
            for index, step in enumerate(steps):
                action_id = "move:" + step
                if self._travel_blocked() or action_id not in {choice.id for choice in self.choices()}:
                    self.last_status = "이동 중 상황이 바뀌어 멈췄습니다. 현재 행동을 확인해 주세요."
                    return False
                self._travel_transit = index < len(steps) - 1
                if step == "village_market" and room_id in MARKET_SPACES:
                    self.engine.s.vars["presentation_place"] = room_id
                self.propose(action_id, direct=True)
                executed.append(action_id)
                if self._travel_blocked() or any(row.get("kind") in {"check", "damage", "trap", "combat", "end"}
                        for row in (self.last_result or {}).get("public_event_records", [])):
                    self.last_status = "이동 중 사건이 발생해 현재 장소에서 멈췄습니다."
                    return False
        finally:
            self._travel_transit = False
            self.debug["지도 이동"] = {"실행한 행동": executed, "도착": self.engine.s.room == native}
        if room_id in MARKET_SPACES and self.current_place()["id"] != room_id:
            self._move_local_place(room_id)
        if npc_name:
            if (card.get("room") != self.engine.s.room or not self.engine.eligible(card["id"])
                    or not self.engine.npc_can_talk(card["id"])):
                raise ValueError("도착 후 대화할 수 없는 상태로 바뀌었습니다.")
            choices = {choice.id for choice in self.choices()}
            approach = self._approach(card)
            talk = "talk:" + card["id"]
            action_id = approach if approach in choices else talk if talk in choices else None
            if self.npc_cards().get(self.npc, {}).get("id") == card["id"] and card["id"] in self.engine.s.shown:
                action_id = None
            elif action_id:
                self.propose(action_id, direct=True)
                executed.append(action_id)
            else:
                self.talk_to(card["id"])
            if self._travel_blocked():
                self.debug["지도 이동"] = {"실행한 행동": executed, "도착": True}
                return False
        self.debug["지도 이동"] = {"실행한 행동": executed, "도착": True, "대화 상대": self.npc}
        self.refresh_suggestions()
        self._auto_meet_target()
        return True


    def visit_npc(self, name):
        """공개 지도에서 인물을 다시 확인한 뒤 이동과 만남을 연결합니다."""
        for room in self.map_locations():
            person = next((person for person in room["npcs"] if name in {person["name"], person["card_id"]} and person["can_meet"]), None)
            if person:
                return self.travel_to(room["id"], npc_name=person["card_id"])
        raise ValueError("현재 공개된 경로로 만날 수 없는 인물입니다.")


    def visible_people(self):
        """현재 장소의 공개 조건을 통과한 사람과 실제 접근 행동만 노출합니다."""
        available = {choice.id for choice in self.choices()}
        people = []
        for name, card in self.npc_cards().items():
            if (not self._person_present(card) or not self._story_person_allowed(card)
                    or not self.engine.eligible(card["id"]) or not self.engine.npc_can_talk(card["id"])):
                continue
            approach = self._approach(card)
            people.append({"card_id": card["id"], "name": self._person_label(card), "label": self._person_label(card),
                "presence": self._presence(card),
                "approach_action": (approach if approach in available
                                    else "talk:" + card["id"] if "talk:" + card["id"] in available else None),
                "met": card["id"] in self.engine.s.shown})
        return people


    def scene_context(self):
        """엔진의 위치·관찰·인물·출구만 전달합니다. 카드 본문은 팀 입력을 통해 받습니다."""
        room = self.content.rooms[self.engine.s.room]
        aftermath = []
        for name, card in self.npc_cards().items():
            if self._person_present(card):
                status = self.engine.npc_state(card["id"])
                if not status["can_talk"]:
                    aftermath.append({"name": self._person_label(card), "status": status["status"], "hp": status["hp"]})
        place = self.current_place()
        return {"room_id": self.engine.s.room, "place_id": place["id"], "room_name": place["name"],
                "observation": self._public_text(present_world_observation(self.engine, room.get("look_text", ""), source_kind="room")) or "", "people": self.visible_people(),
                "aftermath": aftermath,
                "exits": [{"id": choice.id, "destination": self._room_label(choice.id[5:])}
                          for choice in self.choices() if choice.id.startswith("move:")]}


    def _presence(self, card):
        """이곳에 있는 인물 한 줄. 아직 만나지 않았으면 카드의 등장 문장(presence_text)으로 보여 준다."""
        text = (card.get("dialogue") or {}).get("presence_text")
        if text and card["id"] not in self.engine.s.shown:
            return text
        label = self._person_label(card)
        return label + ("이" if (ord(label[-1]) - ord("가")) % 28 else "가") + " 이곳에 있다."


    def _stranger(self, card):
        """아직 만나지 않은 인물을 부르는 말. 카드에 겉모습(appearance)이 있으면 그것, 없으면 이름(모르면 '낯선 사람')."""
        look = (card.get("dialogue") or {}).get("appearance")
        if look and card["id"] not in self.engine.s.shown:
            return look
        return self._person_label(card)


    def scene_opportunities(self, exclude_card_ids=()):
        context = self.scene_context()
        parts = [person["presence"] for person in context["people"]
                 if person["presence"] and person["card_id"] not in exclude_card_ids]
        for person in context["aftermath"]:
            label = {"dead": "숨진 채 쓰러져 있다", "unconscious": "의식을 잃고 쓰러져 있다"}.get(person["status"], "전투 중이다")
            parts.append(josa(person["name"], "는") + " " + label + ".")
        if context["exits"]:
            parts.append("이어진 길: " + " · ".join(item["destination"] for item in context["exits"]) + ".")
        return "\n\n".join(parts)
