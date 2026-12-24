"""저장·복원: JSON 값만 저장하고 검사한 저장만 복원한다."""
from playsession.base import *  # noqa: F401,F403  (상수·도우미·import를 원래 파일과 똑같이 씀)


class SavingMixin:

    def save_data(self):
        """실행 코드 없이 JSON 값만 저장합니다. 주사위 RNG도 보존합니다."""
        return {"schema": "trpg_game_save_1", "state": _jsonable(asdict(self.engine.s)),
                "rng": _jsonable(self.engine.dice.rng.getstate()), "npc": self.npc,
                "scene_focus_explicit": self.scene_focus_explicit,
                "histories": deepcopy(self.histories), "messages": deepcopy(self.messages),
                "audit": self.audit[-200:], "revision": self.revision,
                "pending_choice": deepcopy(self.pending) if self.pending and self.pending.get("type") == "choice" else None,
                "turn_records": deepcopy(self.turn_records), "diagnostics_meta": deepcopy(self.diagnostics_meta),
                "disclosure_obligations": deepcopy(self.disclosure_obligations),
                "transaction_ledger": deepcopy(self.transaction_ledger)}


    def restore_data(self, data):
        if not isinstance(data, dict) or data.get("schema") != "trpg_game_save_1":
            raise ValueError("지원하지 않는 저장 파일입니다.")
        # 값을 모두 확인한 뒤에만 현재 게임을 바꿉니다. int 변환을 나중에 하면
        # 손상된 revision을 거절하면서 위치·대화만 이미 적용되는 문제가 생깁니다.
        revision = data.get("revision", 0)
        if type(revision) is not int or revision < 0:
            raise ValueError("저장된 변경 번호가 올바르지 않습니다.")
        obligations = deepcopy(data.get("disclosure_obligations", []))
        if not isinstance(obligations, list) or len(obligations) > 2000:
            raise ValueError("공개 내용의 전달 기록이 올바르지 않습니다.")
        seen_disclosures = set()
        for row in obligations:
            card = self.content.cards.get(row.get("source_card_id"), {}) if isinstance(row, dict) else {}
            if (not card or card.get("kind") in {"secret", "npc", "desc"} or not card.get("player_text")
                    or not isinstance(row.get("id"), str) or row["id"] in seen_disclosures
                    or row.get("status") not in {"pending", "displayed"}
                    or row.get("original_public_text") != card.get("player_text")
                    or not isinstance(row.get("public_text"), str)):
                raise ValueError("공개 내용의 원문·상태 기록이 일치하지 않습니다.")
            seen_disclosures.add(row["id"])
        saved_npc, saved_audit = data.get("npc", ""), data.get("audit", [])
        if not isinstance(saved_npc, str) or not isinstance(saved_audit, list):
            raise ValueError("대화 상대·활동 기록이 올바르지 않습니다.")
        scene_focus = data.get("scene_focus_explicit", False)
        if type(scene_focus) is not bool:
            raise ValueError("대화 대상 저장 형식이 올바르지 않습니다.")
        if not isinstance(data.get("state"), dict):
            raise ValueError("저장된 게임 상태가 올바르지 않습니다.")
        # 이전 장면3 상태는 사본에서만 이관합니다. 원본 저장 자료와 현재 게임은
        # 모든 검증이 끝나기 전까지 바꾸지 않습니다.
        raw = migrate_scene3_state(data["state"])
        if raw.get("room") not in self.content.rooms or raw.get("gold_cp", -1) < 0:
            raise ValueError("장소·금액이 올바르지 않습니다.")
        if not isinstance(raw.get("vars", {}), dict):
            raise ValueError("진행 기록이 올바르지 않습니다.")
        campaign_dialogues = raw.get("vars", {}).get("campaign_dialogues", [])
        if (not isinstance(campaign_dialogues, list)
                or any(not isinstance(value, str) or value not in CONVERSATION_MILESTONES
                       for value in campaign_dialogues)):
            raise ValueError("초반 대화 진행 기록이 올바르지 않습니다.")
        introductions = raw.get("vars", {}).get("campaign_introductions", {})
        if not isinstance(introductions, dict):
            raise ValueError("소개 완료 기록이 올바르지 않습니다.")
        for target_id, receipt in introductions.items():
            if (target_id not in INTRODUCTION_SOURCES or not isinstance(receipt, dict)
                    or receipt.get("target_npc_id") != target_id
                    or not (receipt.get("source_npc_id") == INTRODUCTION_SOURCES[target_id]
                        or receipt.get("source_kind") == "engine_observation"
                        and target_id in OBSERVATION_INTRODUCTIONS.get(receipt.get("source_action_id"), ())
                        and receipt.get("source_action_id") in raw.get("done", [])
                        and receipt.get("source_room_id") == self.content.choices.get(receipt.get("source_action_id"), {}).get("room")
                        and receipt.get("source_room_id") in raw.get("visited", [])
                        and receipt.get("performer_id") in [row.get("id") for row in raw.get("party", []) if isinstance(row, dict)])
                    or receipt.get("room_id") not in {*self.content.rooms, *MARKET_SPACES}
                    or type(receipt.get("message_index")) is not int
                    or receipt["message_index"] < 0):
                raise ValueError("소개 완료 항목이 올바르지 않습니다.")
        conversations = raw.get("vars", {}).get("campaign_dialogues", [])
        if (not isinstance(conversations, list) or any(not isinstance(value, str)
                or value not in CONVERSATION_MILESTONES for value in conversations)):
            raise ValueError("초반 대화 진행 기록이 올바르지 않습니다.")
        discovery = raw.get("vars", {}).get("discovery") if isinstance(raw.get("vars"), dict) else None
        if discovery is not None and (not isinstance(discovery, dict)
                or any(not isinstance(discovery.get(key, []), list) or any(
                    not isinstance(value, str) or value not in allowed for value in discovery.get(key, []))
                    for key, allowed in (("rooms", self.content.rooms),
                        ("npcs", {card["id"] for card in self.npc_cards().values()})))
                or not isinstance(discovery.get("paths", {}), dict)
                or any(room not in self.content.rooms or not isinstance(label, str) or len(label) > 200
                       for room, label in discovery.get("paths", {}).items())):
            raise ValueError("발견 기록이 올바르지 않습니다.")
        if not isinstance(raw.get("party"), list) or len(raw["party"]) != 1:
            raise ValueError("저장 파일에는 플레이어 캐릭터 한 명이 필요합니다.")
        char = raw["party"][0]
        if char.get("id") not in {c[0] for c in self.content.characters()}:
            raise ValueError("알 수 없는 캐릭터입니다.")
        if char.get("cls") not in {"fighter", "rogue", "cleric", "wizard"}:
            raise ValueError("알 수 없는 직업입니다.")
        if not isinstance(char.get("abilities"), dict) or set(char["abilities"]) != set(ABILITY_KO):
            raise ValueError("능력치가 올바르지 않습니다.")
        if not 0 <= char.get("hp", -1) <= char.get("hp_max", 0) or char.get("hp_max", 0) > 10000:
            raise ValueError("HP가 올바르지 않습니다.")
        inventory = raw.get("inventory", {})
        if not isinstance(inventory, dict) or any(k not in self.content.items or type(v) is not int or not 0 <= v <= 9999 for k, v in inventory.items()):
            raise ValueError("소지품이 올바르지 않습니다.")
        progress = raw.get("vars", {})
        # 장착 정보는 소유량과 일치해야 합니다. 착용과 동조는 별개이며, 실제
        # 효과는 엔진이 소유·장착·동조 조건을 모두 확인한 뒤 계산합니다.
        preview = getattr(self.content, "campaign_chapter_source", None) == "scenario_rag_preview"
        if type(char.get("shield")) is not bool:
            raise ValueError("방패의 장착 상태가 올바르지 않습니다.")
        weapons = char.get("weapons", [])
        if (not isinstance(weapons, list) or any(not isinstance(wid, str)
                or wid not in self.content.rules["weapons"] for wid in weapons)
                or len(set(weapons)) != len(weapons)
                or "mace_plus1" in weapons and (not preview or inventory.get("mace_plus1", 0) < 1)):
            raise ValueError("실제 소유·정의와 무기의 준비 기록이 일치하지 않습니다.")
        penalties = char.get("weapon_penalty", {})
        if not isinstance(penalties, dict) or ("mace_plus1" in penalties
                and (type(penalties["mace_plus1"]) is not int or penalties["mace_plus1"] != 0)):
            raise ValueError("마법 철퇴의 부식 기록이 올바르지 않습니다.")
        loadout = progress.get("magic_loadout", {})
        if not isinstance(loadout, dict) or set(loadout) - {"shield", "cloak"}:
            raise ValueError("마법 물품의 장착 슬롯이 올바르지 않습니다.")
        for slot, allowed_items in (("shield", {"shield_plus1"}),
                                    ("cloak", {"cloak_elvenkind", "cloak_protection"})):
            item = loadout.get(slot)
            if item is not None and (not isinstance(item, str) or item not in allowed_items
                    or not preview or inventory.get(item, 0) < 1
                    or slot == "shield" and char["shield"] is not True):
                raise ValueError("마법 물품의 소유량과 장착 슬롯이 일치하지 않습니다.")
        level = char.get("level")
        table = self.content.rules["class_levels"].get(char["cls"], {})
        if type(level) is not int or str(level) not in table:
            raise ValueError("저장된 직업·레벨의 자원 표를 확인할 수 없습니다.")
        resources = char.get("resources", {})
        maximum_slots = table[str(level)].get("slots", [])
        slots = resources.get("slots", []) if isinstance(resources, dict) else None
        if (not isinstance(slots, list) or len(slots) != len(maximum_slots)
                or any(type(n) is not int or not 0 <= n <= limit
                       for n, limit in zip(slots, maximum_slots))):
            raise ValueError("주문 슬롯은 해당 직업·레벨의 실제 최대치 안에 있어야 합니다.")
        attuned = progress.get("attuned_items", [])
        if (not isinstance(attuned, list) or len(attuned) > 3
                or any(not isinstance(item, str) for item in attuned)
                or len(set(attuned)) != len(attuned)
                or any(not self.content.items.get(item, {}).get("attunement_required")
                       or inventory.get(item, 0) < 1 for item in attuned)):
            raise ValueError("마법 물품의 동조 기록이 올바르지 않습니다.")
        if "pearl_power" in attuned and (not preview or not isinstance(char.get("spellcasting"), str)
                or char["spellcasting"] not in ABILITY_KO
                or not (char.get("cantrips") or char.get("spells"))):
            raise ValueError("마력의 진주는 실제 주문 사용자만 동조할 수 있습니다.")
        if not preview and any(item in attuned for item in ("cloak_elvenkind", "cloak_protection")):
            raise ValueError("후속 장면의 동조 기록은 같은 장면 공급자에서 복원해야 합니다.")
        if type(raw.get("minutes")) is not int or raw["minutes"] < 0:
            raise ValueError("게임의 경과 시간이 올바르지 않습니다.")
        for key in ("periapt_health_recharge_at", "pearl_power_recharge_at", "next_dawn_minute"):
            if key in progress and (type(progress[key]) is not int or progress[key] < 0):
                raise ValueError("마법 물품의 재충전 시간이 올바르지 않습니다.")
        if "world_dawn_offset_minutes" in progress and type(progress["world_dawn_offset_minutes"]) is not int:
            raise ValueError("세계 시계의 새벽 기준이 올바르지 않습니다.")
        clock = progress.get("world_clock", {})
        if not isinstance(clock, dict):
            raise ValueError("세계 시계가 올바르지 않습니다.")
        for hour in ([progress["world_hour"]] if "world_hour" in progress else []) + ([clock["hour"]] if "hour" in clock else []):
            if type(hour) not in (int, float) or not math.isfinite(hour) or not 0 <= hour < 24:
                raise ValueError("세계 시계의 시간이 올바르지 않습니다.")
        if "minute" in clock and (type(clock["minute"]) is not int or not 0 <= clock["minute"] < 60):
            raise ValueError("세계 시계의 분이 올바르지 않습니다.")
        allowed = {f.name for f in fields(GameState)}
        if set(raw)-allowed:
            raise ValueError("알 수 없는 저장 상태 필드가 있습니다.")
        raw["party"] = [Character(**char)]
        for key in ["flags", "visited", "done", "once_done"]:
            raw[key] = set(raw.get(key, []))
        raw["failed"] = {tuple(x) for x in raw.get("failed", [])}
        state = GameState(**raw)
        candidate = GameEngine(content=deepcopy(self.content), char_id=char["id"])
        candidate.s = state
        candidate._validate_chapter_doll_state()
        candidate._public_observation_messages = data.get("messages", [])
        observed_entries, observed_report = public_room_entry_observations(candidate, current_room_only=False,
                                                                         include_choice_says=True)
        if observed_report["invalid_records"]:
            raise ValueError("저장된 장소 관찰 원장이 올바르지 않습니다.")
        saved_messages = data.get("messages", [])
        for observation in observed_entries:
            index = observation["message_index"]
            message = saved_messages[index] if isinstance(saved_messages, list) and index < len(saved_messages) else None
            if (not isinstance(message, dict) or message.get("role") != "assistant"
                    or not isinstance(message.get("content"), str)
                    or hashlib.sha256(message["content"].encode("utf-8")).hexdigest() != observation["display_sha256"]
                    or observation["public_text"] not in message["content"]):
                raise ValueError("저장된 장소 관찰의 실제 표시 기록을 확인할 수 없습니다.")
        if not isinstance(state.deferred, dict):
            raise ValueError("지연 공개 기록이 올바르지 않습니다.")
        for obligation in obligations:
            card_id = obligation["source_card_id"]
            if candidate.hero.id not in state.shown.get(card_id, []):
                raise ValueError("알지 못하는 카드의 전달 기록이 있습니다.")
            if obligation["status"] == "pending":
                # 구버전 원장은 조건부 부분까지 player_text 전체를 보관했다.
                # 아직 deferred에 남은 부분은 조건이 바뀌어도 실제 공개 전까지 뺀다.
                public, _ = candidate._view_text(card_id)
                for deferred in state.deferred.values():
                    if (isinstance(deferred, dict) and deferred.get("card") == card_id
                            and isinstance(deferred.get("part"), str)):
                        public = public.replace(deferred["part"], "")
                safe = present_world_observation(candidate, public.strip(), source_kind="card", source_id=card_id)
                body = re.sub(r"^\[[^\]\n]+\](?:\s*\([^)]*\))?\s*", "", obligation["public_text"]).strip()
                if not body or body not in safe:
                    obligation["public_text"] = safe
        migration_events = []
        if state.vars.pop("scene3_level_upgrade_pending", False) is True:
            migration_events = candidate._level_up(candidate.hero, 2)
        if state.pending and state.pending.get("type") == "inspire":
            check = self.content.choices.get(state.pending.get("choice"), {}).get("check")
            actor = next((member for member in state.party if member.id == state.pending.get("actor")), None)
            if not check or actor is None:
                raise ValueError("저장된 재굴림 대상을 확인할 수 없습니다.")
            candidate.selected_check(actor, check, state.pending.get("method_index"))
        # 저장 파일을 일부만 적용하지 않도록 먼저 구조와 RNG를 검사합니다.
        dice = Dice()
        dice.rng.setstate(_tuples(data["rng"]))
        candidate.dice = dice
        histories = data.get("histories", {})
        if not isinstance(histories, dict) or any(not isinstance(v, list) for v in histories.values()):
            raise ValueError("대화 이력이 올바르지 않습니다.")
        for records in [*histories.values(), data.get("messages", [])]:
            if not isinstance(records, list) or any(not isinstance(m, dict) or m.get("role") not in {"user", "assistant"}
                or not isinstance(m.get("content"), str) or len(m["content"]) > 20000 for m in records):
                raise ValueError("대화 메시지가 올바르지 않습니다.")
        transaction_ledger = restore_ledger(data.get("transaction_ledger"), state.log)
        # 예전 저장 파일에는 진단 필드가 없습니다. 새 기록은 개수 제한 없이 복원합니다.
        turn_records = deepcopy(data.get("turn_records", []))
        diagnostics_meta = deepcopy(data.get("diagnostics_meta", self.diagnostics_meta))
        if not isinstance(turn_records, list) or not isinstance(diagnostics_meta, dict):
            raise ValueError("턴별 진단 기록이 올바르지 않습니다.")
        previous_id = 0
        for record in turn_records:
            if (not isinstance(record, dict) or type(record.get("turn_id")) is not int
                    or record["turn_id"] <= previous_id or record.get("kind") not in {"action", "dialogue"}
                    or record.get("status") not in {"completed", "error"}
                    or any(not isinstance(record.get(key), dict) for key in
                           ("input", "timing", "tokens", "output", "engine"))
                    or not isinstance(record.get("input", {}).get("text"), str)
                    or not isinstance(record.get("sources_public"), list)):
                raise ValueError("턴별 진단 항목이 올바르지 않습니다.")
            previous_id = record["turn_id"]
        try:
            json.dumps({"records": turn_records, "meta": diagnostics_meta}, allow_nan=False)
        except (TypeError, ValueError, RecursionError) as error:
            raise ValueError("진단 기록은 유효한 JSON 값이어야 합니다.") from error
        # 굴리기 전의 선택과 방법도 후보 엔진에서 검사합니다. 현재 엔진은 건드리지 않습니다.
        pending = deepcopy(data.get("pending_choice"))
        pending_migrated = False
        if pending is not None:
            if not isinstance(pending, dict) or pending.get("type") != "choice":
                raise ValueError("저장된 행동 확인 형식이 올바르지 않습니다.")
            if migrate_scene3_choice_id(pending.get("choice")) != pending.get("choice"):
                # 아직 굴리지 않은 구버전 제안은 달라진 행동의 실행 동의가 아닙니다.
                # 이미 굴린 영감 대기는 state.pending의 원래 판정을 그대로 보존합니다.
                pending, pending_migrated = None, True
        if pending is not None:
            choice = self.content.choices.get(pending.get("choice"), {})
            views = {row.id: row for row in candidate.available_choices()}
            view = views.get(pending.get("choice"))
            actor_id = pending.get("actor_id", state.party[0].id)
            if view is None or state.pending:
                raise ValueError("저장된 판정을 현재 상태에서 실행할 수 없습니다.")
            # 무판정 이동 확인은 actors가 비어 있습니다. 실제 판정일 때만
            # 판정 참여자 목록을 검사하고, 모든 경우에는 파티의 실제 인물을 요구합니다.
            try:
                actor = state.member(actor_id)
            except (KeyError, ValueError, StopIteration, TypeError) as error:
                raise ValueError("저장된 행동의 수행자를 확인할 수 없습니다.") from error
            if actor is None or (view.actors and actor_id not in view.actors):
                raise ValueError("저장된 행동의 수행자가 현재 조건에 맞지 않습니다.")
            if choice.get("check"):
                if actor_id not in view.actors:
                    raise ValueError("저장된 판정에 참여할 수 없는 수행자입니다.")
                candidate.selected_check(actor, choice["check"], pending.get("method_index"))
            pending["revision"] = revision + 1
        # 새 대화 메모리를 준비하지 못한 경우에는 현재 게임과 되돌리기 이력을
        # 그대로 유지합니다. 외부 메모리 교체를 게임 상태 적용 뒤에 시도하지 않습니다.
        prepared_memory_session = None
        previous_memory_session = self.memory_session
        if self.api:
            prepared_memory_session = self.api["create_memory_session"]()
            try:
                save_history = self.api.get("save_dialogue_history")
                if callable(save_history):
                    for speaker, history in histories.items():
                        save_history(prepared_memory_session, speaker, deepcopy(history))
            except Exception:
                try:
                    self.api["close_memory_session"](prepared_memory_session)
                except Exception:
                    pass
                raise
        self.cancel_recommendations()
        # 유효성 검사를 모두 통과한 불러오기만 새 이력으로 전환합니다.
        # 이전 캐릭터의 기록과 오래된 UI의 체크포인트 ID를 재사용하지 않습니다.
        self._game_id = token_urlsafe(12)
        self._history_epoch += 1
        self._developer_snapshots = []
        self._developer_snapshot_serial = 0
        self.engine.s, self.engine.dice = state, dice
        self.engine._campaign_sync_people()
        self.engine.checkpoint = deepcopy(state)
        self.engine.checkpoint_label = "불러온 게임"
        self.transaction_ledger = transaction_ledger
        self.engine.next_success = False
        self.engine.pending_roll_override = None
        self.engine.developer = False
        self.pending = pending
        self._failed_dialogue = None
        self.histories = deepcopy(histories)
        self.memory_session = prepared_memory_session
        self.debug = {}
        if self.api and previous_memory_session and previous_memory_session != prepared_memory_session:
            try:
                self.api["close_memory_session"](previous_memory_session)
            except Exception as error:
                # 현재 불러오기는 이미 성공했습니다. 이전 메모리 정리 실패가
                # 현재 저장을 일부만 적용한 실패로 보이게 하지는 않습니다.
                self.debug["이전 대화 메모리 정리"] = {"completed": False, "error_code": type(error).__name__}
        self.messages = deepcopy(data.get("messages", []))
        self.engine._public_observation_messages = self.messages
        self.disclosure_obligations = obligations
        self.disclosure_state = {row["id"]: {"status": row["status"],
            "source_card_id": row["source_card_id"], "message_index": row.get("display_message_index"),
            "semantic_verified": False} for row in obligations}
        self.action_plan = None  # 저장된 제안은 새 실행 동의가 아닙니다. 현재 조건으로 다시 조회합니다.
        self._current_input_before = None
        self.turn_records, self.diagnostics_meta = turn_records, diagnostics_meta
        self.audit = deepcopy(saved_audit[-200:])
        self.revision = revision + 1
        self.npc = saved_npc
        self.scene_focus_explicit = scene_focus and not self.npc
        if self.npc not in self.npc_cards() or self.npc_cards()[self.npc]["room"] != state.room:
            self.npc = ""
        restored_events = [Event("status", "저장한 게임을 불러왔습니다. 개발자 성공 보장은 해제했습니다.")]
        restored_events.extend(migration_events)
        if pending_migrated:
            restored_events.append(Event("status", "이전 장면3의 행동 제안은 현재 선택지에서 다시 선택할 수 있습니다."))
        self._record(restored_events)
        if self.pending:
            self.pending["revision"] = self.revision
        self.refresh_suggestions()
        self.last_status = "저장 파일 불러오기 완료."
        self._capture_developer_checkpoint("불러온 게임")
