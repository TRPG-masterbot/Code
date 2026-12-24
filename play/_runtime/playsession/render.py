"""현재 행동 결과를 이야기로 표현하고, 생성 실패 시 확정 결과를 보존한다."""
from playsession.base import *  # noqa: F401,F403  (상수·도우미·import를 원래 파일과 똑같이 씀)


class RenderMixin:

    def _render_action_result(self, narratives, player_input, choice_id, movement_scene=False):
        """현재 행동을 표현하고 생성 실패 시 실제 공개된 확정 결과를 보존합니다."""
        if movement_scene:
            # 도착은 이미 엔진이 실행했습니다. 다시 이야기로 생성해 목적지를
            # 되돌리거나, 주변 NPC의 대사·플레이어의 다음 결정을 추가하지 않습니다.
            # 정식 첫 만남은 이 호출 뒤 _auto_meet_target의 기존 대화 경로가 담당합니다.
            place = self.current_place()
            people = self.visible_people()
            actor = self.engine.hero.name
            final = ord(actor[-1]) - ord("가") if actor else -1
            particle = "은" if 0 <= final < 11172 and final % 28 else "는"
            text = actor + particle + " " + place["name"] + "에 도착했다."
            # 새로 만들어 낸 장면과 이미 실행된 공개 관찰은 구분합니다.
            # 방의 관찰·on_enter 사건·첫 등장 안내를 버리면 버섯/물길/문 같은
            # 다음 행동의 근거가 사라집니다. 이번 엔진 사건과 현장 관찰만 보존하고,
            # 지식 카드 전문을 NPC가 방금 말한 대사로 바꾸지는 않습니다.
            observations, displayed_entry_says = [], {}
            observation = self.scene_context().get("observation", "")
            if observation:
                observations.append(observation)
            for row in (self.last_result or {}).get("public_event_records", []):
                raw_observation = row.get("text") if row.get("kind") == "say" else (row.get("data") or {}).get("arrival_hook") if row.get("kind") == "scene_cue" else None
                if isinstance(raw_observation, str) and raw_observation:
                    public = self._presentation_text(present_world_observation(self.engine, raw_observation,
                        source_kind="action", source_id=choice_id)).strip()
                    if public and public not in observations:
                        observations.append(public)
                    if row.get("kind") == "say" and public:
                        displayed_entry_says[raw_observation] = public
            if self.content.rooms[self.engine.s.room].get("scene") == 3:
                for row in narratives:
                    card = self.content.cards.get(row.get("source_card_id"), {})
                    public = row.get("public_text")
                    if (row.get("kind") != "card" or card.get("kind") in {"secret", "desc", "npc"}
                            or not isinstance(public, str) or not public.strip()):
                        continue
                    text_part = self._presentation_text(present_world_observation(self.engine, public,
                        source_kind="card", source_id=card["id"])).strip()
                    if text_part and text_part not in observations:
                        observations.append(text_part)
            if observations:
                text += "\n\n" + "\n\n".join(observations)
            # 직전 장소에서 함께 있던 사람(뒤따라오는 동행)은 도착할 때마다 다시 알리지 않습니다.
            before = set(self.engine.s.vars.get("people_here", []))
            self.engine.s.vars["people_here"] = [person["card_id"] for person in people]
            # 이번 턴에 합류 카드가 공개된 사람은 '이곳에 있다' 대신 그 카드의 등장 서술을 보여 줍니다.
            arrived = chapter_arrived_npcs(self.engine)
            fresh = {row.get("source_card_id"): row.get("public_text") for row in narratives if row.get("kind") == "card"}
            if people:
                for person in people:
                    if person["card_id"] in before:
                        continue
                    source = arrived.get(person["card_id"])
                    intro = fresh.get(source)
                    if isinstance(intro, str) and intro.strip():
                        text += "\n\n" + self._presentation_text(present_world_observation(self.engine, intro,
                            source_kind="card", source_id=source)).strip()
                        continue
                    if person["label"] not in "\n".join(observations):
                        text += "\n\n" + person["presence"]
            blocks = [{"kind": "narration", "speaker_id": None, "speaker": "", "text": text}]
            self.messages.append({"role": "assistant", "kind": "narration", "speaker": "",
                                  "content": text, "response_origin": "confirmed_movement"})
            # 이 장소에 도착한 화면 위치. '대화를 이어간다'가 이 장소에서 일어난 일만 보게 합니다.
            previous = (self.engine.s.vars.get("arrival") or {}).get("room")
            self.engine.s.vars["arrival"] = {"room": self.engine.s.room, "index": len(self.messages) - 1, "from": previous}
            # 내쫓은 인물의 대화 거부는 플레이어가 이동할 때마다 한 칸씩 풀립니다.
            for record in self.engine.s.vars.get("npcs", {}).values():
                if record.get("refusing"):
                    record["refusing"] -= 1
            record_displayed_room_entry_observations(self.engine,
                (self.last_result or {}).get("public_event_records", []), choice_id=choice_id,
                displayed_says=displayed_entry_says, message_index=len(self.messages) - 1, displayed_text=text)
            payload = {"player_input": player_input, "npc_name": "", "movement_scene": True,
                "engine_result": deepcopy(self.last_result), "public_narratives": deepcopy(narratives),
                "scene_context": self.scene_context(), "confirmed_observations": observations,
                "player_snapshot": player_snapshot(self.engine)}
            result = {"text": text, "blocks": blocks, "model_generated": False,
                      "response_origin": "confirmed_movement", "stage_metrics": []}
            self.last_generation_seconds = 0.0
            self.debug["이동 결과"] = {"현재 장소": place, "실제 주변 인물": people, "본문 모델 요청": 0}
            self.last_status = place["name"] + "에 도착했습니다."
            self._record_turn_diagnostics("action", player_input, payload, result, time.perf_counter(), blocks=blocks)
            return {"generated": False, "error": None, "narrative_count": len(narratives)}
        catalogue = next((row for row in TRANSACTION_BINDINGS.get("shops", [])
            if row.get("menu_action_id") == choice_id and row.get("menu_card_id") in self.engine.s.shown
            and self._person_present(self.content.cards.get(row.get("seller_card_id"), {}))), None)
        if catalogue:
            rows = self.catalogue_rows()
            requested_items = getattr(self, "_catalogue_requested_items", None)
            if requested_items:
                rows = [row for row in rows if row["item_id"] in requested_items]
            seller_reply = None
            seller = self.content.cards.get(catalogue["seller_card_id"], {})
            if (catalogue["menu_card_id"] in (self.last_result or {}).get("revealed_card_ids", [])
                    and seller and self._can_address(seller)):
                seller_reply = {"kind": "speech", "speaker_id": seller["id"], "speaker": npc_name(seller),
                                "text": "필요한 물건을 골라보시오."}
                self.messages.append({"role": "assistant", "kind": "speech", "speaker_id": seller["id"],
                    "speaker": npc_name(seller), "content": seller_reply["text"],
                    "response_origin": "controller_shop_response"})
            lines = ["**판매 목록 · " + self.current_place()["name"] + "**"]
            for row in rows:
                stock = "제한 없음" if row["stock"] is None else str(row["stock"]) + "개"
                lines.append(row["name"] + " · " + fmt_money(row["price_cp"]) + " · 재고 " + stock)
            lines.append("상품과 수량을 골라 구매를 선언하세요. 목록 확인은 구매가 아닙니다.")
            self._controller_message("\n\n".join(lines), origin="controller_catalogue",
                payload={"catalogue": rows, "seller_response": seller_reply}, event=deepcopy(self.last_result))
            return {"generated": False, "error": None, "narrative_count": len(narratives)}
        completion = self._confirmed_result_display(choice_id)
        if completion:
            # 확정 지급·수락을 NPC에게 다시 설명시키지 않습니다. 이 화면은
            # 영수증/게임 상태 표시이며 실제 대화 이력에는 NPC 발언으로 넣지 않습니다.
            event_id = (self.last_result or {}).get("event_id")
            displayed = self.engine.s.vars.setdefault("controller_result_events", [])
            if event_id in displayed:
                return {"generated": False, "error": None, "narrative_count": len(narratives)}
            text = completion["text"]
            if not getattr(self, "_collecting_purchase_receipts", False):
                self.messages.append({"role": "assistant", "speaker": "", "kind": "narration", "content": text,
                                      "response_origin": "controller_confirmed_result"})
            displayed.append(event_id)
            introduction = "" if getattr(self, "_collecting_purchase_receipts", False) else self._publish_next_introduction(completion["speaker"])
            blocks = [{"kind": "narration", "speaker_id": None, "text": text}]
            if introduction:
                shown = self.messages[-1]
                blocks.append({"kind": shown.get("kind", "narration"), "speaker_id": shown.get("speaker_id"), "text": introduction})
            result = {"text": "\n\n".join(row["text"] for row in blocks), "blocks": blocks,
                "response_origin": "controller_confirmed_result", "model_generated": False, "stage_metrics": []}
            payload = {"npc_name": "", "engine_result": deepcopy(self.last_result),
                       "confirmed_records": completion["sources"], "receipt_details": completion["details"]}
            self._record_turn_diagnostics("action", player_input, payload, result, time.perf_counter(), blocks=blocks)
            self.last_generation_seconds = 0.0
            self.last_status = "확정된 실행 결과와 다음 안내를 표시했습니다."
            return {"generated": False, "error": None, "narrative_count": len(narratives)}
        npc = ""
        current = self.npc_cards().get(self.npc, {})
        handovers = (self.last_result or {}).get("item_handovers", [])
        allowed_cards = {current.get("id")} | {identifier for row in handovers
            if row.get("source_npc") == self.npc for identifier in row.get("knowledge_card_ids", [])}
        if (current and not movement_scene and self._person_present(current)
                and self.engine.npc_can_talk(current["id"])
                and (self.last_result or {}).get("witness_npc") == self.npc
                and all(row["kind"] in {"say", "interaction"} or row["kind"] == "card"
                        and row.get("knowledge_only") is True
                        and row.get("source_card_id") in allowed_cards for row in narratives)):
            definition = self.content.choices.get(choice_id, {})
            source = json.dumps(definition.get("source", {}), ensure_ascii=False)
            if (definition.get("target_npc") == self.npc or choice_id == "talk:" + current["id"]
                    or current["id"] in {row.get("source_card_id") for row in narratives}
                    or current["id"] in source or any(row.get("source_npc") == self.npc for row in handovers)):
                npc = self.npc
        replies = (self.last_result or {}).get("reply_speakers", [])
        if len(replies) == 1:
            npc = replies[0]["name"]
            current = self.npc_cards().get(npc, {})
        actor_context = {"name": npc, "card_id": current["id"]} if npc else {}
        definition = self.content.choices.get(choice_id, {})
        player_role = {"kind": "player", "name": self.engine.hero.name}
        participant_roles = {"performer": player_role}
        if npc:
            participant_roles["respondent"] = {"kind": "npc", "name": npc}
        if definition.get("interaction") == "accept" and definition.get("target_npc"):
            participant_roles.update(request_issuer={"kind": "npc", "name": definition["target_npc"]},
                                     request_acceptor=deepcopy(player_role))
        payload = {"player_input": player_input, "npc_name": npc, "actor_context": actor_context,
                    "allowed_speakers": self.allowed_speakers(),
                    "dialogue_state": self.dialogue_state(npc, "action"),
                   "response_mode": "npc_dialogue" if npc else "scene_dialogue",
                    "interaction_context": self.interaction_context(npc),
                    "action_kind": ("recontact" if isinstance(choice_id, str) and choice_id.startswith("talk:")
                                    else definition.get("interaction") or definition.get("operation")),
                    "participant_roles": participant_roles,
                    "movement_scene": movement_scene,
                   "public_narratives": deepcopy(narratives), "engine_result": deepcopy(self.last_result),
                    "item_handovers": deepcopy(handovers),
                    "executed_action_ids": deepcopy((self.last_result or {}).get("executed_action_ids", [])),
                    "action_subject": {"kind": "player", "name": self.engine.hero.name},
                    "engine_delta": deepcopy((self.last_result or {}).get("engine_delta")),
                   "player_snapshot": player_snapshot(self.engine), "scene_context": self.scene_context(),
                   "dialogue_affordances": self.dialogue_affordances(),
                   "progression_options": self.progression_options(),
                    # 현재 화자의 실제 발화만 넘기며 카드 열람 기록을 대사 이력으로 바꾸지 않습니다.
                    "recent_conversation": deepcopy(self.histories.get(npc, [])),
                    "place_events": self.lately() if isinstance(choice_id, str) and choice_id.startswith("talk:") else []}
        # 실제 판정·조사·전달이 끝난 턴은 인사를 들었는지와 별개로 결과 턴입니다.
        # 첫 대사 이력이 없다는 이유로 확정된 침묵을 새 인사로 덮지 않습니다.
        if definition and definition.get("interaction") != "talk":
            payload["dialogue_state"]["phase"] = "action_result"
        payload.update(self._conversation_context_fields(npc))
        payload["story_progression"] = self.progression_context()
        payload["reference_required"] = bool(payload["story_progression"]["reference_required"])
        payload["confirmed_offer"] = self._confirmed_offer(npc)
        payload["revealed_card_ids"] = deepcopy((self.last_result or {}).get("revealed_card_ids", []))
        # 화면에 아직 공개하지 않은 이름을 모델의 장면 묘사로 먼저 노출하지 않습니다.
        # 원본 RAG, 감사 기록, 영수증, 엔진 상태와 식별자는 그대로 유지합니다.
        for row in payload["public_narratives"]:
            if isinstance(row.get("text"), str):
                row["text"] = self._presentation_text(row["text"])
        event_copy = payload["engine_result"] or {}
        event_copy["public_events"] = [self._presentation_text(text)
                                       for text in event_copy.get("public_events", [])]
        for row in event_copy.get("public_event_records", []):
            if isinstance(row.get("text"), str):
                row["text"] = self._presentation_text(row["text"])
        result = None
        called = False
        started = time.perf_counter()
        try:
            # 이미 공개된 확정 관찰은 동일한 답변 검사기로 표시할 수 있는지 먼저
            # 확인합니다. NPC의 새 대사·노래처럼 생성할 내용이 있으면 None입니다.
            # 이 조회는 엔진 실행·검색·모델 호출·UI 스트림을 일으키지 않습니다.
            prepare = self.api.get("prepare_confirmed_interaction") if self.api else None
            result = prepare(deepcopy(payload)) if callable(prepare) else None
            if result is None:
                get_handoff = self.api.get("get_handoff") if self.api else None
                if not callable(get_handoff):
                    raise RuntimeError("행동 반응에도 팀 입력 JSON 연결이 필요합니다.")
                payload["input_handoff"] = deepcopy(get_handoff(player_input, self.rag_state(),
                    npc_name=npc, history=payload["recent_conversation"]))
                payload["input_handoff"] = project_scenario_handoff(payload["input_handoff"], self.engine)
                generate = self.api.get("generate_action_result") if self.api else None
                if not callable(generate):
                    raise RuntimeError("행동 결과 출력 모델이 준비되지 않았습니다.")
                called = True
                self.action_generation_calls += 1
                result = generate(deepcopy(payload))
            if not isinstance(result, dict) or not isinstance(result.get("text"), str) or not result["text"].strip():
                raise ValueError("행동 결과의 표시할 문장이 비었습니다.")
            blocks = self._append_model_response(result, npc)
            if (npc == "세라" and payload["dialogue_state"]["phase"] == "first_contact"
                    and str(result.get("response_origin", "")).startswith("prepared_opening")
                    and any(row.get("speaker_id") == current.get("id") for row in blocks)):
                # 원본에 묶인 첫 인사는 이미 실제 수색 부탁을 말한 경우입니다.
                definition = next((row for row in self._request_candidates(npc) if row["id"] == "sq_accept_help"), None)
                if definition:
                    self.engine.s.vars.setdefault("request_disclosures", {}).setdefault(definition["id"], self._request_record(definition))
            history = self.histories.setdefault(npc, [])
            if not history or history[-1].get("role") != "user" or history[-1].get("content") != player_input:
                history.append({"role": "user", "content": player_input, "input_kind": "action",
                                "speaker_id": self.engine.hero.id, "speaker": self.engine.hero.name, **self.here()})
            history.append({"role": "assistant", "content": "\n\n".join(row["text"] for row in blocks),
                            "conversation_milestone": result.get("conversation_milestone", False),
                            "blocks": deepcopy(blocks), "speaker_id": blocks[0]["speaker_id"] if len(blocks) == 1 else None,
                            "speaker": blocks[0]["speaker"] if len(blocks) == 1 else "", **self.here()})
            self.last_generation_seconds = float(result.get("generation_seconds", 0))
            self.debug["행동 결과 생성"] = {"전달 자료": payload, "출력 결과": deepcopy(result),
                "완료된 본문 모델 요청": len(result.get("stage_metrics", [])),
                "누적 행동 출력 요청": self.action_generation_calls,
                "전체 시간(초)": round(time.perf_counter() - started, 3)}
            self.last_status = (f"행동을 반영했습니다. 이야기 생성 {self.last_generation_seconds:.2f}초."
                                if called else "확정된 관찰 결과를 표시했습니다.")
            self._record_turn_diagnostics("action", player_input, payload, result, started, blocks=blocks,
                                          history=payload.get("recent_conversation"))
            return {"generated": called, "error": None, "narrative_count": len(narratives)}
        except Exception as error:
            if self.api and isinstance(error, self.api.get("OutputStreamCancelled", ())):
                self._record_turn_diagnostics("action", player_input, payload, result, started, error=error,
                                              history=payload.get("recent_conversation"))
                raise
            self.debug["행동 결과 생성"] = {"전달 자료": payload, "출력 결과": deepcopy(result),
                "생성 오류": repr(error), "guard_report": deepcopy(getattr(error, "guard_report", None)),
                "raw_response": getattr(error, "raw_response", None),
                "완료된 본문 모델 요청": len(getattr(error, "stage_metrics", [])),
                "누적 행동 출력 요청": self.action_generation_calls,
                "전체 시간(초)": round(time.perf_counter() - started, 3)}
            # 표현 실패로 이미 끝난 판정·구매를 반복하지 않습니다. 이번 사건의
            # say와 실제 공개된 카드 부분만 보존하며 GM 비밀·미공개 부분은 쓰지 않습니다.
            action_label = self.content.choices.get(choice_id, {}).get("label") or player_input.strip("*")
            facts = ["행동 반영: " + action_label, "현재 장소: " + self._room_label(self.engine.s.room)]
            event_id = (self.last_result or {}).get("event_id")
            already_displayed = next((row for row in self.messages if row.get("event_id") == event_id
                and row.get("response_origin") == "confirmed_action_summary"), None)
            if already_displayed:
                return {"generated": False, "error": repr(error), "narrative_count": len(narratives)}
            displayed_cards = {}
            for row in narratives:
                if row.get("kind") in {"say", "end"}:
                    public = row.get("text")
                elif row.get("kind") == "card":
                    card = self.content.cards.get(row.get("source_card_id"), {})
                    public = row.get("public_text") if (card.get("kind") != "secret"
                        and card.get("player_text")
                        and self.engine.hero.id in self.engine.s.shown.get(card.get("id"), [])) else None
                else:
                    public = None
                if isinstance(public, str) and public.strip():
                    text = self._presentation_text(present_world_observation(self.engine, public,
                        source_kind="card" if row.get("kind") == "card" else "action",
                        source_id=row.get("source_card_id") or choice_id)).strip()
                    if text and text not in facts:
                        facts.append(text)
                    if text and row.get("kind") == "card":
                        displayed_cards[row["source_card_id"]] = text
            delta = (self.last_result or {}).get("engine_delta") or {}
            if delta.get("gold_cp_change"):
                facts.append("현재 소지금: " + fmt_money(self.engine.s.gold_cp))
            if delta.get("hp_change"):
                facts.append(f"현재 HP: {self.engine.hero.hp}/{self.engine.hero.max_hp}")
            self.messages.append({"role": "assistant", "speaker": "", "kind": "narration",
                "content": "\n\n".join(facts), "response_origin": "confirmed_action_summary", "event_id": event_id})
            # 같은 카드의 전달 대기를 남겨 다음 대화에서 중복 표시하지 않습니다.
            displayed = []
            for obligation in self.disclosure_obligations:
                card_text = displayed_cards.get(obligation.get("source_card_id"))
                if (obligation.get("status") == "pending" and card_text
                        and obligation["id"].startswith(str(event_id) + ":disclosure:")):
                    displayed.append({"id": obligation["id"], "source_card_id": obligation["source_card_id"],
                                      "text": card_text})
            self._acknowledge_displayed_disclosures({"displayed_disclosures": displayed}, [], len(self.messages) - 1)
            fallback_result = {**(result if isinstance(result, dict) else {}), "text": "\n\n".join(facts),
                               "response_origin": "confirmed_action_summary"}
            self._record_turn_diagnostics("action", player_input, payload, fallback_result, started, error=error,
                blocks=[{"kind": "narration", "speaker_id": None, "text": "\n\n".join(facts)}],
                history=payload.get("recent_conversation"))
            self.last_status = "행동 결과를 요약해 표시했습니다. 자세한 이야기 생성은 실패했지만 다음 선택을 할 수 있습니다."
            return {"generated": False, "error": repr(error), "narrative_count": len(narratives)}
