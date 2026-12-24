"""턴별 진단 기록: 실제 전달·생성·엔진 결과의 공개 필드를 한 턴에 한 번 복사한다."""
from playsession.base import *  # noqa: F401,F403  (상수·도우미·import를 원래 파일과 똑같이 씀)


class DiagnosticsMixin:

    def _refresh_diagnostics_meta(self, backend=None):
        """출력 연결이 실제로 확인한 모델·GPU 정보를 복사 기록에도 보존합니다."""
        metadata = {}
        read_metadata = self.api.get("diagnostics_metadata") if self.api else None
        if callable(read_metadata):
            try:
                value = read_metadata()
                if isinstance(value, dict):
                    metadata = deepcopy(value)
            except Exception:
                pass  # 진단 정보 조회 실패 때문에 기존 게임 처리를 중단하지 않습니다.
        if isinstance(backend, dict):
            runtime = metadata.get("runtime_info")
            request_runtime = backend.get("runtime_info")
            metadata.update(deepcopy(backend))
            if isinstance(runtime, dict) and isinstance(request_runtime, dict):
                metadata["runtime_info"] = {**deepcopy(runtime), **deepcopy(request_runtime)}
        details = metadata.get("model_details")
        details = details if isinstance(details, dict) else {}
        for key, value in (("model", metadata.get("model")),
            ("code_sha256", metadata.get("source_sha256")),
            ("output_version", metadata.get("output_version")),
            ("model_digest", metadata.get("model_digest", metadata.get("digest"))),
            ("quantization", metadata.get("quantization") or details.get("quantization_level"))):
            if isinstance(value, str):
                self.diagnostics_meta[key] = value
        runtime = metadata.get("runtime_info")
        if isinstance(runtime, dict):
            previous = self.diagnostics_meta.get("runtime_info")
            self.diagnostics_meta["runtime_info"] = {
                **(deepcopy(previous) if isinstance(previous, dict) else {}), **deepcopy(runtime)}
            if isinstance(runtime.get("gpu"), str):
                self.diagnostics_meta["gpu"] = runtime["gpu"]
        return metadata


    def _record_turn_diagnostics(self, kind, message, payload, result, started, *,
                                 route_debug=None, blocks=None, error=None, history=None):
        """실제 전달·생성·엔진 결과의 공개 필드만 한 턴에 한 번 복사합니다.

        카드 원문이나 전체 입력 payload를 다시 수집하지 않습니다. 검색 근거는
        팀 I3가 반환한 목록만 사용하고, 미측정 시간·토큰을 0으로 추정하지 않습니다.
        """
        payload = payload if isinstance(payload, dict) else {}
        result = result if isinstance(result, dict) else {}
        if getattr(self, "_collecting_purchase_receipts", False) and kind == "action":
            # 개별 거래의 상태·장부는 보관하지만 화면에는 뒤의 합산 영수증만 표시합니다.
            result = {**result, "text": "", "blocks": [], "response_origin": "transaction_unit_record"}
            blocks = []
        handoff = payload.get("input_handoff", payload)
        handoff = handoff if isinstance(handoff, dict) else {}
        route = dict(route_debug if isinstance(route_debug, dict) else self._active_route_diagnostics or {})
        if isinstance(self._current_input_before, dict):
            route.setdefault("input_before", deepcopy(self._current_input_before))
        measured = handoff.get("input_metrics") or {}
        measured = measured if isinstance(measured, dict) else {}
        number = lambda value: value if type(value) in (int, float) and math.isfinite(value) else None
        stages = result.get("stage_metrics", getattr(error, "stage_metrics", None))
        stages = stages if isinstance(stages, list) else []
        stage_rows = [{key: deepcopy(row[key]) for key in
            ("seconds", "load_seconds", "prompt_seconds", "decode_seconds", "input_tokens",
             "output_tokens", "done_reason", "generation_limit", "stage")
            if key in row and isinstance(row[key], (str, int, float, bool, type(None)))}
            for row in stages if isinstance(row, dict)]
        for copied, original in zip(stage_rows, (row for row in stages if isinstance(row, dict))):
            if isinstance(original.get("request_options"), dict):
                copied["request_options"] = {key: value for key, value in original["request_options"].items()
                    if key in {"num_ctx", "num_predict", "sample", "temperature", "top_p", "top_k", "seed", "thinking", "structured_response"}
                    and isinstance(value, (str, int, float, bool, type(None)))}
            if isinstance(original.get("validation"), dict):
                copied["validation"] = deepcopy(original["validation"])
            # 받은 검색 결과 전체와 각 요청에서 실제로 사용한 자료를 구분합니다.
            # 자유 대화의 첫 요청은 새 검색 원문을 사용하지 않아 빈 목록입니다.
            if isinstance(original.get("text"), str):
                copied["text"] = original["text"]
            if isinstance(original.get("messages"), list):
                copied["messages"] = [{"role": row["role"], "content": row["content"]}
                    for row in original["messages"] if isinstance(row, dict)
                    and row.get("role") in {"system", "user", "assistant"}
                    and isinstance(row.get("content"), str)]
            if isinstance(original.get("provided_sources"), list):
                copied["provided_sources"] = [{key: deepcopy(row.get(key, (row.get("metadata") or {}).get(key)))
                    for key in ("label", "source", "card_id", "title", "page", "score", "text")
                    if isinstance(row.get(key, (row.get("metadata") or {}).get(key)), (str, int, float, bool, type(None)))}
                    for row in original["provided_sources"] if isinstance(row, dict)]
        durations = [number(row.get("seconds")) for row in stage_rows]
        # 형식 재작성과 의미 대조는 다른 작업입니다. 두 번째 요청이라는 이유만으로
        # 모두 형식 교정 시간으로 합치지 않습니다.
        repairs = [number(row.get("seconds")) for row in stage_rows
                   if row.get("stage") in {"format_repair", "source_rebuild"}]
        meaning_checks = [number(row.get("seconds")) for row in stage_rows
                          if row.get("stage") == "semantic_review"]
        generation = number(result.get("generation_seconds"))
        if generation is None and durations and all(value is not None for value in durations):
            generation = sum(durations)
        repair = (sum(repairs) if repairs and all(value is not None for value in repairs)
                  else number(result.get("format_repair_seconds")))
        meaning_seconds = (sum(meaning_checks) if meaning_checks and all(value is not None for value in meaning_checks)
                           else number(result.get("meaning_review_seconds")))
        sources, counts = [], {}
        context = handoff.get("retrieved_context")
        groups = (("rules", "rules"), ("scenarios", "scenarios"))
        if not isinstance(context, dict):
            context = handoff.get("retrieval") or {}
            groups = (("rule_results", "rules"), ("scenario_results", "scenarios"))
        for key, label in groups:
            rows = context.get(key) if isinstance(context, dict) else None
            counts[label] = len(rows) if isinstance(rows, list) else None
            for row in rows if isinstance(rows, list) else []:
                if not isinstance(row, dict):
                    continue
                meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
                sources.append({name: deepcopy(row.get(name, meta.get(name))) for name in
                    ("source", "card_id", "title", "page", "score", "text")
                    if isinstance(row.get(name, meta.get(name)), (str, int, float, bool, type(None)))})
        versions = result.get("versions", getattr(error, "versions", None)) or {}
        backend = result.get("backend", getattr(error, "backend", None)) or {}
        versions = versions if isinstance(versions, dict) else {}
        backend = self._refresh_diagnostics_meta(backend if isinstance(backend, dict) else {})
        for key, value in (("model", backend.get("model")),
            ("code_sha256", versions.get("output_code_sha256")),
            ("output_version", versions.get("output_version", backend.get("output_version"))),
            ("model_digest", backend.get("model_digest", backend.get("digest"))),
            ("quantization", backend.get("quantization") or
                (backend.get("model_details") or {}).get("quantization_level"))):
            if isinstance(value, str):
                self.diagnostics_meta[key] = value
        if isinstance(backend.get("options"), dict):
            self.diagnostics_meta["options"] = {key: value for key, value in backend["options"].items()
                if key in {"temperature", "top_p", "top_k", "num_ctx", "num_predict", "seed", "repeat_penalty", "sample", "thinking"}
                and isinstance(value, (str, int, float, bool, type(None)))}
        state = self.rag_state()
        public_state = {key: deepcopy(state[key]) for key in
            ("scene", "current_room", "inventory", "gold_cp", "money", "hero", "combat") if key in state}
        controller_event = payload.get("controller_event")
        event = (controller_event if isinstance(controller_event, dict) else self.last_result or {}) if kind == "action" else {}
        delta = event.get("engine_delta") or {}
        public_delta = {key: deepcopy(delta[key]) for key in
            ("executed_action_id", "executed_action_ids", "room_before", "room_after", "method_index",
             "gold_cp_change", "inventory_changes", "hp_change", "engine_pending") if key in delta}
        raw_guard = result.get("response_guard", getattr(error, "guard_report", None))
        guard = ({key: deepcopy(raw_guard[key]) for key in
            ("status", "valid", "errors", "warnings", "repaired", "checks", "reason", "issues", "hard_issues", "scope",
             "protected_fact_validation", "protected_fact_fallback") if key in raw_guard}
            if isinstance(raw_guard, dict) else None)
        turn_started = number(route.get("_turn_started"))
        if turn_started is None:
            turn_started = started
        def token_total(key):
            value = number(result.get(key))
            values = [number(row.get(key)) for row in stage_rows]
            return value if value is not None else (sum(values) if values
                and all(item is not None for item in values) else None)
        def prompt_messages(value):
            if not isinstance(value, list):
                return None
            return [{"role": row["role"], "content": row["content"]} for row in value
                if isinstance(row, dict) and row.get("role") in {"system", "user", "assistant", "tool"}
                and isinstance(row.get("content"), str)]
        input_trace = handoff.get("input_trace") or {}
        input_trace = input_trace if isinstance(input_trace, dict) else {}
        upstream = handoff.get("upstream_handoff") or {}
        upstream = upstream if isinstance(upstream, dict) else {}
        query = result.get("retrieval_query", getattr(error, "retrieval_query", input_trace.get("retrieval_query")))
        reply_to = result.get("reply_to", getattr(error, "reply_to", None))
        if isinstance(reply_to, dict):
            reply_to = {key: value for key, value in reply_to.items()
                if key in {"role", "text", "content", "speaker_id", "speaker"}
                and isinstance(value, (str, type(None)))}
        elif not isinstance(reply_to, str):
            reply_to = None
        actor = payload.get("actor_context") or {}
        active_npc = ({key: actor[key] for key in ("name", "card_id", "speaker_id")
                       if isinstance(actor.get(key), str)} if isinstance(actor, dict) else None)
        actual_options = (stage_rows[-1].get("request_options") if stage_rows else None)
        attempted_options = result.get("request_options", getattr(error, "request_options", None))
        if isinstance(attempted_options, dict):
            actual_options = {key: value for key, value in attempted_options.items()
                if key in {"num_ctx", "num_predict", "sample", "temperature", "top_p", "top_k", "seed",
                           "thinking", "think", "structured_response", "repeat_penalty"}
                and isinstance(value, (str, int, float, bool, type(None)))}
        if actual_options is None and isinstance(backend.get("options"), dict):
            actual_options = deepcopy(self.diagnostics_meta.get("options"))
        next_id = self.turn_records[-1]["turn_id"] + 1 if self.turn_records else 1
        self.turn_records.append({"turn_id": next_id, "request_id": current_request_id(), "kind": kind,
            "input": {"text": route.get("_player_input", message), "request": message,
                      "kind": "action" if kind == "action" else self.last_input_kind or "speech",
                      "npc_name": payload.get("npc_name", self.npc if kind == "dialogue" else ""),
                      "original_player_input": input_trace.get("original_player_input", handoff.get("player_input")),
                      "retrieval_query": query if isinstance(query, str) else None,
                      "upstream_player_input": upstream.get("player_input"),
                      "retry_of_turn_id": route.get("retry_of_turn_id")},
            "status": "error" if error is not None else "completed",
            "timing": {"search_seconds": number(measured.get("search_seconds")),
                "handoff_seconds": number(measured.get("handoff_seconds")),
                "input_seconds": number(route.get("seconds")),
                "input_pipeline_seconds": number(measured.get("total_seconds")),
                "classification_seconds": number(route.get("classification_seconds")),
                "mapper_seconds": number(route.get("mapper_seconds")),
                "generation_seconds": generation, "modelgen_seconds": durations[0] if durations else None,
                "repair_seconds": repair, "meaning_review_seconds": meaning_seconds,
                "total_seconds": round(time.perf_counter() - turn_started, 6)},
            "tokens": {"input": token_total("input_tokens"), "output": token_total("output_tokens")},
            "stage_metrics": stage_rows, "sources_count": counts, "sources_public": sources,
            "prompt_trace": {"messages": prompt_messages(result.get("messages", getattr(error, "messages", None))),
                "context_messages": prompt_messages(result.get("context_messages", getattr(error, "context_messages", None))),
                "draft_messages": prompt_messages(result.get("draft_messages", getattr(error, "draft_messages", None))),
                "review_messages": prompt_messages(result.get("review_messages", getattr(error, "review_messages", None))),
                "reply_to": reply_to, "retrieval_query": query if isinstance(query, str) else None,
                "active_npc": active_npc, "phase": (payload.get("dialogue_state") or {}).get("phase"),
                "history_roles": [row["role"] for row in history if isinstance(row, dict)
                    and row.get("role") in {"user", "assistant"}] if isinstance(history, list) else None,
                "model": backend.get("model"), "options": deepcopy(actual_options)},
            "versions": {key: versions[key] for key in ("output_code_sha256", "system_prompt_sha256", "output_version",
                                                       "opening_lines_sha256", "output_policy_sha256", "conversation_prompt_sha256")
                         if isinstance(versions.get(key), str)},
            "output": {"raw": result.get("raw_text", getattr(error, "raw_response", None)),
                "draft": result.get("draft_text", getattr(error, "draft_response", None)),
                "shown": result.get("text") if error is None or blocks is not None else None,
                "blocks": deepcopy(blocks if blocks is not None else result.get("blocks", []))
                          if error is None or blocks is not None else [],
                "guard": guard, "response_origin": result.get("response_origin"),
                "model_generated": result.get("model_generated"),
                "protected_fact_validation": deepcopy(result.get("protected_fact_validation")),
                "protected_fact_fallback": bool((result.get("response_guard") or {}).get("protected_fact_fallback")),
                "meaning_review": deepcopy(result.get("meaning_review", getattr(error, "meaning_review", None))),
                "error": {"code": type(error).__name__, "message": str(error),
                          "validation": deepcopy(getattr(error, "guard_report", None)),
                          "attempts": deepcopy(getattr(error, "validation_attempts", None))} if error is not None else None},
            "engine": {"event_id": event.get("event_id"),
                "executed_action_ids": deepcopy(event.get("executed_action_ids", [])),
                "outcome": deepcopy(event.get("outcome")),
                "delta": public_delta or None, "state_after": public_state,
                "rolls": [{key: deepcopy(row["data"][key]) for key in
                    ("actor", "char", "side", "roll", "rolls", "mod", "total", "dc", "ac", "success", "hit", "crit", "critical", "mode",
                     "ability", "skill", "tool", "developer_override", "developer_forced_outcome", "natural_success")
                    if key in row["data"]} for row in event.get("public_event_records", [])
                    if row.get("kind") == "check" and isinstance(row.get("data"), dict)]}})
        try:
            enrich_turn(self, self.turn_records[-1], payload, route, event, result)
        except Exception as diagnostic_error:
            self.debug["진단 확장 오류"] = repr(diagnostic_error)
            self.turn_records[-1]["diagnostics_error"] = {
                "type": type(diagnostic_error).__name__, "message": str(diagnostic_error)}
        self._capture_developer_checkpoint(f"{next_id} · " + str(message)[:65])
