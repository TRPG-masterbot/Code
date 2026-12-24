"""개발자 기능: 체크포인트 저장·되돌리기, 바로 이동, 시험 전투, 엔딩 조건, 장면 이동."""
from playsession.base import *  # noqa: F401,F403  (상수·도우미·import를 원래 파일과 똑같이 씀)


class DeveloperMixin:

    def _capture_developer_checkpoint(self, label, manual=False):
        """상태는 복사하고 누적 기록은 끝 위치를 공유해 최근 20개 되돌리기를 보관합니다.

        누적 기록은 새 항목을 덧붙이며, 현재 끝 항목은 추천/진단 갱신이 있을 수
        있어 따로 봉인합니다. 복원할 때에만 선택한 구간을 복사합니다.
        """
        if self._restoring_developer_snapshot:
            return
        names = ("revision", "diagnostics_meta",
                 "transaction_ledger", "npc", "pending", "last_result", "debug", "last_status", "suggestions",
                 "scene_focus_explicit", "last_generation_seconds", "action_generation_calls", "_failed_dialogue",
                  "turn_intent", "turn_needs_information", "turn_needs_state", "last_input_kind",
                  "action_plan", "disclosure_obligations", "disclosure_state")
        self._developer_snapshot_serial += 1
        def window(rows):
            return {"rows": rows, "length": len(rows), "tail": deepcopy(rows[-1]) if rows else None}
        self._developer_snapshots.append({
            "id": f"{self._game_id}:{self._history_epoch}:{self._developer_snapshot_serial}",
            "game_id": self._game_id, "history_epoch": self._history_epoch,
            "character_id": self.engine.hero.id, "serial": self._developer_snapshot_serial,
            "label": str(label)[:100], "manual": bool(manual),
            "state": deepcopy(self.engine.s), "rng": self.engine.dice.rng.getstate(),
            "engine_checkpoint": deepcopy(self.engine.checkpoint), "engine_checkpoint_label": self.engine.checkpoint_label,
            "log_windows": {key: window(getattr(self, key)) for key in ("messages", "audit", "turn_records")},
            "history_windows": {key: window(rows) for key, rows in self.histories.items()},
            "session": {key: deepcopy(getattr(self, key)) for key in names}})
        # 자동 저장은 최근 20개, 직접 저장은 따로 최근 10개 (자동 저장에 밀려 사라지지 않게)
        autos = [row for row in self._developer_snapshots if not row.get("manual")][-20:]
        manuals = [row for row in self._developer_snapshots if row.get("manual")][-10:]
        keep = {id(row) for row in autos + manuals}
        self._developer_snapshots = [row for row in self._developer_snapshots if id(row) in keep]


    def developer_save_checkpoint(self, label=""):
        """개발자 패널 '지금 저장': 이름을 붙여 지금 상태를 직접 저장합니다 (자동 저장과 따로 보관)."""
        self.engine.require_developer()
        name = str(label or "").strip() or self.content.room_name(self.engine.s.room)
        self._capture_developer_checkpoint("직접 저장 · " + name, manual=True)
        self.last_status = "지금 상태를 저장했습니다: " + name


    def developer_checkpoints(self):
        self.engine.require_developer()
        return [{"id": row["id"], "label": row["label"], "manual": bool(row.get("manual"))}
                for row in self._developer_snapshots if self._checkpoint_in_current_history(row)]


    def _checkpoint_in_current_history(self, row):
        return (row.get("game_id") == self._game_id
                and row.get("history_epoch") == self._history_epoch
                and row.get("character_id") == self.engine.hero.id)


    def developer_restore_checkpoint(self, identifier):
        self.engine.require_developer()
        row = next((item for item in self._developer_snapshots
                    if item["id"] == str(identifier) and self._checkpoint_in_current_history(item)), None)
        if row is None:
            raise ValueError("되돌릴 기록을 다시 선택하세요.")
        self.cancel_recommendations()
        dev_audit = [deepcopy(item) for item in self.audit if item.get("kind") == "developer"]
        self._restoring_developer_snapshot = True
        try:
            self.engine.s = deepcopy(row["state"])
            self.engine._campaign_sync_people()
            self.engine.dice.rng.setstate(row["rng"])
            self.engine.checkpoint = deepcopy(row["engine_checkpoint"])
            self.engine.checkpoint_label = row["engine_checkpoint_label"]
            for key, value in row["session"].items():
                setattr(self, key, deepcopy(value))
            def restore_window(saved):
                count = saved["length"]
                return deepcopy(saved["rows"][:count - 1]) + [deepcopy(saved["tail"])] if count else []
            for key, value in row.get("log_windows", {}).items():
                setattr(self, key, restore_window(value))
            self.engine._public_observation_messages = self.messages
            if "history_windows" in row:
                self.histories = {key: restore_window(value) for key, value in row["history_windows"].items()}
            self.engine.developer, self.engine.next_success = True, False
            self.engine.pending_roll_override = None
            self.engine.s.vars["developer_used"] = True
            self.revision += 1
            if self.pending:
                self.pending["revision"] = self.revision
            if self._failed_dialogue:
                self._failed_dialogue["revision"] = self.revision
            self.audit.extend(item for item in dev_audit if item not in self.audit)
            self.audit.append({"kind": "developer", "text": "개발자 조작으로 선택한 기록을 복구했습니다.",
                               "data": {"checkpoint_id": row["id"], "label": row["label"]}})
            # 되돌린 시점 뒤의 자동 저장은 지우고, 직접 저장은 남긴다 (예: '보스 직전'으로 다시 갈 수 있게)
            self._developer_snapshots = [item for item in self._developer_snapshots
                if self._checkpoint_in_current_history(item) and (item["serial"] <= row["serial"] or item.get("manual"))]
            if self.api and callable(self.api.get("create_memory_session")):
                if callable(self.api.get("close_memory_session")):
                    self.api["close_memory_session"](self.memory_session)
                self.memory_session = self.api["create_memory_session"]()
            if self.api and callable(self.api.get("save_dialogue_history")):
                for speaker, history in self.histories.items():
                    self.api["save_dialogue_history"](self.memory_session, speaker, history)
            self._active_route_diagnostics = None
            self.last_status = "선택한 기록으로 되돌렸습니다. 개발자 사용 기록은 유지됩니다."
        finally:
            self._restoring_developer_snapshot = False
        self._capture_developer_checkpoint("복구 · " + row["label"])


    def set_developer(self, enabled):
        self.cancel_recommendations()
        self.engine.developer = bool(enabled)
        if not enabled:
            self.engine.next_success = False
            self.engine.pending_roll_override = None
        self.refresh_suggestions()
        self.last_status = "개발자 모드를 켰습니다." if enabled else "개발자 모드를 껐습니다. 성공 보장을 해제했습니다."


    def developer_jump(self, room, npc=""):
        self.engine.require_developer()
        if self.engine.s.combat:
            raise ValueError("전투를 끝낸 뒤 이동하세요. 즉시 승리 버튼을 사용할 수 있습니다.")
        self.cancel_recommendations()
        self.pending = self.engine.s.pending = None
        self.engine.pending_roll_override = None
        if room == "village_market" and npc in self.npc_cards():
            self.engine.s.vars["presentation_place"] = self._person_place(self.npc_cards()[npc])
        self.engine.s.vars["developer_used"] = True
        self._record([Event("developer", "개발자 바로 이동을 사용했습니다.")] + self.engine._enter(room))
        if npc:
            self.talk_to(npc)
        self.refresh_suggestions()
        self.last_status = "개발자 이동 완료. 테스트 조작을 기록했습니다."


    def developer_encounter(self, encounter):
        self.engine.require_developer()
        if self.engine.s.combat:
            raise ValueError("이미 전투 중입니다.")
        if not self.engine.hero.can_act():
            raise ValueError("먼저 HP·자원 회복을 누르세요.")
        if encounter not in self.content.encounters:
            raise ValueError("알 수 없는 조우입니다.")
        self.engine.s.vars["developer_used"] = True
        self.cancel_recommendations()
        self.pending = self.engine.s.pending = None
        self.engine.pending_roll_override = None
        self._record([Event("developer", "개발자 시험 전투를 시작합니다.")] + self.engine.start_combat(encounter))
        self.refresh_suggestions()
        self.last_status = "시험 전투입니다. 정상 플레이의 조우 조건을 건너뛰었습니다."


    def developer_monsters(self):
        """개발자 패널 시험 전투에서 고를 수 있는 몬스터 (NPC 충돌용 몬스터는 뺌)."""
        return [{"id": key, "name": row["name"], "hp": row["hp"], "ac": row["ac"], "cr": row.get("cr")}
                for key, row in self.content.monsters.items() if not key.startswith("npc_")]


    def developer_battle(self, monster, count):
        """몬스터 종류·마릿수로 시험 조우를 만들어 지금 장소에서 바로 전투를 시작합니다.

        조우 정의는 데이터 파일이 아니라 이 게임의 Content 복사본(메모리)에만 등록합니다.
        다른 접속자의 게임에는 보이지 않습니다.
        """
        self.engine.require_developer()
        if monster not in self.content.monsters or monster.startswith("npc_"):
            raise ValueError("알 수 없는 몬스터입니다.")
        if type(count) is not int or not 1 <= count <= 8:
            raise ValueError("마릿수는 1~8 사이로 고르세요.")
        room = self.engine.s.room
        key = f"dev:{monster}:{count}:{room}"
        if key not in self.content.encounters:
            name = self.content.monsters[monster]["name"]
            self.content.encounters[key] = {"name": f"시험 전투 · {name} {count}마리", "room": room,
                "scene": self.content.rooms.get(room, {}).get("scene", 1), "level": 1,
                "monsters": [{"monster": monster, "count": count}], "options": []}
        self.developer_encounter(key)


    def _ending_choices(self):
        """엔딩 카드(kind "ending")를 근거로 하는 선택지. 데이터에서 자동으로 찾는다 (손으로 고른 목록 없음)."""
        cards = self.content.cards
        return [row for row in self.content.choices.values()
                if any(cards.get(cid, {}).get("kind") == "ending" for cid in (row.get("source") or {}).get("cards", []))]


    @staticmethod
    def _condition_leaves(condition, out):
        """조건식에서 '있어야 하는' 항목(flag·var·item)만 모은다. not 안의 항목은 엔딩을 막는 쪽이라 뺀다."""
        if not condition:
            return out
        for group in ("all", "any"):
            for row in condition.get(group, []):
                DeveloperMixin._condition_leaves(row, out)
        kind = next(iter(condition))
        if kind in ("flag", "var", "item"):
            out.append((kind, condition[kind]))
        return out


    @staticmethod
    def _sets_condition(effects, kind, name):
        """효과 목록(안쪽 if 포함)이 이 조건을 세우는지."""
        for row in effects or []:
            if not isinstance(row, dict):
                continue
            if kind in ("flag", "var") and row.get(kind) == name:
                return True
            if kind == "item" and row.get("give") == name:
                return True
            for inner in ("then", "else", "effects"):
                if isinstance(row.get(inner), list) and DeveloperMixin._sets_condition(row[inner], kind, name):
                    return True
        return False


    def _ending_conditions(self):
        """엔딩 선택지의 조건마다: 그 조건을 세우는 행동 이름과 그 행동이 보여 주는 단서 카드."""
        cards, rows, seen = self.content.cards, [], set()
        for ending in self._ending_choices():
            for kind, name in self._condition_leaves(ending.get("requires"), []):
                if (kind, name) in seen:
                    continue
                seen.add((kind, name))
                setters = [row for row in self.content.choices.values()
                           if any(self._sets_condition(row.get(field), kind, name) for field in ("effects", "success", "failure"))]
                clues = []
                for row in setters:
                    for cid in (row.get("source") or {}).get("cards", []):
                        if cards.get(cid, {}).get("kind") in ("clue", "secret", "rumor") and cid not in clues:
                            clues.append(cid)
                rows.append({"key": f"{kind}:{name}", "kind": kind, "name": name,
                             "actions": [row["label"] for row in setters], "cards": clues})
        return rows


    def _card_title(self, cid):
        """카드 첫 줄 (패널 표시용)."""
        card = self.content.cards.get(cid, {})
        text = card.get("player_text") or card.get("gm_only_text") or card.get("text") or cid
        return text.split("\n")[0][:50]


    def developer_endings(self):
        """개발자 패널: 엔딩마다 지금 가능한지·빠진 조건, 조건마다 갖췄는지·단서 카드."""
        self.engine.require_developer()
        conditions = []
        for row in self._ending_conditions():
            conditions.append({**row, "have": self.engine.cond({row["kind"]: row["name"]}),
                               "cards": [{"id": cid, "title": self._card_title(cid)} for cid in row["cards"]]})
        endings = []
        for row in self._ending_choices():
            missing = [f"{kind}:{name}" for kind, name in self._condition_leaves(row.get("requires"), [])
                       if not self.engine.cond({kind: name})]
            endings.append({"id": row["id"], "label": row["label"], "room": row["room"],
                            "room_name": self.content.room_name(row["room"]),
                            "ok": self.engine.cond(row.get("requires")), "done": row["id"] in self.engine.s.done,
                            "missing": missing})
        return {"endings": endings, "conditions": conditions}


    def developer_grant(self, key):
        """엔딩 조건 하나를 바로 갖춘다: 상태(flag·var·item)를 세우고, 이어진 단서 카드를 공개한다."""
        self.engine.require_developer()
        row = next((item for item in self._ending_conditions() if item["key"] == key), None)
        if row is None:
            raise ValueError("엔딩 조건 목록에 없는 항목입니다.")
        kind, name = row["kind"], row["name"]
        effects = [{"flag": name}] if kind == "flag" else [{"give": name}] if kind == "item" else [{"var": name, "value": True}]
        # 이 플래그로 열리는 카드(req_flag)도 공개한다. 화면의 '결말 단서' 표시와 같은 기준이라 단서 탭에 금색으로 보인다
        unlocked = [cid for cid, card in self.content.cards.items()
                    if kind == "flag" and card.get("req_flag") == name and card.get("kind") in ("clue", "rumor", "npc")]
        cards = list(dict.fromkeys(row["cards"] + unlocked))
        # 카드는 그 방을 가 봤어야 열린다 (eligible). 실제 플레이에서도 그 방에서 얻는 단서라, 개발자 획득은 방문으로 적어 둔다
        for cid in cards:
            room = self.content.cards.get(cid, {}).get("room")
            if room and room not in self.engine.s.visited:
                self.engine.s.visited.add(room)
        effects += [{"show": cid} for cid in cards]
        self.cancel_recommendations()
        self.engine.s.vars["developer_used"] = True
        # 카드 사건을 _record에 넘기면 출력 모델이 서술을 쓴다(실제 모델이면 수십 초, 그동안 서버가 잠김).
        # 개발자 획득은 서술이 필요 없으므로 상태·카드만 적용하고 기록창에는 한 줄만 남긴다 (모델 호출 없음)
        events = self.engine._apply(effects, self.engine.hero)
        shown = [self._card_title(event.data.get("id")) for event in events if event.kind == "card" and event.data.get("id")]
        text = f"개발자 단서 획득: {name}" + (" · 공개: " + " / ".join(shown) if shown else "")
        self._record([Event("developer", text)])
        self.refresh_suggestions()
        self.last_status = "엔딩 조건을 갖췄습니다: " + name


    def _chapter_crossings(self):
        """장면 N-1에서 N으로 넘어가는 길: {N: (도착 방, 넘을 때의 조건 목록)}. 출구 조건과 이동 선택지 조건을 데이터에서 읽는다."""
        rooms, out = self.content.rooms, {}

        def entered(effects, found):
            for row in effects or []:
                if not isinstance(row, dict):
                    continue
                if "enter" in row:
                    found.append(row["enter"])
                if "use" in row:
                    entered(self.content.effect_sets.get(row["use"]), found)
                for inner in ("then", "else"):
                    entered(row.get(inner), found)
            return found

        for rid, room in rooms.items():
            gates = room.get("exit_requires") or {}
            for to in room.get("exits", []):
                if to in rooms and rooms[to]["scene"] == room["scene"] + 1:
                    out.setdefault(rooms[to]["scene"], (to, gates.get(to)))
        for row in self.content.choices.values():
            scene = rooms.get(row["room"], {}).get("scene")
            for to in entered(row.get("effects"), []) + entered(row.get("success"), []):
                if scene and to in rooms and rooms[to]["scene"] == scene + 1:
                    out.setdefault(rooms[to]["scene"], (to, row.get("requires")))
        return {scene: (room, self._condition_leaves(condition, [])) for scene, (room, condition) in out.items()}


    def developer_chapters(self):
        """개발자 패널: 장면마다 시작 방과, 그 장면까지 가는 길에 채울 조건."""
        self.engine.require_developer()
        crossings, rows, needed = self._chapter_crossings(), [], []
        for scene in self.content.scenes:
            number = scene["scene"]
            room = scene.get("start_room") or crossings.get(number, (None, []))[0]
            needed = needed + [f"{kind}:{name}" for kind, name in crossings.get(number, (None, []))[1]]
            if room in self.content.rooms:
                rows.append({"scene": number, "title": scene.get("title", ""), "room": room,
                             "room_name": self.content.room_name(room), "needs": list(dict.fromkeys(needed)),
                             "current": number == self.engine.s.scene})
        return rows


    def developer_chapter(self, number):
        """장면 하나로 바로 간다: 1장부터 그 장면까지 넘는 길의 조건(flag·var·item)을 채우고 시작 방으로 이동."""
        self.engine.require_developer()
        row = next((item for item in self.developer_chapters() if item["scene"] == number), None)
        if row is None:
            raise ValueError("갈 수 없는 장면입니다.")
        if self.engine.s.combat:
            raise ValueError("전투를 끝낸 뒤 이동하세요. 즉시 승리 버튼을 사용할 수 있습니다.")
        effects = []
        for key in row["needs"]:
            kind, name = key.split(":", 1)
            effects.append({"flag": name} if kind == "flag" else {"give": name} if kind == "item" else {"var": name, "value": True})
        if effects:
            self.engine.s.vars["developer_used"] = True
            self._record([Event("developer", f"개발자 장면 이동 준비: {', '.join(row['needs'])}")] + self.engine._apply(effects, self.engine.hero))
        self.developer_jump(row["room"])
