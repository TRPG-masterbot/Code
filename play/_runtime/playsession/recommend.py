"""추천 선택지 생성·적용과 퀘스트 일지."""
from playsession.base import *  # noqa: F401,F403  (상수·도우미·import를 원래 파일과 똑같이 씀)


class RecommendMixin:

    def cancel_recommendations(self):
        """새 입력·이동 뒤에는 이전 턴의 추천을 생성하거나 적용하지 않습니다."""
        self._recommendation_cancel.set()
        self._pending_recommendation = None
        self._active_recommendation_job_id = None
        self._recommendation_epoch += 1


    def take_recommendation_job(self):
        """본문을 표시한 뒤 UI가 실행할 선택적 추천 작업을 한 번만 가져갑니다.

        호출과 결과 반영은 세션 잠금 안에서, generate_recommendations는 잠금
        밖에서 실행합니다. 작업은 생성에 필요한 사본만 가지며 게임을 바꾸지 않습니다.
        """
        job, self._pending_recommendation = self._pending_recommendation, None
        return job if job is not None and not job["cancel_event"].is_set() else None


    def generate_recommendations(self, job):
        """저장된 본문에 붙일 추천을 생성하며 세션 상태에는 쓰지 않습니다."""
        cancelled = job["cancel_event"]
        if cancelled.is_set():
            return {"called": False, "reason": "cancelled", "wall_seconds": 0.0}
        started = time.perf_counter()
        result = {"called": True, "reason": "generated", "seconds": 0.0}
        current_stage("recommendations", detail="다음 선택지 생성", npc_name=job.get("speaker"))
        try:
            value = self.api["generate_followup_question"](
                job["payload"], job["reply"], history=job["history"], cancel_event=cancelled)
            if not isinstance(value, dict):
                raise ValueError("추천 생성 결과 형식이 올바르지 않습니다.")
            result.update(value)
        except Exception as error:
            if cancelled.is_set() or isinstance(error, self.api.get("OutputStreamCancelled", ())):
                result.update(reason="cancelled")
            else:
                result.update(reason="error", error=repr(error))
        result["wall_seconds"] = time.perf_counter() - started
        if cancelled.is_set():
            result["reason"] = "cancelled"
        current_stage("recommendations", detail="다음 선택지 생성 종료", status=result["reason"],
                      elapsed_seconds=result["wall_seconds"], error=result.get("error"))
        return result


    def apply_recommendations(self, job, result):
        """같은 턴·인물일 때만 늦게 도착한 추천을 화면과 저장 이력에 반영합니다."""
        # 부적합한 이전 작업은 화면뿐 아니라 새 게임의 진단 기록도 바꾸지 않습니다.
        if (job.get("applied") or not job.get("job_id")
                or job.get("job_id") != self._active_recommendation_job_id
                or job.get("game_id") != self._game_id or job.get("history_epoch") != self._history_epoch
                or job["cancel_event"].is_set() or job["epoch"] != self._recommendation_epoch
                or job["revision"] != self.revision or job["speaker"] != self.npc
                or job["room"] != self.engine.s.room):
            return False
        record = next((row for row in reversed(self.turn_records)
                       if row["turn_id"] == job.get("diagnostic_turn_id")), None)
        if record is not None:
            for source, target in (("seconds", "followup_seconds"), ("wall_seconds", "followup_wall_seconds")):
                value = result.get(source)
                if type(value) in (int, float) and math.isfinite(value):
                    record["timing"][target] = value
            record["recommendations"] = {key: deepcopy(result[key]) for key in
                ("called", "reason", "suggestions", "recommendation_options", "text", "input_tokens", "output_tokens", "error")
                if key in result}
        job["applied"] = True
        self._active_recommendation_job_id = None
        rows, seen = [], set()
        values = result.get("recommendation_options")
        if not isinstance(values, list):
            values = result.get("suggestions")
        if not isinstance(values, list):
            values = [result.get("text", "")]
        offered = {row.get("id") for row in (job.get("payload") or {}).get("available_actions", [])
                   if isinstance(row, dict) and isinstance(row.get("id"), str)}
        available = {choice.id: choice for choice in self.choices()}
        if result.get("reason") not in {"error", "cancelled"}:
            for value in values:
                text = value.get("text", "") if isinstance(value, dict) else value
                if not isinstance(text, str) or not 1 <= len(text.strip()) <= 90:
                    continue
                text = text.strip()
                key = re.sub(r"[\W_]+", "", text).casefold()
                if not key or key in seen or self._asked_recently(text, job["player_message"]):
                    continue
                option = {"label": text, "text": text, "source": "model"}
                if isinstance(value, dict):
                    option["kind"] = value.get("kind", "dialogue")
                    action_id = value.get("action_id")
                    if action_id:
                        # 모델이 본 선택지와 지금 가능한 엔진 행동이 모두 일치해야 실행합니다.
                        if not isinstance(action_id, str) or action_id not in offered or action_id not in available:
                            continue
                        # 실제 실행과 다른 모델 문구를 버튼에 표시하지 않습니다.
                        option.update(action_id=action_id, model_text=text,
                                      label=available[action_id].label, text=available[action_id].label)
                        key = action_id
                        if key in seen:
                            continue
                rows.append(option)
                seen.add(key)
                if len(rows) >= job["count"]:
                    break
            if not rows:
                result = {**result, "reason": "invalid_or_repeated_question"}
        self.refresh_suggestions(rows, player_message=job["player_message"])
        history = self.histories.get(job["speaker"], [])
        for record in reversed(history):
            if record.get("role") == "assistant" and record.get("memory_turn") == job["memory_turn"]:
                record["suggestions"] = [row["text"] for row in rows]
                break
        try:
            self.api["save_dialogue_history"](self.memory_session, job["speaker"], history)
        except Exception as error:
            result = {**result, "history_save_error": repr(error)}
        self.debug["후속 질문"] = deepcopy(result)
        self.debug["추천"] = deepcopy(rows)
        self.debug.setdefault("호출 수", {})["generate_followup_question"] = int(bool(result.get("called")))
        timings = self.debug.setdefault("처리 시간", {})
        timings["followup_seconds"] = float(result.get("seconds", 0))
        timings["followup_wall_seconds"] = round(float(result.get("wall_seconds", 0)), 3)
        timings["recommendation_finished_after_body_seconds"] = round(time.perf_counter() - job["queued_at"], 3)
        return True


    def _asked_recently(self, text, player_message=None):
        """현재 인물에게 이미 한 말은 띄어쓰기·문장부호가 달라도 다시 추천하지 않습니다."""
        normalize = lambda value: re.sub(r"[\W_]+", "", re.sub(r"^\s*\[(?:대화|행동|이동)\]\s*", "", value)).casefold()
        previous = [row["content"] for row in self.histories.get(self.npc, [])[-12:]
                    if row.get("role") == "user" and isinstance(row.get("content"), str)]
        if player_message:
            previous.append(player_message)
        if self.messages and self.messages[-1]["role"] == "user":
            previous.append(self.messages[-1]["content"])
        target = normalize(text)
        return bool(target) and target in {normalize(value) for value in previous}


    def _suggestion_option(self, value):
        """표시 종류와 실제 전송할 원문을 나누고 행동 종류는 엔진 정의를 따릅니다."""
        option = dict(value) if isinstance(value, dict) else {"text": value, "source": "model"}
        text = re.sub(r"^\s*\[(?:대화|행동|이동)\]\s*", "", option.get("text", "")).strip()
        action_id, kind = option.get("action_id", ""), option.get("kind", "dialogue")
        if action_id:
            definition = self.content.choices.get(action_id, {})
            if action_id.startswith("move:"):
                kind = "move"
            elif action_id.startswith("meet:"):
                card = self.content.cards.get(action_id[5:], {})
                kind = "dialogue" if self._person_present(card) else "move"
            elif action_id.startswith("travel:"):
                kind = "move"
            else:
                kind = "dialogue" if action_id.startswith("talk:") or definition.get("interaction") == "talk" else "action"
        if not isinstance(kind, str) or kind not in {"dialogue", "action", "move"}:
            kind = "dialogue"
        label = option.get("label") or text
        label = re.sub(r"^\s*\[(?:대화|행동|이동|판정)\]\s*", "", label).strip()
        is_check = bool(action_id and self.content.choices.get(action_id, {}).get("check"))
        tag = "판정" if is_check else {"dialogue": "대화", "action": "행동", "move": "이동"}[kind]
        return {**option, "kind": kind, "text": text, "is_check": is_check,
                "label": "[" + tag + "] " + label}


    def refresh_suggestions(self, generated=None, player_message=None):
        """첫 만남 선택지와 현재 턴의 새 추천을 구분하고 유효한 진행 선택지를 섞습니다."""
        if self.pending or self.engine.s.combat or self.engine.s.ended:
            self.suggestions = []
            return
        choices = self.shown()
        available = {choice.id for choice in choices}
        available.update("meet:" + person["card_id"] for room in self.map_locations()
                         for person in room["npcs"] if person["can_meet"] and person["name"] != self.npc)
        used = self.engine.s.vars.get("used_suggestion_groups", [])
        rows = []
        group = None
        # 실패·생성 중인 질문은 첫 만남을 완료한 것으로 세지 않습니다.
        # 이전 저장 파일은 성공 뒤에만 사용자 행을 쌓았으므로 상태가 없으면 완료로 봅니다.
        discussed = any(row.get("role") == "user" and (row.get("dialogue_turn") or "memory_turn" in row)
                        and row.get("generation_status", "completed") == "completed"
                        for row in self.histories.get(self.npc, []))
        for option in self.content.rooms[self.engine.s.room].get("suggestions", []):
            if any(row["id"] not in self.engine.s.vars.get("request_disclosures", {})
                   for row in self._request_candidates()):
                continue
            if not self._campaign_suggestion_allowed(option):
                continue
            if option.get("npc_name") and option["npc_name"] != self.npc:
                continue
            if option.get("once_key") in used or not self.engine.cond(option.get("requires")):
                continue
            if option.get("action_id") and option["action_id"] not in available:
                continue
            if discussed and option.get("trigger") in {"first_contact", "first_offer"}:
                continue
            if group is not None and option.get("once_key") != group:
                continue
            group = option.get("once_key")
            rows.append({**option, "source": "scene"})
        fresh = list(generated or [])
        target_count = (1 if self.last_generation_seconds > 6 else 3) if fresh else 2
        candidates = self._guided_suggestions() + fresh + rows
        latest_action = ((self.last_result or {}).get("engine_delta") or {}).get("executed_action_id")
        selected, seen = [], set()
        for value in candidates:
            option = dict(value) if isinstance(value, dict) else {"label": value, "text": value, "source": "model"}
            action_id, text = option.get("action_id"), option.get("text", "")
            if not self._campaign_suggestion_allowed(option):
                continue
            if not isinstance(text, str) or not text.strip():
                continue
            if self._public_text(text) != text:
                continue
            if action_id and action_id not in available:
                continue
            if action_id and action_id == latest_action:
                continue
            if not action_id and self._asked_recently(text, player_message):
                continue
            key = action_id or re.sub(r"[\W_]+", "", text).casefold()
            if key not in seen:
                selected.append(self._suggestion_option(option))
                seen.add(key)
        # 실행하지 않은 물리 행동을 만들어 빈 칸을 채우지는 않습니다.
        self.suggestions = selected[:target_count]


    def _campaign_suggestion_allowed(self, option):
        """익명 주민 소문 고정 행동을 추천·저장된 버튼에서 제외합니다."""
        if self.engine.s.scene != 1:
            return True
        identifier = option.get("action_id", "") if isinstance(option, dict) else ""
        if identifier and not self._story_choice_allowed(identifier):
            return False
        text = option.get("text", option.get("label", "")) if isinstance(option, dict) else str(option)
        if not isinstance(text, str):
            return False
        if self._public_text(text) != text:
            return False
        named = any(name in text for name in self.npc_cards())
        return named or not (re.search(r"(?:마을\s*사람|주민들?).*(?:묻|물어|소문)", text)
                             or re.search(r"소문(?:을|\s)*\s*(?:듣|들어|들으|모으|모은|수집|알아)", text))


    def _consume_suggestions(self, selected=None):
        groups = self.engine.s.vars.setdefault("used_suggestion_groups", [])
        if selected and selected.get("once_key") and selected["once_key"] not in groups:
            groups.append(selected["once_key"])
        self.suggestions = []


    def choose_suggestion(self, index):
        """추천 버튼도 같은 사용자 입력·게임 행동 경로로 보냅니다."""
        if type(index) is not int or not 0 <= index < len(self.suggestions):
            raise ValueError("현재 표시된 선택지를 다시 골라 주세요.")
        option = dict(self.suggestions[index])
        if not self._campaign_suggestion_allowed(option):
            raise ValueError("현재 진행 순서에 맞는 선택지를 다시 골라 주세요.")
        revision_before = self.revision
        once_key = option.get("once_key")
        already_used = once_key in self.engine.s.vars.get("used_suggestion_groups", [])
        self._consume_suggestions(option)
        if option.get("action_id"):
            self.last_input_kind = "action"
            self.messages.append({"role": "user", "content": option["text"], "input_kind": "action",
                                  "action_id": option["action_id"],
                                  "speaker_id": self.engine.hero.id, "speaker": self.engine.hero.name})
            if option["action_id"].startswith("meet:"):
                self.visit_npc(option["action_id"][5:])
            else:
                self.propose(option["action_id"], direct=True)
            self.refresh_suggestions()
        else:
            try:
                self.send(option["text"], input_kind="action" if option.get("kind") in {"action", "move"} else "speech")
            except Exception:
                # 대답이 나오기 전에 실패한 순수 대화만 선택 그룹을 되돌립니다.
                # 이동·거래 등 이미 확정된 엔진 행동과 다른 그룹의 기록은 유지합니다.
                if (option.get("kind", "dialogue") == "dialogue" and once_key and not already_used
                        and self.revision == revision_before and self.retryable_dialogue_turn_id() is not None):
                    groups = self.engine.s.vars.get("used_suggestion_groups", [])
                    self.engine.s.vars["used_suggestion_groups"] = [key for key in groups if key != once_key]
                    self._failed_dialogue["suggestion_once_key"] = once_key
                raise


    def quest_journal(self):
        """시나리오에 정의된 실제 조건을 읽어 목표와 현재 단계를 보여 줍니다."""
        lines = []
        disclosed = {row["title"] for row in self.request_view()}
        for scene in self.content.scenes:
            for quest in scene.get("quest_log", {}).values():
                condition = quest.get("accepted_when")
                accepted = bool(condition) and self.engine.cond(condition)
                done_condition = quest.get("completed_when")
                done = bool(done_condition) and self.engine.cond(done_condition)
                if not self.engine.developer:
                    if quest["title"] not in disclosed:
                        continue
                    visible = quest.get("visible_when")
                    if (visible is not None and not self.engine.cond(visible)
                            or visible is None and not (accepted or done)):
                        continue
                lines.append(("✓ " if done else "진행 · " if accepted else "의뢰 · ") + quest["title"])
                lines.append(quest.get("summary", ""))
                for step in quest.get("steps", []):
                    if step.get("when") and self.engine.cond(step["when"]):
                        lines.append("  ✓ " + step["label"])
        return "\n\n".join(lines)
