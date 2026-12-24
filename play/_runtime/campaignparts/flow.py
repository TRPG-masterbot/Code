"""장면 진행: 전투 시작, 장소 들어가기, 선택 실행, 장면 사건(계단·대면·배수·인형), 마무리."""
from campaignparts.base import *  # noqa: F401,F403  (상수·도우미·import를 원래 파일과 똑같이 씀)


class ChapterFlowMixin:

    def start_combat(self, enc_id, on_end=None):
        """조우 정의를 읽어 적의 현재 HP와 우선권 순서를 만들고 전투를 시작합니다.

        입력은 enc_id와 결과별 후속 효과(on_end)입니다. s.combat에는 적 목록, 순서표,
        라운드, 현재 차례 위치, 행동 횟수 등을 저장합니다.
        NPC 조우라면 저장된 실제 인물 HP도 반영합니다. 결과 Event를 반환하며,
        몬스터가 먼저 움직이면 주인공 차례가 올 때까지 자동으로 처리합니다."""
        enc = self.c.encounters[enc_id]
        if self.s.combat:
            raise ValueError("이미 전투 중입니다.")
        npc_card_id = enc.get("npc_card_id")
        npc_status = self.npc_state(npc_card_id) if npc_card_id else None
        if npc_status and npc_status["status"] != "alive":
            raise ValueError("기절했거나 사망한 인물과 전투를 다시 시작할 수 없습니다.")
        enemies, order = {}, []
        events = [Event("combat", f"⚔ 전투 시작: {enc['name']}", {"encounter": enc_id})]
        hero = self.hero
        surprised = bool(enc.get("surprise_unless_flag")) and enc["surprise_unless_flag"] not in self.s.flags
        adv = bool(enc.get("init_advantage_flag")) and enc["init_advantage_flag"] in self.s.flags
        d, rolls = self.dice.d20(_mode(adv, surprised))   # 기습당하면 우선권 불리 [SRD p.13]
        initiative_bonus = 1 if self._scene3_attuned("luckstone", hero) else 0
        hero_init = d + hero.mod("dex") + initiative_bonus
        tag = " (기습당함: 불리)" if surprised and not adv else " (이점)" if adv and not surprised else ""
        events.append(Event("check", f"{hero.name}의 우선권: d20 {rolls if len(rolls) > 1 else d} {hero.mod('dex') + initiative_bonus:+d} = {hero_init}{tag}",
                            {"char": hero.id, "actor": hero.id, "side": "player", "test": "initiative",
                             "roll": d, "rolls": rolls, "mod": hero.mod("dex") + initiative_bonus, "total": hero_init}))
        order.append(("hero", hero_init, 0))
        for gi, grp in enumerate(enc["monsters"]):
            md = self.c.monsters[grp["monster"]]
            gd, group_rolls = self.dice.d20()              # 같은 종류는 한 번만 굴린다 [SRD p.13]
            init = gd + md["init"]
            for i in range(grp["count"]):
                mid = f"{grp['monster']}_{i + 1}"
                name = md["name"] + (f" {i + 1}" if grp["count"] > 1 else "")
                starting_hp = npc_status["hp"] if npc_status else md["hp"]
                enemies[mid] = {"id": mid, "kind": grp["monster"], "name": name, "hp": starting_hp, "hp_max": md["hp"],
                                "conditions": {}, "used": {}, "out": ""}
                order.append((mid, init, 1 + gi))
            events.append(Event("check", f"{md['name']}의 우선권: {init}",
                                {"actor": f"{grp['monster']}_1", "side": "enemy", "test": "initiative",
                                 "actors": [f"{grp['monster']}_{i + 1}" for i in range(grp["count"])],
                                 "roll": gd, "rolls": group_rolls, "mod": md["init"], "total": init}))
        order.sort(key=lambda x: (-x[1], x[2]))           # 동점이면 PC 먼저 [보완]
        self.s.combat = {"enc": enc_id, "round": 1, "order": [o[0] for o in order], "idx": 0, "enemies": enemies,
                         "turn": None, "xp": 0, "guided": None, "dodging": False, "on_end": on_end or {}}
        events.append(Event("combat", "순서: " + " → ".join(hero.name if o == "hero" else enemies[o]["name"]
                                                          for o in self.s.combat["order"])))
        if any("shriek" in self.c.monsters[m["kind"]]["traits"] for m in enemies.values()):
            self.s.vars["noise:shriekers"] = True          # 다가오면 비명 [SRD p.283, 원본: 아래쪽 전부가 안다]
            events.append(Event("say", "버섯이 귀를 찢는 비명을 지른다! 아래쪽 전부가 이 소리를 들었을 것이다."))
        return events + self._run_until_hero()


    def _enter(self, room_id):
        previous = self.s.room
        if (getattr(self.c, "campaign_extension_version", None)
                and previous == "belfry_stair" and room_id == "belfry_platform"
                and not getattr(self, "_campaign_stair_crossing", False)):
            # 지도 이동도 명시적인 등반 행동과 같은 판정을 거칩니다. 이 함수는
            # 원본 choose가 행동자·판정 방법을 검증한 뒤에만 호출합니다.
            return self._campaign_stair()
        if (getattr(self.c, "campaign_chapter_source", None) == "scenario_rag_preview"
                and self.c.rooms[room_id].get("scene") in {4, 5, 6}):
            # 계단 경계는 위에서 확인하고, 나머지는 새 원문 진입 효과만 적용합니다.
            events = super()._enter(room_id)
            self._campaign_sync_people()
            return events
        events = super()._enter(room_id)
        if not getattr(self.c, "campaign_extension_version", None):
            return events
        if room_id == "bell_chamber" and "halvik_arrival_turns" not in self.s.vars:
            self.s.vars["halvik_arrival_turns"] = self.dice.die(4)
        if room_id == "cloister_mid" and previous != "cloister_bodies" and self.s.vars.get("shrieker_alerted"):
            self.s.vars["ooze_awake"] = True
        if room_id == "scriptorium_desks" and self.trap_active("falling_net"):
            events += self._trap("falling_net", self.hero)
        if room_id == "belfry_platform" and self.s.vars.get("halvik_arrived"):
            events += self._show("scn-s6-npc-halvik-arrives")
        if room_id == "belfry_platform" and "sera_pledge" in self.s.flags:
            events += self._show("scn-q9-npc-sera-arrives")
        if room_id == "bell_tongue" and "found_last_pages" in self.s.flags:
            events += self._campaign_source_disclosure("scn-v8-diary-last")
        self._campaign_sync_people()
        if room_id in {"well_side", "village_square"} and self.s.vars.get("campaign_flee_pending"):
            events += self._campaign_finish("flee")
        return events


    def available_choices(self):
        if (getattr(self.c, "campaign_extension_version", None)
                and not (getattr(self.c, "campaign_chapter_source", None) == "scenario_rag_preview" and self.s.scene >= 4)):
            self._campaign_sync_people()
            rota = self.c.choices.get("ext_rota_find")
            if rota:
                rota["check"]["dc"] = 10 if "heard_lullaby" in self.s.flags else 13
        choices = super().available_choices()
        if (getattr(self.c, "campaign_extension_version", None)
                and "in_pit" in self.hero.conditions and not self.s.pending and not self.s.combat):
            # 상태를 제거하기 전에는 방 출구나 위쪽 바닥의 행동을 실행할 수 없습니다.
            # 회복 소모품과 구덩이 내부 조사·장비를 이용한 탈출은 계속 가능합니다.
            legacy = []
            for identifier in ("ext_pit_assess", "ext_pit_escape"):
                action = self.c.choices.get(identifier)
                if action and self.cond(action.get("requires")):
                    legacy.append(ChoiceView(identifier, action["label"], [self.hero.id], self.hero.id, key=identifier))
            return [row for row in choices if row.id.startswith("use:")] + legacy
        if (getattr(self.c, "campaign_chapter_source", None) == "scenario_rag_preview"
                and not self._chapter_drain_ready()):
            choices = [row for row in choices if row.id != "chapter_drain_start"]
        if (getattr(self.c, "campaign_chapter_source", None) == "scenario_rag_preview"
                and not self._chapter_ward_ready()):
            choices = [row for row in choices if row.id != "bs_protect"]
        if (getattr(self.c, "campaign_chapter_source", None) == "scenario_rag_preview"
                and self.s.vars.get("chapter_drain_pending") and not self.s.combat
                and not self.s.pending and not self.s.ended):
            choices.append(ChoiceView("chapter:cancel_drain", "배수 복구 계획을 취소한다",
                                      [self.hero.id], self.hero.id, key="chapter:cancel_drain"))
        return choices + self._scene3_magic_choices()


    def choose(self, choice_id, actor_id=None, method_index=None):
        active = getattr(self.c, "campaign_extension_version", None)
        if not active:
            return super().choose(choice_id, actor_id, method_index)
        if choice_id == "chapter:cancel_drain":
            if (choice_id not in {row.id for row in self.available_choices()}
                    or actor_id not in {None, self.hero.id} or method_index is not None):
                raise ValueError("현재 취소할 수 있는 배수 계획이 없습니다.")
            self.s.vars.pop("chapter_drain_pending", None)
            events = [Event("say", "배수 복구 계획을 취소했다.")]
            self.s.log.append({"choice": choice_id, "actor": self.hero.id,
                               "events": [event.text for event in events]})
            return events
        if choice_id.startswith(("attune:", "magic:", "unattune:", "equip:", "unequip:")):
            return self._scene3_magic_choose(choice_id, actor_id, method_index)
        if getattr(self.c, "campaign_chapter_source", None) == "scenario_rag_preview" and self.s.scene >= 4:
            # 검토 경로의 미확정 결과에 기존 결말·합류 후처리를 섞지 않는다.
            events = super().choose(choice_id, actor_id, method_index)
            self._chapter_contract_sync()
            self._campaign_sync_people()
            return events + self._campaign_resolve_requested_ending()
        # 모든 부가 효과는 원본 choose의 ID·행동자·판정 방법 검증 뒤에만 생깁니다.
        # 통로의 함정도 원본 _enter가 처리하는 on_enter 효과로 정의했습니다.
        events = super().choose(choice_id, actor_id, method_index)
        self._chapter_contract_sync()
        if getattr(self.c, "campaign_chapter_source", None) == "scenario_rag_preview" and self.s.scene >= 4:
            self._campaign_sync_people()
            return events + self._campaign_resolve_requested_ending()
        if self.s.scene >= 3:
            _scene3_links(self.s)
        if self.s.ended == "game_over":
            return events
        if self.s.vars.pop("extension_stair_attempt", False):
            events += self._campaign_stair()
        if self.s.vars.pop("extension_confront_attempt", False):
            events += self._campaign_confront()
        if self.s.vars.pop("extension_drain_attempt", False):
            events += self._campaign_drain()
        events += self._campaign_resolve_requested_ending()
        if self.s.room == "bell_tongue" and "found_last_pages" in self.s.flags:
            # GM 전용 원문을 임의로 일반 검색에 풀지 않고, 병을 실제 회수했을 때만 공개합니다.
            events += self._campaign_source_disclosure("scn-v8-diary-last")
        if choice_id == "ext_infirmary_rest":
            for event in events:
                if event.kind == "rest":
                    event.text = event.text.replace("여관에서 하룻밤을 보냈다.", "문을 닫은 마른 약품실에서 긴 휴식을 마쳤다.")
        remaining = self.s.vars.get("halvik_arrival_turns")
        if remaining is not None and self.s.scene >= 5 and not self.s.vars.get("halvik_arrived") and not self.s.ended:
            if remaining > 0:
                remaining -= 1
                self.s.vars["halvik_arrival_turns"] = remaining
            # 시나리오 32쪽: 합류 카드는 장면 6 종루 단에 있습니다. 종실 도착 뒤 1d4턴이 지났고
            # 일행이 종루 단에 있을 때 내려옵니다. 장면 5에서는 나타나지 않습니다.
            if remaining <= 0 and self.s.room == "belfry_platform" and self.npc_can_talk("scn-s1-npc-halvik"):
                self.s.vars["halvik_arrived"] = True
                self.s.shown.setdefault("scn-s1-npc-halvik", [self.hero.id])
                events += self._show("scn-s6-npc-halvik-arrives")
        self._campaign_sync_people()
        return events


    def _run_choice(self, choice, actor, method_index=None):
        events = []
        if (getattr(self.c, "campaign_chapter_source", None) == "scenario_rag_preview"
                and choice["id"] == "bs_protect"):
            events = self._chapter_cast_ward()
        doll = (getattr(self.c, "campaign_chapter_source", None) == "scenario_rag_preview"
                and choice["id"] == "bc_doll")
        if doll and not self.s.has_item("rina_doll"):
            raise ValueError("인형을 실제로 가지고 있어야 그림자에게 보여 줄 수 있습니다.")
        events += super()._run_choice(choice, actor, method_index)
        if (doll and choice["id"] in self.s.done and "rina_shadow_calmed" in self.s.flags
                and not self.s.vars.get("chapter_doll_spent")):
            self.s.vars["chapter_doll_armed"] = True
        return events


    def _resolve_check(self, choice, actor, success):
        closed_before = "sluice_closed" in self.s.flags
        events = super()._resolve_check(choice, actor, success)
        identifier = choice["id"]
        if (getattr(self.c, "campaign_chapter_source", None) == "scenario_rag_preview"
                and identifier in CHAPTER_GEAR_CHOICES and success and not closed_before
                and "sluice_closed" in self.s.flags):
            self.s.vars.update(chapter_gears_committed=True, chapter_gears_choice=identifier,
                chapter_gears_crew="armor" if "_armor" in identifier else "solo")
        return events


    def _campaign_sync_people(self):
        """뒤따라온 사람만 현재 장소에 배치합니다. 다른 장소 사람의 원격 대화가 아닙니다."""
        if getattr(self.c, "campaign_chapter_source", None) == "scenario_rag_preview":
            arrived = chapter_arrived_npcs(self)
            for identifier, home in (("scn-s1-npc-halvik", "halvik_house"),
                                     ("scn-q1-npc-sera", "village_square")):
                card = self.c.cards.get(identifier)
                if card:
                    card["room"] = "belfry_platform" if identifier in arrived else home
            return
        halvik = self.c.cards.get("scn-s1-npc-halvik")
        if halvik:
            halvik["room"] = self.s.room if self.s.vars.get("halvik_arrived") else "halvik_house"
        sera = self.c.cards.get("scn-q1-npc-sera")
        if sera:
            sera["room"] = "belfry_platform" if "sera_pledge" in self.s.flags and self.s.room == "belfry_platform" else "village_square"


    def restart_from_checkpoint(self):
        events = super().restart_from_checkpoint()
        if getattr(self.c, "campaign_chapter_source", None) == "scenario_rag_preview":
            self._campaign_sync_people()
        return events


    def _campaign_source_disclosure(self, card_id):
        identifier = "ext-public-" + card_id
        if identifier not in self.c.cards:
            raise ValueError("등록되지 않은 비밀 공개 경로입니다: " + card_id)
        return self._show(identifier)


    def _campaign_stair(self):
        events = []
        # 한 번 등반에 성공해도 다음 등반이 안전해지는 것은 아닙니다. 원문상
        # 봉인을 복구해 종이 제 소리를 되찾았을 때에만 끌어당김이 사라집니다.
        self.s.vars["stair_ascent_safe"] = bool(self.s.vars.get("seal_restored"))
        if not self.s.vars["stair_ascent_safe"]:
            plugs = bool(self.s.vars.get("wax_plugs_worn"))
            if getattr(self.c, "campaign_chapter_source", None) == "scenario_rag_preview":
                plugs = plugs and self.s.has_item("wax_earplugs")
            ok, event = self.roll_save(self.hero, "wis", 12, advantage=plugs)
            events.append(event)
            if not ok:
                held, check = self.roll_check(self.hero, {"ability": "str", "skill": "athletics", "dc": 10, "movement_context": "climb"})
                events.append(check)
                if not held:
                    amount, rolls = self.dice.roll("2d6")
                    events += self._damage(self.hero, amount, "사슬 계단에서 20피트 낙하")
                    if not self.s.ended:
                        events += self._enter("bell_chamber")
                    return events
        self._campaign_stair_crossing = True
        try:
            return events + self._enter("belfry_platform")
        finally:
            self._campaign_stair_crossing = False


    def _campaign_confront(self):
        count = sum(bool(x) for x in [
            self.s.vars.get("halvik_body_evidence") or "hh_hands_alt" in self.s.done or "hh_hands" in self.s.done,
            self.s.vars.get("halvik_tool_evidence") or "scn-s3-clue-tools" in self.s.shown,
            self.s.vars.get("halvik_breach_evidence"),
        ])
        if not count:
            return [Event("say", "내밀 수 있는 증거를 아직 확인하지 못했다. 몸의 흔적·버려진 공구·수문의 구멍을 직접 조사해야 한다.")]
        events = []
        if count < 3:
            ok, check = self.roll_check(self.hero, {"ability": "cha", "skill": "persuasion", "dc": 15 if count == 1 else 12})
            events.append(check)
            if not ok:
                return events + [Event("say", "할빅이 입을 다문다. 더 확인한 증거가 있으면 다시 내밀 수 있다.")]
        self.s.vars["halvik_confessed"] = True
        self.s.flags.add("halvik_confessed")
        return events + self._show("scn-q8-npc-halvik-ally")


    def _campaign_drain(self):
        events = []
        if self.trap_active("poisoned_darts"):
            events += self._trap("poisoned_darts", self.hero)
            if self.s.ended:
                return events
        dc = 12 if self.s.vars.get("gears_serviced") else 15
        ok, check = self.roll_check(self.hero, {"ability": "str", "skill": "athletics", "dc": dc})
        events.append(check)
        # 시나리오 scn-q7-payoff-armor: 의식에 성공한 갑옷은 "수문 기어 하나를 혼자 돌릴 수 있다" → 갑옷 쪽은 판정 없이 성공
        events.append(Event("say", "갑옷이 건너편 기어를 붙잡고 혼자 돌린다.", {"source_card": "scn-q7-payoff-armor"}))
        if not ok:
            return events + [Event("say", "두 기어가 함께 돌아가지 않아 수문 복구가 시작되지 않았다.")]
        self.s.vars["drain_started_at"] = self.s.minutes
        self.s.vars["drain_active"] = True
        encounter = "extension_ending2_answered" if "answered_the_call" in self.s.flags else "ending2_hold"
        return events + self.start_combat(encounter)


    def _validate_chapter_doll_state(self):
        """인형의 실제 사용과 단일 전투 대상 기록을 적용 전에 확인합니다."""
        progress, combat = self.s.vars, self.s.combat
        for key in ("chapter_doll_armed", "chapter_doll_spent"):
            if key in progress and type(progress[key]) is not bool:
                raise ValueError("인형 사용 기록의 상태가 올바르지 않습니다.")
        armed = progress.get("chapter_doll_armed", False)
        spent = progress.get("chapter_doll_spent", False)
        marker_present = isinstance(combat, dict) and "chapter_doll_pause" in combat
        marker = combat.get("chapter_doll_pause") if marker_present else None
        if not armed and not spent and not marker_present:
            return
        if (getattr(self.c, "campaign_chapter_source", None) != "scenario_rag_preview"
                or armed and spent or "bc_doll" not in self.s.done
                or "rina_shadow_calmed" not in self.s.flags):
            raise ValueError("인형 사용 기록과 실제 장면 행동이 일치하지 않습니다.")
        declaration = self.c.choices.get("bc_doll", {}).get("effects", [])
        say = next((row["say"] for row in declaration if isinstance(row, dict)
                    and isinstance(row.get("say"), str)), None)
        if not isinstance(say, str) or not isinstance(self.s.log, list) or not any(
                   isinstance(row, dict) and row.get("choice") == "bc_doll"
                   and isinstance(row.get("events"), list) and say in row["events"]
                   for row in self.s.log):
            raise ValueError("인형을 보여 준 실제 실행 기록을 확인할 수 없습니다.")
        if not marker_present:
            return
        if (not isinstance(marker, dict)
                or set(marker) != {"schema", "target", "until_round"}
                or marker.get("schema") != CHAPTER_DOLL_PAUSE_SCHEMA
                or type(marker.get("until_round")) is not int or marker["until_round"] != 1
                or not isinstance(marker.get("target"), str)
                or armed or not spent or combat.get("enc") != "shadows"
                or self.s.room != "bell_chamber" or type(combat.get("round")) is not int
                or combat["round"] < 1 or not isinstance(combat.get("enemies"), dict)):
            raise ValueError("그림자 한 라운드 정지 기록이 올바르지 않습니다.")
        targets = sorted(identifier for identifier, enemy in combat["enemies"].items()
                         if isinstance(identifier, str) and isinstance(enemy, dict)
                         and enemy.get("kind") == "shadow" and enemy.get("id") == identifier)
        if not targets or marker["target"] != targets[0]:
            raise ValueError("인형에 반응한 그림자 대상을 확인할 수 없습니다.")


    def _chapter_bind_doll_pause(self):
        """첫 차례 전에 대상을 한 번 고정하여 적 선행 공격에도 적용합니다."""
        combat = self.s.combat
        if (getattr(self.c, "campaign_chapter_source", None) != "scenario_rag_preview"
                or not combat):
            return
        self._validate_chapter_doll_state()
        if (not self.s.vars.get("chapter_doll_armed") or self.s.vars.get("chapter_doll_spent")
                or combat.get("enc") != "shadows" or self.s.room != "bell_chamber"
                or combat.get("round") != 1 or "chapter_doll_pause" in combat):
            return
        targets = sorted(identifier for identifier, enemy in combat["enemies"].items()
                         if enemy["kind"] == "shadow")
        if not targets:
            return
        combat["chapter_doll_pause"] = {"schema": CHAPTER_DOLL_PAUSE_SCHEMA,
                                        "target": targets[0], "until_round": 1}
        self.s.vars.update(chapter_doll_armed=False, chapter_doll_spent=True)


    def _monster_attack(self, monster, attack):
        combat = self.s.combat
        if (getattr(self.c, "campaign_chapter_source", None) == "legacy" and self.s.vars.get("rina_shadow_paused")
                and isinstance(combat, dict) and combat.get("enc") == "shadows" and monster["kind"] == "shadow"):
            # 인형에 반응한 그림자 하나는 이번 차례 공격을 건너뛰고, 효과는 한 번으로 끝납니다.
            self.s.vars["rina_shadow_paused"] = False
            return [Event("combat", "인형을 본 작은 그림자가 멈춰 서서 이번 라운드에는 공격하지 않는다.",
                          {"actor": monster["id"], "effect": "doll_pause", "source_card": "scn-q1-payoff-doll"})]
        marker = combat.get("chapter_doll_pause") if isinstance(combat, dict) else None
        if (getattr(self.c, "campaign_chapter_source", None) == "scenario_rag_preview"
                and isinstance(marker, dict) and marker.get("schema") == CHAPTER_DOLL_PAUSE_SCHEMA
                and marker.get("target") == monster["id"] and monster["kind"] == "shadow"
                and combat.get("enc") == "shadows" and combat.get("round") == 1
                and marker.get("until_round") == 1 and self.s.vars.get("chapter_doll_spent") is True):
            return [Event("combat", "인형에 반응한 그림자는 잠시 멈춰 서서 공격하지 않는다.",
                          {"actor": monster["id"], "round": 1, "effect": "chapter_doll_pause",
                           "source_card": "scn-q1-payoff-doll"})]
        return super()._monster_attack(monster, attack)


    def _chapter_drain_deadline(self):
        """10분이 끝난 뒤 첫 차례에서 추가 공격 없이 완료합니다."""
        if (getattr(self.c, "campaign_chapter_source", None) == "scenario_rag_preview"
                and self.s.vars.get("chapter_drain_active") and self.s.vars.get("drain_active")
                and self.s.combat and self.s.combat["enc"] in {"ending2_hold", "extension_ending2_answered"}
                and self.s.combat["round"] > 100 and not self.hero.down and not self.s.ended):
            self.s.combat["round"] = 100
            return self._end_combat("avoid", "10분 동안 버텼다. 물이 빠지고 종이 제 소리를 되찾는다.")
        return None


    def _monster_turn(self, monster_id):
        events = self._chapter_drain_deadline()
        if events is not None:
            return events
        self._chapter_bind_doll_pause()
        return super()._monster_turn(monster_id)


    def _hero_turn_start(self):
        events = self._chapter_drain_deadline()
        if events is not None:
            return events, False
        self._chapter_bind_doll_pause()
        if (getattr(self.c, "campaign_extension_version", None) and self.s.vars.get("drain_active")
                and self.s.combat and self.s.combat["round"] > 100
                and not (self.s.vars.get("chapter_drain_active") and self.hero.down)):
            self.s.combat["round"] = 100
            return self._end_combat("avoid", "10분 동안 버텼다. 물이 빠지고 종이 제 소리를 되찾는다."), False
        return super()._hero_turn_start()


    def _end_combat(self, outcome, text=None):
        draining = bool(getattr(self.c, "campaign_extension_version", None) and self.s.vars.get("drain_active")
                        and self.s.combat and self.s.combat["enc"] in {"ending2_hold", "extension_ending2_answered"})
        preview_draining = draining and self.s.vars.get("chapter_drain_active")
        rounds = self.s.combat["round"] if self.s.combat else 0
        events = super()._end_combat(outcome, text)
        self._chapter_contract_sync()
        if self.s.scene >= 3:
            _scene3_links(self.s)
        if draining:
            self.s.vars["drain_active"] = False
            if preview_draining:
                self.s.vars.pop("chapter_drain_active", None)
                self.s.vars.pop("chapter_drain_pending", None)
            completed = outcome == "victory" or (outcome == "avoid" and (not preview_draining or rounds >= 100))
            if completed and not self.s.ended:
                elapsed = self.s.minutes - self.s.vars["drain_started_at"]
                events += self._pass_time(max(0, 10 - elapsed))
                events += self._campaign_finish("drain")
        return events


    def _campaign_finish(self, kind, keeper=None):
        if self.s.vars.get("campaign_finished"):
            return []
        events = []
        if kind == "flee" and self.s.room not in {"well_side", "village_square"}:
            raise ValueError("포기 결말은 실제 지상에 도착한 뒤에만 확정할 수 있습니다.")
        self.s.flags.add("ending_" + kind)
        self.s.vars.pop("chapter_drain_pending", None)
        self.s.vars.pop("chapter_drain_active", None)
        self.s.vars.update(campaign_finished=True, campaign_ending=kind, seal_restored=kind != "flee")
        events += self._campaign_source_disclosure("scn-s6-ending-" + kind)
        if kind == "toll":
            self.s.vars["bell_keeper"] = keeper
            if "sera_pledge" in self.s.flags and keeper == "sera":
                events += self._campaign_source_disclosure("scn-q9-ending-pledge")
            elif "found_rota" in self.s.flags and keeper != "player":
                events += self._campaign_source_disclosure("scn-q3-ending-rota")
            events += self._apply([{"gold_cp": 10000}, {"inspiration": True}], self.hero)
            self.s.vars["inn_free_lodging"] = True
        elif kind == "drain":
            events += self._apply([{"gold_cp": 15000}, {"give": "cloak_protection"}], self.hero)
            if getattr(self.c, "campaign_chapter_source", None) == "scenario_rag_preview":
                self.s.flags.add("got_cloak_of_protection")
        events += self._campaign_source_disclosure("scn-e-reward-" + kind)
        self.s.ended = "campaign_" + kind
        events.append(Event("end", {"toll": "결말 · 살아 있는 목소리로 종을 잇다", "drain": "결말 · 수문을 복구하다", "flee": "결말 · 마을을 떠나다"}[kind],
                            {"ending": kind, "source_card": "scn-s6-ending-" + kind}))
        return events
