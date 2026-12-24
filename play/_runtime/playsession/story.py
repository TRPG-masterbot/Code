"""이야기 진행: 목적 안내, 인물 소개 공개, 진행 조건, 공개 카드·미전달 지식 등록."""
from playsession.base import *  # noqa: F401,F403  (상수·도우미·import를 원래 파일과 똑같이 씀)


class StoryMixin:

    def _campaign_dialogues(self):
        """공개 카드와 실제 표시된 NPC 직접 발언을 구분합니다. 이전 저장본도 호환합니다."""
        completed = set(self.engine.s.vars.get("campaign_dialogues", [])) & CONVERSATION_MILESTONES
        for history in self.histories.values():
            spoken_before = set()
            for row in history:
                if (row.get("role") != "assistant" or row.get("knowledge_only") is True
                        or row.get("generation_status", "completed") != "completed"):
                    continue
                for block in row.get("blocks") or [row]:
                    if (isinstance(block, dict) and block.get("kind") == "speech"
                            and block.get("speaker_id") in CONVERSATION_MILESTONES
                            and str(block.get("text", block.get("content", ""))).strip()):
                        identifier = block["speaker_id"]
                        milestone = row.get("conversation_milestone")
                        if milestone is True or milestone is None and identifier in spoken_before:
                            completed.add(identifier)
                        spoken_before.add(identifier)
        return completed


    def progression_context(self):
        """현재 목적과 공개된 선택지를 안내합니다. 준비 시설의 방문 순서는 정하지 않습니다."""
        state, cards = self.engine.s, self.npc_cards()
        stage = pending_stage(state, self._campaign_dialogues())
        briefed = bool(state.vars.get("halvik_briefing_completed")
            or "hh_accept" in state.vars.get("request_disclosures", {})
            or "hh_accept" in state.done or state.vars.get("quest_accepted"))
        details = {
            "sera_request": ("세라의 가족 수색", "세라의 사정을 듣고 수색을 도울지 결정하세요.", "세라", "sq_accept_help"),
            "sera_doll": ("세라가 맡기는 인형", "수락한 수색을 위해 세라가 맡기는 인형과 용도를 확인하세요.", "세라", "sq_take_doll"),
            "halvik_visit": ("수색과 마을에 관한 이야기", "우물을 바로 살펴보거나, 마을의 사정을 더 알고 싶다면 촌장 할빅과 이야기할 수 있습니다.", "할빅", "meet:scn-s1-npc-halvik"),
            "halvik_request": ("마을의 사정과 탐사 부탁", "할빅에게 마을의 사정이나 부탁의 내용을 물어볼 수 있습니다. 의뢰 수락은 별개입니다.", "할빅", "offer:hh_accept"),
            "optional_preparation": ("조사와 탐사 준비", "대장간·여관·우물가 중 필요한 곳을 선택하세요. 구매와 숙박은 선택입니다.", "", ""),
            "well_exploration": ("우물 조사", "우물 입구를 살피고 필요한 준비를 확인하세요. 메라와의 대화는 선택입니다.", "", "ws_open_well"),
            "exploration": ("실종자와 물길 조사", "현재 장소에서 확인한 길과 단서를 따라 조사하세요.", "", ""),
        }
        title, summary, name, action = details[stage]
        if stage == "sera_request" and not any(row["request_id"] == "sq_accept_help" for row in self.request_view()):
            action = "offer:sq_accept_help"
        if stage in {"optional_preparation", "well_exploration"}:
            # 도착한 장소의 첫 만남은 유지하되, 그 인물과 대화해야만 다른 시설이
            # 열리는 구조는 사용하지 않습니다.
            current = cards.get(self.npc, {})
            local = next((card for card in cards.values() if self._person_present(card)
                          and self._story_person_allowed(card)), {})
            card = current if current and self._person_present(current) else local
            name = npc_name(card) if card else ""
            if stage == "optional_preparation" and card and card["id"] not in state.shown:
                action = self._approach(card) or ""
        next_card = cards.get(name, {})
        next_room = self._person_place(next_card) if next_card else state.room
        guidance = []
        for optional in ("그란", "오단", "메라"):
            card = cards.get(optional, {})
            if card and self._introduced(card["id"]):
                place = self._person_place(card)
                guidance.append({"room_id": place,
                    "room_name": MARKET_SPACES[place]["name"] if place in MARKET_SPACES else self.content.room_name(place),
                    "npc_name": optional, "purpose": "optional_preparation", "optional": True})
        if not guidance and next_card:
            guidance = [{"room_id": next_room, "room_name": self.content.room_name(next_card["room"]),
                         "npc_name": name, "purpose": "information" if name == "할빅" else "investigation",
                         "optional": name == "할빅"}]
        accepted = "sq_accept_help" in state.done or state.vars.get("sera_help_accepted")
        if accepted and not any(row["room_id"] == "well_side" for row in guidance):
            guidance.append({"room_id": "well_side", "room_name": self.content.room_name("well_side"),
                             "purpose": "investigation", "optional": True})
        if stage == "optional_preparation":
            places = list(dict.fromkeys(row["room_name"] for row in guidance))
            summary = "알아낸 장소 중 필요한 곳을 선택하세요: " + " · ".join(places) + ". 구매와 숙박은 선택입니다."
        goal = "현재 질문에 먼저 답하고, 공개된 조사와 준비 선택지 중 필요한 도움만 안내한다. 방문 순서나 구매·숙박을 강제하지 않는다."
        if stage == "sera_request":
            goal = "남편과 딸의 수색을 부탁하는 사정을 설명한다. 수락 전 인형이 전달됐다고 말하지 않는다."
        elif stage == "sera_doll":
            goal = "인형을 수색에 맡기는 용도와 조건을 설명한다. 실제 전달은 엔진 기록을 따른다."
        elif self.npc == "세라":
            goal = "가족 수색에 관한 질문에 답한다. 마을에 관해 더 알고 싶으면 소개된 촌장 할빅과 이야기할 수 있다고 선택 사항으로 안내한다."
        elif self.npc == "할빅" and chapter_arrived_npcs(self.engine).get("scn-s1-npc-halvik"):
            goal = ("뒤따라 내려온 할빅으로서 지금 장면의 일을 돕는다. 처음 의뢰·선금 이야기를 다시 꺼내지 않는다. "
                    "speaker_profile.limitations의 지금 장면 태도를 따르고, 털어놓은 기록이 없으면 추궁받기 전까지 숨긴 일을 먼저 말하지 않는다.")
        elif self.npc == "할빅":
            goal = "마을 사정과 부탁을 설명한다. 다른 주민·시설 안내는 엔진이 따로 표시하므로 대사에서 새로 꺼내지 않는다. 소개와 의뢰 수락·선금 지급을 구분한다."
        elif self.npc == "그란":
            goal = "현재 장비·재고·수리·가격에 관해 응대한다. 구매는 선택이며 다른 인물을 먼저 만나야 한다고 하지 않는다."
        elif self.npc == "오단":
            goal = "여관의 숙박·휴식과 들은 소문에 관해 응대한다. 숙박은 선택이며 다른 시설 방문 순서를 정하지 않는다."
        elif self.npc == "메라":
            goal = "우물지기로서 아는 범위에서 질문에 답한다. 입구 개방·하강 완료는 엔진 기록을 따르며 본인과의 대화를 필수 준비로 만들지 않는다."
        pending = bool(next_card and not self._introduced(next_card["id"]) and not self._person_present(next_card))
        if state.ended:
            title = "여정 종료" if str(state.ended).startswith("campaign_") else "모험 중단"
            summary = ("여정을 마쳤습니다. 기록을 확인하거나 새 여정을 시작하세요."
                       if str(state.ended).startswith("campaign_") else
                       "모험이 끝났습니다. 새 여정을 시작하거나 개발자 기록에서 이전 선택을 복구할 수 있습니다.")
            name, action, next_room, guidance, pending = "", "", state.room, [], False
            goal = "확정된 결말을 유지한다. 추가 조사나 새로운 의뢰를 안내하지 않는다."
        improvised = getattr(self, "_improvising", None)
        if improvised:
            goal = ("플레이어가 선택지에 없는 행동(improvised_action)을 시도했다. 그 시도와 결과를 GM 서술(narration) 블록으로 먼저 짧게 쓰고, 이어서 현재 NPC가 있으면 그 반응 대사를 쓴다. "
                    "소지품·돈·HP·위치·의뢰·판정 기록은 바뀌지 않으므로 획득·지급·부상·사망·이동이 일어났다고 말하지 않는다. "
                    "NPC는 죽거나 쓰러지지 않고 성격대로 반응한다(거절, 경계, 분노, 말리기 등). 보수·선금은 의뢰 기록에 있는 금액만 말한다. "
                    "GM 서술은 GM의 평서문(~한다)으로 쓰고, NPC의 말투나 대사를 서술 안에 옮겨 적지 않는다. 자료에 없는 무기·갑옷·장비를 지어내지 않는다. "
                    "NPC의 반응 대사는 마을 사정이나 부탁 설명으로 돌아가지 않고 이번 행동에 대한 반응만 말한다.")
            attacks = getattr(self, "_attacks", 0)
            if attacks == 1:
                goal += " 플레이어가 이 NPC를 처음 공격했다. NPC는 크게 경계하며 한 번 더 그러면 내쫓겠다고 경고한다."
            elif attacks >= 2:
                # 내쫓기는 엔진이 이번 응답 직후 실제로 이동시키므로 이동을 서술해도 됩니다.
                goal += (" 플레이어가 이 NPC를 거듭 공격했다. NPC는 대화를 끊고 플레이어를 이 장소에서 내쫓는다. "
                         "서술로 밀려나는 모습을, 대사로 당장 나가라는 말을 쓴다. 이 내쫓김은 엔진이 실제로 실행한다.")
        return {"stage": stage, "title": title, "summary": summary, "next_step": summary,
                "improvised_action": improvised or "",
                "player_story_actions": deepcopy(state.vars.get("story_actions", [])[-6:]),
                "next_npc": name, "next_action_id": action, "next_room_id": next_room,
                "response_goal": goal, "allowed_guidance": guidance, "reference_required": False,
                "introduction_pending": pending, "first_contact_guidance": False,
                "halvik_briefed": briefed, "optional_npcs": [row["npc_name"] for row in guidance if row.get("optional") and row.get("npc_name")],
                "optional_visits": bool(accepted)}


    def _story_room_allowed(self, room_id):
        if self.engine.s.scene != 1 or room_id == self.engine.s.room:
            return True
        # 데이터에서 '이름만으로 알 수 있는 이웃'으로 표시한 곳은 진행 조건 없이 공개합니다.
        if any(room_id in self.content.rooms[rid].get("open_exits", []) for rid in self.engine.s.visited):
            return True
        if room_id in {"well_side", "shaft_upper"}:
            # 마른 우물은 이미 눈앞에 있습니다. 수색 수락 뒤의 물리적 접근에
            # 촌장 방문·탐사 의뢰 수락·메라 대화 조건을 덧붙이지 않습니다.
            return ("sq_accept_help" in self.engine.s.done or self.engine.s.vars.get("sera_help_accepted"))
        owners = ROOM_INTRODUCTIONS.get(room_id, ())
        return not owners or any(self._introduced(identifier) for identifier in owners)


    def _story_person_allowed(self, card):
        if self.engine.s.scene != 1:
            return True
        # 명시적 개발자 이동을 한 현장은 조사할 수 있습니다. 모드를 켰다는
        # 이유만으로 다른 장소의 인물까지 일반 선택지에 노출하지는 않습니다.
        if self.engine.developer and self._person_present(card):
            return True
        if card.get("id") == "scn-s1-npc-mera" and self._person_present(card):
            return True  # 우물가에 실제 있는 인물은 그곳에서 직접 발견할 수 있습니다.
        return self._introduced(card["id"]) if card.get("id") in NPC_STAGE else True


    def _introduced(self, identifier):
        """원본 인물을 이미 만났거나, 현재 진행에서 실제로 소개를 들었는지 읽습니다."""
        record = self.engine.s.vars.get("campaign_introductions", {}).get(identifier, {})
        return (identifier not in INTRODUCTION_SOURCES or identifier in self.engine.s.shown
                or isinstance(record, dict) and record.get("origin") == "controller_disclosure"
                and (record.get("source_npc_id") == INTRODUCTION_SOURCES[identifier]
                     or identifier in OBSERVATION_INTRODUCTIONS.get(record.get("source_action_id"), ())
                     and record.get("source_kind") == "engine_observation"
                     and record.get("source_action_id") in self.engine.s.done
                     and record.get("source_room_id") == self.content.choices.get(record.get("source_action_id"), {}).get("room")
                     and record.get("source_room_id") in self.engine.s.visited
                     and record.get("performer_id") == self.engine.hero.id)
                and record.get("target_npc_id") == identifier)


    def _record_introductions(self, blocks):
        """호환용 진입점. 생성 대사의 이름만으로 경로를 해금하지 않습니다."""
        return None


    def _display_place_introductions(self, targets, source_name, provenance, silent=False):
        """소개를 화면에 먼저 표시한 뒤 같은 대상·출처를 공개 원장에 기록합니다.
        silent면 표시 없이 장소만 열고, 나중의 일반 소개 때 대사를 한 번 보여 줍니다."""
        records = self.engine.s.vars.get("campaign_introductions", {})
        targets = [target for target in targets if not self._introduced(target["id"])
                   or not silent and (records.get(target["id"]) or {}).get("silent")]
        if not targets:
            return ""
        if silent:
            for target in targets:
                records = self.engine.s.vars.setdefault("campaign_introductions", {})
                records[target["id"]] = {"origin": "controller_disclosure", **deepcopy(provenance), "silent": True,
                    "target_npc_id": target["id"], "room_id": self._person_place(target)}
            self._update_discovery()
            return ""
        lines = []
        for target in targets:
            place = self._person_place(target)
            place_name = MARKET_SPACES[place]["name"] if place in MARKET_SPACES else self.content.room_name(place)
            lines.append(npc_name(target) + " · " + place_name + "\n" + INTRODUCTION_CONTENT.get(target["id"], ""))
        text = "**" + source_name + "의 안내**\n\n" + "\n\n".join(lines)
        if len(targets) > 1:
            text += "\n\n방문 순서는 자유이며 장비 구매와 숙박은 선택입니다."
        index = len(self.messages)
        npc_source = provenance.get("source_kind") == "npc"
        if npc_source:
            # 확정 결과 영수증과 안내 대사를 시각적으로 구분합니다. 이 문장은
            # 원본 카드를 낭독한 것이 아니라 사용자가 지정한 소개 목적 데이터입니다.
            text = " ".join(INTRODUCTION_SPEECH.get(target["id"], INTRODUCTION_CONTENT.get(target["id"], "")) for target in targets)
            if len(targets) > 1:
                text += " 필요한 곳부터 둘러보시오."
        self.messages.append({"role": "assistant", "speaker": source_name if npc_source else "",
                              "speaker_id": provenance.get("source_npc_id") if npc_source else None,
                              "kind": "speech" if npc_source else "narration", "content": text,
                              "response_origin": "controller_disclosure"})
        for target in targets:
            record = {"origin": "controller_disclosure", **deepcopy(provenance),
                "target_npc_id": target["id"], "room_id": self._person_place(target), "message_index": index,
                "stage": pending_stage(self.engine.s, self._campaign_dialogues()),
                "event_id": (self.last_result or {}).get("event_id")}
            self.engine.s.vars.setdefault("campaign_introductions", {})[target["id"]] = record
            self.audit.append({"kind": "controller_disclosure", "text": text, "data": deepcopy(record)})
        self._update_discovery()
        return text


    def _publish_next_introduction(self, speaker, silent=False):
        """세라는 촌장을 권유하고, 촌장은 실제 사정 설명 뒤 선택 시설을 함께 소개합니다.
        silent면 대사 없이 장소만 지도에 엽니다."""
        source = self.npc_cards().get(speaker, {})
        state = self.engine.s
        if state.scene != 1 or not source or not self._can_address(source) or self._travel_blocked():
            return ""
        if getattr(self, "_improvising", None):
            # 즉흥 행동(때리기 등) 직후에는 안내를 붙이지 않고 다음 평범한 대화로 미룹니다.
            return ""
        if source["id"] == "scn-q1-npc-sera" and not (
                ("sq_accept_help" in state.done or state.vars.get("sera_help_accepted"))
                and ("sq_take_doll" in state.done or "got_rina_doll" in state.flags)):
            return ""
        if source["id"] == "scn-s1-npc-halvik":
            accepted = (state.vars.get("halvik_briefing_completed")
                        or "hh_accept" in state.done or state.vars.get("quest_accepted"))
            heard = "hh_accept" in state.vars.get("request_disclosures", {})
            # 장소는 부탁을 들은 때 열고, 안내 대사는 수락한 뒤에만 보여 줍니다.
            if not (accepted or silent and heard):
                return ""
        targets = [self.content.cards[target] for target, owner in INTRODUCTION_SOURCES.items()
                   if owner == source["id"] and target in self.content.cards]
        return self._display_place_introductions(targets, speaker,
            {"source_kind": "npc", "source_npc_id": source["id"]}, silent=silent)


    def _publish_observed_introduction(self, action_id):
        """실제 조사 완료 뒤 준비 정보가 가리킨 장소만 공개하는 helper 연결점입니다."""
        event = self.last_result or {}
        definition = self.content.choices.get(action_id, {})
        delta = event.get("engine_delta") or {}
        executed = event.get("executed_action_ids", [])
        if (action_id not in OBSERVATION_INTRODUCTIONS or event.get("confirmed") is not True
                or action_id not in executed or delta.get("executed_action_ids") != executed
                or action_id not in self.engine.s.done or self._travel_blocked()
                or self.engine.s.room != definition.get("room")
                or delta.get("room_before") != self.engine.s.room or delta.get("room_after") != self.engine.s.room):
            return ""
        rows = self.engine.s.log[-len(executed):] if executed else []
        if ([row.get("choice") for row in rows] != executed
                or any(row.get("actor") not in (None, self.engine.hero.id) for row in rows)):
            return ""
        targets = [self.content.cards[identifier] for identifier in OBSERVATION_INTRODUCTIONS[action_id]
                   if identifier in self.content.cards]
        return self._display_place_introductions(targets, self.current_place()["name"] + " 조사",
            {"source_kind": "engine_observation", "source_action_id": action_id,
             "source_room_id": self.engine.s.room, "performer_id": self.engine.hero.id})


    def _story_choice_allowed(self, identifier):
        if identifier.startswith("npc:attack:"):
            card = self.content.cards.get(identifier[len("npc:attack:"):], {})
            if card and (not self._person_present(card) or not self._story_person_allowed(card)):
                return False
        definition = self.content.choices.get(identifier, {})
        owner = self.npc_cards().get(definition.get("target_npc")) or next((person for person in self.npc_cards().values()
            if identifier in (person.get("dialogue") or {}).get("action_ids", [])), None)
        if owner and (not self._person_present(owner) or not self._story_person_allowed(owner)):
            return False
        place = self.current_place()["id"]
        if self.engine.s.room == "village_market":
            if (identifier in {"mk_smith", "mk_goods"} or identifier.startswith("buy:")) and place != "village_market:forge":
                return False
            if identifier in {"mk_innkeeper", "mk_rest"} and place != "village_market:inn":
                return False
        card = next((card for card in self.npc_cards().values()
                     if identifier in {self._approach(card), "talk:" + card["id"], "meet:" + card["id"]}), None)
        if card and not identifier.startswith("meet:") and not self._person_present(card):
            return False
        if self.engine.s.scene != 1:
            return True
        if identifier in EARLY_AMBIENT_ACTIONS:
            return False
        if identifier.startswith("travel:"):
            return self._place_allowed(identifier[7:])
        if identifier.startswith("move:"):
            return self._story_room_allowed(identifier[5:])
        # 입구 조사와 하강은 원본 엔진의 장소·입구·장비 조건을 따릅니다.
        # 메라/대장간/여관 방문 여부를 추가 선행 조건으로 붙이지 않습니다.
        definition = self.content.choices.get(identifier, {})
        if definition.get("interaction") == "accept" and identifier not in self.engine.s.vars.get("request_disclosures", {}):
            return False
        return not card or (self._story_person_allowed(card)
            and (identifier.startswith("meet:") or self._person_present(card)))


    def _action_respondent(self, identifier):
        """행동의 기존 대상·인물별 action_ids에서 실제 응답 주인을 읽습니다."""
        definition = self.content.choices.get(identifier, {})
        direct = self.npc_cards().get(definition.get("target_npc"))
        if direct:
            return direct
        owners = [card for card in self.npc_cards().values()
                  if identifier in (card.get("dialogue") or {}).get("action_ids", [])]
        return owners[0] if len(owners) == 1 else {}


    def _public_card_event_text(self, event):
        """이번 사건에서 실제로 공개한 카드 부분만 반환합니다."""
        card = self.content.cards.get(event.data.get("id"), {})
        if (event.kind != "card" or not card or card.get("kind") == "secret"
                or not card.get("player_text")
                or self.engine.hero.id not in self.engine.s.shown.get(card.get("id"), [])
                or "known_by" in event.data and self.engine.hero.id not in event.data["known_by"]):
            return ""
        # _view_text의 조건부 문장을 다시 전체 player_text로 확장하지 않습니다.
        # 지연 공개 part 사건은 known_by가 없으며 기존 shown 권한을 사용합니다.
        return event.text.strip() if isinstance(event.text, str) else ""


    def _register_disclosure_obligations(self, events, choice_id):
        """실제로 공개된 카드만 미전달 지식으로 보관합니다. 검색 후보는 등록하지 않습니다."""
        respondents = (self.last_result or {}).get("reply_speakers", [])
        owner = self.content.cards.get(respondents[0]["speaker_id"], {}) if len(respondents) == 1 else {}
        for event in events:
            if event.kind != "card":
                continue
            card = self.content.cards.get(event.data.get("id"), {})
            public_text = self._public_card_event_text(event)
            if not public_text or card.get("kind") in {"npc", "desc"}:
                continue
            identifier = str((self.last_result or {}).get("event_id")) + ":disclosure:" + card["id"]
            if any(row["id"] == identifier for row in self.disclosure_obligations):
                continue
            text = card["player_text"]
            row = {"id": identifier, "source_card_id": card["id"], "source_action_id": choice_id,
                "speaker_id": owner.get("id"), "kind": card.get("kind", "knowledge"), "status": "pending",
                "public_text": present_world_observation(self.engine, public_text, source_kind="card", source_id=card["id"]), "original_public_text": text,
                "semantic_verified": False, "display_message_index": None}
            self.disclosure_obligations.append(row)
            self.disclosure_state[identifier] = {"status": "pending", "source_card_id": card["id"]}
