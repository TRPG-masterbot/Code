"""NPC 대사 생성과 실패한 답변 다시 받기."""
from playsession.base import *  # noqa: F401,F403  (상수·도우미·import를 원래 파일과 똑같이 씀)


class DialogueMixin:

    def retryable_dialogue_turn_id(self):
        """실패 뒤 같은 대화·장소에 머물러 있을 때만 재시도 대상을 반환합니다."""
        failed = self._failed_dialogue
        if (not failed or self.pending or not self.turn_records
                or self.turn_records[-1]["turn_id"] != failed["turn_id"]
                or self.turn_records[-1].get("status") != "error"
                or failed["revision"] != self.revision or failed["room"] != self.engine.s.room
                or failed["npc"] != self.npc
                or failed["user_count"] != sum(row.get("role") == "user" for row in self.messages)):
            return None
        history = self.histories.get(failed["speaker"], [])
        if (not history or history[-1].get("role") != "user"
                or history[-1].get("content") != failed["message"]
                or history[-1].get("generation_status") != "failed"):
            return None
        return failed["turn_id"]


    def retry_failed_dialogue(self, expected_turn_id):
        """사용자 질문을 다시 추가하거나 엔진 행동을 재실행하지 않고 답변만 재시도합니다."""
        if type(expected_turn_id) is not int or self.retryable_dialogue_turn_id() != expected_turn_id:
            raise ValueError("현재 대화에서 실패한 답변만 다시 받을 수 있습니다.")
        failed = deepcopy(self._failed_dialogue)
        self.cancel_recommendations()
        self.last_input_kind = failed["input_kind"]
        route_debug = failed["route_debug"]
        route_debug.update(_turn_started=time.perf_counter(), _player_input=failed["message"],
            retry_of_turn_id=expected_turn_id, seconds=0.0, classification_seconds=0.0,
            mapper_seconds=0.0, model_calls=0, classification_calls=0, mapper_calls=0)
        once_key = failed.get("suggestion_once_key")
        previous_improvising = getattr(self, "_improvising", None)
        if route_debug.get("improvised"):
            self._improvising = failed["message"]
        try:
            result = self._generate_dialogue(failed["message"], failed["route"], route_debug)
        except Exception:
            if once_key and self._failed_dialogue is not None:
                self._failed_dialogue["suggestion_once_key"] = once_key
            raise
        finally:
            self._improvising = previous_improvising
        if once_key:
            groups = self.engine.s.vars.setdefault("used_suggestion_groups", [])
            if once_key not in groups:
                groups.append(once_key)
        return result


    def _generate_dialogue(self, message, route, route_debug):
        """질문은 생성 전에 보존하고, 성공한 답변만 대화 이력에 추가합니다."""
        started = time.perf_counter()
        speaker = "" if route == "RULE" else self.npc
        if speaker in self.npc_cards():
            self._notice_person(speaker)   # 대화하면 그 사람을 살피는 행동이 열린다
        history = self.histories.setdefault(speaker, [])
        retry = route_debug.get("retry_of_turn_id") is not None
        reuse = (retry and history and history[-1].get("role") == "user"
            and history[-1].get("content") == message and history[-1].get("generation_status") == "failed")
        if reuse:
            user_record = history[-1]
        else:
            user_record = {"role": "user", "content": message, "input_kind": self.last_input_kind or "speech",
                "speaker_id": self.engine.hero.id, "speaker": self.engine.hero.name, "dialogue_turn": True, **self.here()}
            history.append(user_record)
        user_record["generation_status"] = "pending"
        # 현재 질문은 payload.player_input으로 한 번 전달하고, 이력에는 그 이전 발언만 둡니다.
        captured = {"user_record": user_record, "history_before": deepcopy(history[:-1])}
        try:
            self._generate_dialogue_body(message, route, route_debug, captured)
        except Exception as error:
            user_record["generation_status"] = "completed" if captured.get("blocks") else "failed"
            self._record_turn_diagnostics("dialogue", message, captured.get("payload"),
                captured.get("result"), started, route_debug=route_debug,
                blocks=captured.get("blocks"), error=error, history=captured["history_before"])
            self._failed_dialogue = ({"turn_id": self.turn_records[-1]["turn_id"], "message": message,
                "speaker": speaker, "npc": self.npc, "room": self.engine.s.room, "revision": self.revision,
                "input_kind": self.last_input_kind or "speech", "route": route, "route_debug": deepcopy(route_debug),
                "user_count": sum(row.get("role") == "user" for row in self.messages)}
                if user_record["generation_status"] == "failed" else None)
            raise
        user_record["generation_status"] = "completed"
        self._failed_dialogue = None
        self._record_turn_diagnostics("dialogue", message, captured.get("payload"),
            captured.get("result"), started, route_debug=route_debug, blocks=captured.get("blocks"),
            history=captured["history_before"])
        if self._pending_recommendation is not None:
            self._pending_recommendation["diagnostic_turn_id"] = self.turn_records[-1]["turn_id"]


    def _generate_dialogue_body(self, message, route, route_debug, captured):
        if not self.api:
            raise RuntimeError("대화 모델이 연결되지 않았습니다.")
        started = time.perf_counter()
        speaker = "" if route == "RULE" else self.npc
        if speaker and not self._can_address(self.npc_cards().get(speaker, {})):
            raise ValueError("현재 장소에서 대화할 수 없는 상대입니다.")
        history = self.histories.setdefault(speaker, [])
        model_history = captured["history_before"]
        recommendation_history = deepcopy(model_history)
        payload = deepcopy(covered_handoff(self.api["get_handoff"], message, self.rag_state(),
            npc_name=speaker, history=model_history,
            enabled=route == "TALK" and route_debug.get("fact_scope", "world") == "world"))
        payload = project_scenario_handoff(payload, self.engine)
        if payload.get("query_coverage"):
            self.turn_needs_information = True
            route_debug["needs_information"] = True
        captured["payload"] = payload
        payload.update(response_contract="game_turn", recommendations_in_router=True, state_snapshot_complete=True,
            suggestion_count=1, turn_intent=self.turn_intent, needs_state=self.turn_needs_state,
            needs_information=bool(self.turn_needs_information))
        payload["needs_services"] = route_debug.get("needs_services") is True
        payload["fact_scope"] = route_debug.get("fact_scope", "world")
        payload["available_actions"] = [{"id": choice.id, "label": choice.label, "check": choice.check_text}
            for choice in self.choices() if not choice.id.startswith("npc:attack:")]
        payload["scene_context"] = self.scene_context()
        payload["place_events"] = self.lately()
        payload["progression_options"] = self.progression_options()
        payload["story_progression"] = self.progression_context()
        payload["reference_required"] = bool(self.turn_needs_information
            or payload["story_progression"]["reference_required"])
        payload["confirmed_offer"] = self._confirmed_offer(speaker)
        payload["player_snapshot"] = player_snapshot(self.engine)
        payload["model_state"] = model_state(self.engine, payload["player_snapshot"])
        payload["actor_context"] = ({"name": speaker, "card_id": self.npc_cards()[speaker]["id"]}
                                    if speaker in self.npc_cards() else {})
        payload["allowed_speakers"] = self.allowed_speakers()
        payload.update(self._conversation_context_fields(speaker))
        payload["dialogue_state"] = self.dialogue_state(speaker)
        payload["available_checks"] = [{"id": row.id, "label": row.label, "check": row.check_text}
            for row in self.choices() if self.content.choices.get(row.id, {}).get("check")]
        payload["response_mode"] = "rule_explanation" if route == "RULE" else "npc_dialogue" if speaker else "scene_dialogue"
        payload["interaction_context"] = self.interaction_context(speaker)
        payload["dialogue_affordances"] = self.dialogue_affordances()
        payload["input_uncertain"] = bool(route_debug.get("input_uncertain"))
        payload["state_topics"] = list(route_debug.get("state_topics", []))
        payload["reply_format"] = "natural_text"
        # 검색 순위를 유지하고 본문은 엔진이 확인한 공개 보기로 전달합니다.
        memory_hits = 0
        context_seconds = time.perf_counter() - started
        scope = payload.get("fact_scope")
        if scope in {"services", "requirements", "state"}:
            # 가능 여부·가격·수량·실행 조건은 엔진의 조회 결과입니다. 모델의
            # 그럴듯한 약속으로 바뀌지 않게 기존 시스템 정보 표시 경로를 사용합니다.
            result = {"text": self.confirmed_information(scope), "response_format": "engine_state",
                "response_origin": "confirmed_current_information", "model_generated": False,
                "generation_seconds": 0.0, "input_tokens": 0, "output_tokens": 0,
                "engine_state_topics": [scope], "stage_metrics": [], "payload": payload}
        else:
            result = self.api["generate_from_handoff"](payload, history=model_history, npc_name=speaker,
                                                      engine_result=self.last_result)
        captured["result"] = result
        current_stage("validation", detail="생성 결과와 확정 상태 표시 확인",
                      response_origin=result.get("response_origin"))
        engine_only = result.get("response_format") == "engine_state"
        state_display = ""
        explicit_state = (route_debug.get("kind") == "state" and self.turn_needs_state
            and bool(payload["state_topics"]) and all(isinstance(topic, str)
                and topic in {"money", "items", "hp", "rest", "resources"}
                for topic in payload["state_topics"]))
        if explicit_state and not engine_only and callable(self.api.get("format_confirmed_state")):
            state_display = self.api["format_confirmed_state"](payload, engine_result=self.last_result, npc_name=speaker)
        self.last_generation_seconds = result["generation_seconds"]
        slow, ending = self.last_generation_seconds > 6, self.turn_intent in {"decline", "farewell"}
        has_undisclosed = any(row["id"] not in self.engine.s.vars.get("request_disclosures", {})
                             for row in self._request_candidates(speaker))
        can_recommend = (speaker and not engine_only and not self.turn_needs_state and not ending and not has_undisclosed
                         and callable(self.api.get("generate_followup_question")))
        followup = {"called": False, "seconds": 0.0, "wall_seconds": 0.0,
                    "reason": "deferred" if can_recommend else "state_uses_engine_choices" if engine_only or self.turn_needs_state else "ending" if ending else "not_npc" if not speaker else "api_unavailable"}
        recommendations = []
        result["suggestions"] = [row["text"] for row in recommendations if not row.get("action_id")]
        turn = sum(row.get("role") == "user" for row in history)
        if not engine_only:
            blocks = self._append_model_response(result, speaker)
            captured["blocks"] = blocks
            history.append({"role": "assistant", "content": "\n\n".join(row["text"] for row in blocks),
                            "conversation_milestone": result.get("conversation_milestone", False),
                            "blocks": deepcopy(blocks), "suggestions": result["suggestions"], "memory_turn": turn,
                            "speaker_id": blocks[0]["speaker_id"] if len(blocks) == 1 else None,
                            "speaker": blocks[0]["speaker"] if len(blocks) == 1 else "", **self.here()})
        if state_display:
            # 확정 상태는 게임 시스템의 표시이며 NPC가 했던 발언으로 저장하지 않습니다.
            self.messages.append({"role": "assistant", "content": state_display, "speaker": ""})
        if engine_only:
            self.messages.append({"role": "assistant", "content": result["text"],
                                  "kind": "narration", "speaker_id": None, "speaker": ""})
        captured["user_record"]["generation_status"] = "completed"
        save_history = self.api.get("save_dialogue_history")
        if callable(save_history):
            save_history(self.memory_session, speaker, history)
        route_debug = dict(route_debug)
        route_seconds = route_debug.get("seconds", 0)
        turn_started = route_debug.pop("_turn_started", started - route_seconds)
        elapsed, total = time.perf_counter() - started, time.perf_counter() - turn_started
        timings = {"input_seconds": route_seconds, "context_seconds": round(context_seconds, 3),
            "scope_classification_seconds": route_debug.get("classification_seconds", 0),
            "action_mapper_seconds": route_debug.get("mapper_seconds", 0),
            "body_generation_seconds": result["generation_seconds"], "followup_seconds": followup.get("seconds", 0),
            "followup_wall_seconds": round(followup["wall_seconds"], 3), "dialogue_seconds": round(elapsed, 3),
            "total_seconds": round(total, 3)}
        calls = {"generate_answer": route_debug.get("model_calls", 0),
                 "get_handoff": (payload.get("query_coverage") or {}).get("call_count", 1),
                 "scope_classification": route_debug.get("classification_calls", 0),
                 "action_mapper": route_debug.get("mapper_calls", 0),
                 "add_memory_context": 0, "generate_from_handoff": int(not engine_only),
                 "body_model_generation": len(result.get("stage_metrics", [])), "generate_followup_question": int(followup["called"])}
        self.debug = {"의도 해석": route_debug, "입력·검색": payload,
            "생성": json.loads(self.api["generation_for_display"](result)), "후속 질문": followup,
            "처리 시간": timings, "호출 수": calls, "사건": self.last_result, "추천": recommendations}
        if state_display:
            self.debug["현재 상태 표시"] = state_display
        self.debug["생성"]["표시된 본문 종류"] = "엔진 상태" if engine_only else "NPC 대사"
        self.debug["생성"]["모델 초안 대체 범위"] = result.get("engine_state_topics", [])
        self.refresh_suggestions(recommendations, player_message=message)
        self.last_status = (f"전체 {total:.2f}초 / 입력 분류 {route_debug.get('classification_seconds', 0):.2f}초 / "
            f"행동 연결 {route_debug.get('mapper_seconds', 0):.2f}초 / 검색·자료 {context_seconds:.2f}초 / "
            f"답변 생성 {result['generation_seconds']:.2f}초 / 후속 질문 {followup.get('seconds', 0):.2f}초 / 기억 {memory_hits}개")
        self.revision += 1
        if can_recommend:
            self._recommendation_cancel = CancellationEvent()
            self._active_recommendation_job_id = token_urlsafe(12)
            count = 1 if slow else 2
            job_payload = deepcopy(result["payload"])
            job_payload["suggestion_count"] = count
            self._pending_recommendation = {
                "job_id": self._active_recommendation_job_id,
                "game_id": self._game_id, "history_epoch": self._history_epoch,
                "epoch": self._recommendation_epoch, "revision": self.revision,
                "speaker": speaker, "room": self.engine.s.room,
                "player_message": message, "payload": job_payload, "reply": result["text"],
                "history": recommendation_history, "memory_turn": turn, "count": count,
                "queued_at": time.perf_counter(), "cancel_event": self._recommendation_cancel}
