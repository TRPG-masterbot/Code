"""장면별 마법·장비 상태와 규칙 덮어쓰기(방어도·판정·내성·죽음 내성), 시간·마법 선택지."""
from campaignparts.base import *  # noqa: F401,F403  (상수·도우미·import를 원래 파일과 똑같이 씀)


class ChapterRulesMixin:

    def _chapter_contract_sync(self):
        """실제 행동·전투가 확정한 동일 의미의 완료 상태만 연결합니다."""
        if getattr(self.c, "campaign_chapter_source", None) != "scenario_rag_preview":
            return
        progress, flags = self.s.vars, self.s.flags
        if progress.get("gears_oiled") is True or progress.get("gears_serviced") is True:
            progress["gears_oiled"] = progress["gears_serviced"] = True
        for flag, variable in (("halvik_hole_found", "halvik_breach_evidence"),
                               ("shadows_resolved", "shadows_resolved")):
            if flag in flags or progress.get(variable) is True:
                flags.add(flag)
                progress[variable] = True


    def _campaign_resolve_requested_ending(self):
        """기존 완료 처리를 한 경로로 사용하며 포기는 실제 귀환만 시작합니다."""
        events = []
        if self.s.vars.pop("extension_ending_drain", False):
            self.s.vars["chapter_drain_pending"] = True
            events.append(Event("say", "수문실로 돌아가 양쪽 기어를 유지하며 물을 빼기로 했다. 먼저 왔던 길을 따라 수문실로 돌아가자."))
        if self.s.vars.pop("extension_drain_start", False):
            events += self._chapter_start_drain()
        keeper = self.s.vars.pop("extension_ending_toll", None)
        if keeper:
            events += self._campaign_finish("toll", keeper)
        if self.s.vars.pop("extension_ending_flee", False):
            self.s.vars.pop("chapter_drain_pending", None)
            self.s.vars["campaign_flee_pending"] = True
            events += self._enter("belfry_stair")
            events.append(Event("say", "복구를 포기하고 돌아가기로 했다. 올라온 길과 준비한 밧줄을 따라 지상으로 돌아가자."))
        return events


    def _chapter_drain_ready(self):
        """조회만으로 상태를 바꾸지 않고 현재 기어 준비를 확인합니다."""
        progress = self.s.vars
        if (getattr(self.c, "campaign_chapter_source", None) != "scenario_rag_preview"
                or self.s.room != "sluice_works" or self.s.combat or self.s.pending or self.s.ended
                or not progress.get("chapter_drain_pending") or not progress.get("chapter_gears_committed")
                or progress.get("chapter_gears_choice") not in CHAPTER_GEAR_CHOICES
                or "sluice_closed" not in self.s.flags or progress.get("campaign_flee_pending")
                or self.s.flags.intersection({"ending_toll", "ending_drain", "ending_flee"})):
            return False
        crew = progress.get("chapter_gears_crew")
        return ((crew == "armor" and "armor_calmed" in self.s.flags)
                or (crew == "solo" and self.s.has_item("rope") and self.s.has_item("iron_spikes")))


    def _chapter_start_drain(self):
        """실제 준비를 마친 수문실에서만 배수를 시작합니다.

        sw_gears_*의 판정과 갑옷 자동 성공을 다시 굴리지 않습니다.
        원문에 없는 라운드별 행동 비용이나 적 수 변경은 추가하지 않습니다.
        """
        progress = self.s.vars
        if not self._chapter_drain_ready():
            raise ValueError("수문실에서 양쪽 기어의 준비와 복구 계획을 먼저 확인해야 합니다.")
        progress.update(drain_started_at=self.s.minutes, drain_active=True, chapter_drain_active=True)
        encounter = "extension_ending2_answered" if "answered_the_call" in self.s.flags else "ending2_hold"
        events = [Event("say", "양쪽 기어를 유지하자 물이 빠지기 시작한다. 배수가 끝나려면 열 분 동안 버텨야 한다.")]
        return events + self.start_combat(encounter)


    def _chapter_ward_ready(self):
        """전투 밖 보호 기도를 실제로 시전할 수 있는지 확인합니다."""
        spell = self.c.rules["spells"][CHAPTER_WARD_SPELL]
        hero = self.hero
        return bool(getattr(self.c, "campaign_chapter_source", None) == "scenario_rag_preview"
            and self.s.room == "belfry_stair" and not self.s.combat and not self.s.pending and not self.s.ended
            and hero.can_act() and hero.cls == "cleric" and CHAPTER_WARD_SPELL in hero.spells
            and hero.concentration != CHAPTER_WARD_SPELL and CHAPTER_WARD_SPELL not in hero.conditions
            and self.s.has_item(spell["material"]) and self._slot_level(hero, spell["level"]) is not None)


    def _chapter_cast_ward(self):
        """기존 보호 주문의 자원·집중·지속 시간을 전투 밖 시전에 연결합니다.

        전투 중 _cast와 동일한 규칙 표를 사용하되, 없는 전투 차례를 만들지는 않습니다.
        원문 행동의 공개 문장과 완료 기록은 이어지는 _run_choice가 처리합니다.
        """
        if not self._chapter_ward_ready():
            raise ValueError("보호 기도에 필요한 성수와 주문 슬롯, 시전 상태를 먼저 확인해야 합니다.")
        spell, hero = self.c.rules["spells"][CHAPTER_WARD_SPELL], self.hero
        level = self._slot_level(hero, spell["level"])
        hero.resources["slots"][level - 1] -= 1
        self.s.inventory[spell["material"]] -= 1
        self._end_concentration(hero)
        hero.concentration = CHAPTER_WARD_SPELL
        hero.conditions[CHAPTER_WARD_SPELL] = spell["minutes"]
        return [Event("spell", f"보호 기도: {level}레벨 주문 슬롯과 성수 한 병을 사용했다. 보호 효과에 집중한다 (최대 {spell['minutes']}분).",
                      {"spell": CHAPTER_WARD_SPELL, "level": level, "material": spell["material"],
                       "minutes": spell["minutes"], "concentration": True, "source_card": "scn-h-cleric-protection"})]


    def _scene3_attuned(self, item, char=None):
        return ((char is None or char.id == self.hero.id) and self.s.has_item(item)
                and item in self.s.vars.get("attuned_items", []))


    def _chapter_magic_enabled(self):
        return getattr(self.c, "campaign_chapter_source", None) == "scenario_rag_preview"


    def _chapter_cloak_active(self, item, char=None):
        """소유·착용·동조가 모두 맞는 한 벌의 망토만 효과를 냅니다."""
        return (self._chapter_magic_enabled() and self._scene3_attuned(item, char)
                and self.s.vars.get("magic_loadout", {}).get("cloak") == item)


    def _chapter_caster(self, char):
        return (isinstance(char.spellcasting, str) and char.spellcasting in ABILITY_KO
                and bool(char.cantrips or char.spells))


    def _chapter_mace_ready(self, char):
        return (self._chapter_magic_enabled() and char.id == self.hero.id
                and self.s.has_item("mace_plus1") and "mace_plus1" in char.weapons)


    def armor_class(self, char):
        value = super().armor_class(char)
        if (self._chapter_magic_enabled() and char.id == self.hero.id and char.shield is True
                and self.s.has_item("shield_plus1")
                and self.s.vars.get("magic_loadout", {}).get("shield") == "shield_plus1"):
            value += 1  # 일반 방패의 +2는 원본 계산에 이미 포함되어 있습니다.
        return value + int(self._chapter_cloak_active("cloak_protection", char))


    def weapon_attack(self, char, wid):
        ability, bonus = super().weapon_attack(char, wid)
        return ability, bonus + int(wid == "mace_plus1" and self._chapter_mace_ready(char))


    def combat_choices(self):
        rows = super().combat_choices()
        return [row for row in rows if not row.id.startswith("cmb:attack:mace_plus1:")
                or self._chapter_mace_ready(self.hero)]


    def _hero_weapon_attack(self, wid, target):
        if wid != "mace_plus1":
            return super()._hero_weapon_attack(wid, target)
        if not self._chapter_mace_ready(self.hero):
            raise ValueError("실제로 소유하고 준비한 마법 철퇴만 사용할 수 있습니다.")
        # 이 철퇴는 근접·비기교 무기입니다. 원본 굴림·피해·저항 처리를 재사용하며
        # 비마법 무기에만 해당하는 점액 부식은 적용하지 않습니다.
        weapon = self.c.rules["weapons"][wid]
        ability, bonus = self.weapon_attack(self.hero, wid)
        hit, critical, _mode_used, event = self._attack_roll(target, bonus, weapon["name"] + " 공격")
        if not hit:
            return [event]
        damage, rolls = self._roll_damage(weapon["damage"], critical)
        modifier = self.hero.mod(ability)
        why = weapon["name"]
        return [event] + self._hurt_monster(target, max(0, damage + modifier),
                                           weapon["type"], critical, why)


    def _apply(self, effects, actor):
        before = self.s.inventory.get("mace_plus1", 0)
        events = super()._apply(effects, actor)
        if (self._chapter_magic_enabled() and self.s.inventory.get("mace_plus1", 0) > before
                and "mace_plus1" not in self.hero.weapons):
            self.hero.weapons.append("mace_plus1")
            events.append(Event("status", "+1 철퇴를 공격에 사용할 수 있게 준비했다.",
                                {"item": "mace_plus1", "equipped": True}))
        return events


    def roll_check(self, char, chk, method_index=None):
        selected = self.selected_check(char, chk, method_index)
        if (selected.get("ability") != "dex" or selected.get("skill") != "stealth"
                or not self._chapter_cloak_active("cloak_elvenkind", char)):
            return super().roll_check(char, chk, method_index)
        modifier, name = self.check_mod(char, selected)
        mode = _mode(True, "poisoned" in char.conditions)
        die, rolls = self.dice.d20(mode)
        total, dc = die + modifier, selected["dc"]
        success = total >= dc
        tag = " (엘프의 망토: 이점)" if mode == "advantage" else " (망토의 이점·중독의 불리 상쇄)"
        text = (f"{char.name}의 {name} 판정: d20 {rolls if len(rolls) > 1 else die} "
                f"{modifier:+d} = {total} vs DC {dc} → {'성공' if success else '실패'}{tag}")
        return success, Event("check", text, {"char": char.id, "roll": die, "rolls": rolls,
            "mod": modifier, "total": total, "dc": dc, "success": success,
            "method_index": method_index, "ability": selected["ability"],
            **{key: selected[key] for key in ("skill", "tool") if key in selected}})


    def check_mod(self, char, chk):
        modifier, label = super().check_mod(char, chk)
        if (getattr(self.c, "campaign_chapter_source", None) == "scenario_rag_preview"
                and chk.get("tool") == "tinkers_tools"):
            label = label.replace("tinkers_tools", "땜장이 도구")
        if self._scene3_attuned("luckstone", char):
            modifier += 1
            label += " · 행운석 +1"
        if (self._scene3_attuned("gloves_swimming_climbing", char)
                and chk.get("ability") == "str" and chk.get("skill") == "athletics"
                and chk.get("movement_context") in {"climb", "swim"}):
            modifier += 5
            label += " · 헤엄·등반용 장갑 +5"
        return modifier, label


    def save_mode(self, char, ability, avoids=None, advantage=False):
        if avoids == "poisoned" and self._scene3_attuned("periapt_health", char):
            advantage = True
        return super().save_mode(char, ability, avoids, advantage)


    def roll_save(self, char, ability, dc, advantage=False, avoids=None):
        success, event = super().roll_save(char, ability, dc, advantage, avoids)
        labels = []
        if self._scene3_attuned("luckstone", char):
            labels.append("행운석 +1")
        if self._chapter_cloak_active("cloak_protection", char):
            labels.append("보호의 망토 +1")
        extra = len(labels)
        if extra:
            old_mod, old_total = event.data["mod"], event.data["total"]
            event.data.update(mod=old_mod + extra, total=old_total + extra, success=old_total + extra >= dc)
            success = event.data["success"]
            before, _, after = event.text.partition("→")
            tag = " (이점)" if "(이점)" in after else " (불리)" if "(불리)" in after else ""
            event.text = (before.replace(f"{old_mod:+d} = {old_total}", f"{old_mod + extra:+d} = {old_total + extra}")
                          + "→ " + ("성공" if success else "실패") + tag + " (" + " · ".join(labels) + ")")
        return success, event


    def _death_save(self, char):
        """활성 보호 망토의 보너스만 더하고 원본 죽음·안정화 처리를 따릅니다."""
        if not self._chapter_cloak_active("cloak_protection", char):
            return super()._death_save(char)
        state = char.conditions["dying"]
        natural, _ = self.dice.d20()
        if natural == 20:
            char.conditions.pop("dying")
            char.hp = 1
            return [Event("check", f"{char.name}의 죽음 구원 굴림: d20 20 → 기적처럼 의식을 되찾았다! HP 1/{char.max_hp}")]
        die, note = natural, ""
        if die <= 9 and self.s.has_item(PERIAPT_WOUND):
            # 원본 펜던트는 1도 10으로 바꿉니다. 망토는 주사위 눈을 바꾸지 않습니다.
            note, die = f" (상처 봉합의 부적: {die} → 10)", 10
        bonus = 1 + int(self._scene3_attuned("luckstone", char))
        total = die + bonus
        if die == 1:
            state["fail"] += 2
            result = "실패 2회 (1)"
        elif total >= 10:
            state["success"] += 1
            result = "성공"
        else:
            state["fail"] += 1
            result = "실패"
        labels = "보호의 망토 +1" + (" · 행운석 +1" if bonus == 2 else "")
        events = [Event("check", f"{char.name}의 죽음 구원 굴림: d20 {die}{note} {bonus:+d} = {total} "
                        f"→ {result} (성공 {state['success']} / 실패 {state['fail']}) ({labels})",
                        {"char": char.id, "actor": char.id, "side": "player", "save": "death",
                         "roll": natural, "effective_roll": die, "mod": bonus, "total": total,
                         "dc": 10, "success": die != 1 and total >= 10})]
        if state["fail"] >= 3:
            events += self._die(char, "죽음 구원 실패 3회")
        elif state["success"] >= 3:
            events += self._make_stable(char)
        return events


    def _scene3_next_dawn(self):
        """명시된 세계 시계를 우선하고, 없으면 경과분 0=첫날 새벽으로 둔다.

        1440분 주기는 SRD 규칙 자체가 아니라 절대 시각이 없는 게임의 시계 적용 방식이다.
        긴 휴식 완료마다 재충전하지 않으며 기존 저장의 경과분을 변경하지 않는다.
        """
        progress, now = self.s.vars, self.s.minutes
        explicit = progress.get("next_dawn_minute")
        if type(explicit) is int and explicit > now:
            return explicit
        clock = progress.get("world_clock", {})
        hour = clock.get("hour") if isinstance(clock, dict) else None
        hour = progress.get("world_hour", hour)
        if type(hour) in (int, float) and 0 <= hour < 24:
            minute = clock.get("minute", 0) if isinstance(clock, dict) else 0
            if type(minute) is int and 0 <= minute < 60:
                return now + int((360 - (hour * 60 + minute)) % 1440 or 1440)
        offset = progress.get("world_dawn_offset_minutes", 0)
        if type(offset) is not int:
            offset = 0
        return now + ((offset - now) % 1440 or 1440)


    def _pass_time(self, minutes):
        before = self.s.minutes
        events = super()._pass_time(minutes)
        elapsed = self.s.minutes - before
        # 기존 저장에 명시적인 세계 시계가 있을 때만 그 시계도 함께 진행한다.
        # 시계가 없는 장면1/2의 상태에는 새 필드를 만들지 않는다.
        clock = self.s.vars.get("world_clock")
        if isinstance(clock, dict) and type(clock.get("hour")) in (int, float):
            current = clock["hour"] * 60 + clock.get("minute", 0) + elapsed
            clock.update(hour=int(current // 60) % 24, minute=int(current % 60))
        hour = self.s.vars.get("world_hour")
        if type(hour) in (int, float):
            self.s.vars["world_hour"] = (hour + elapsed / 60) % 24
        return events


    def _scene3_magic_choices(self):
        if self.s.ended or self.s.pending or not self.hero.can_act() or "in_pit" in self.hero.conditions:
            return []
        rows = []
        bound = self.s.vars.get("attuned_items", [])
        room = self.c.rooms[self.s.room]
        safe = room.get("rest") in {"short", "long"} and (self.s.room != "infirmary" or self.s.vars.get("pit_safe"))
        if not self.s.combat and safe and len(bound) < 3:
            for item in SCENE3_MAGIC:
                if self.s.has_item(item) and item not in bound:
                    rows.append(ChoiceView("attune:" + item, self.c.items[item]["name"] + "에 집중해 동조한다 (짧은 휴식 1시간)",
                                           [self.hero.id], self.hero.id, key="attune-" + item))
        turn = self.s.combat.get("turn") if self.s.combat else None
        if (self._scene3_attuned("periapt_health") and self.hero.hp < self.hero.max_hp
                and self.s.minutes >= self.s.vars.get("periapt_health_recharge_at", 0)
                and (not self.s.combat or turn and turn.get("action", 0) > 0 and not turn.get("surged"))):
            left = self._scene3_next_dawn() - self.s.minutes
            rows.append(ChoiceView("magic:periapt_health", f"건강의 펜던트로 {spread('2d4+2')} 회복한다 (마법 행동, 다음 새벽까지 {left // 60}시간 {left % 60}분)",
                                   [self.hero.id], self.hero.id, key="periapt"))
        return rows + self._chapter_magic_choices()


    def _chapter_plain_shield_owned(self):
        setup = self.s.vars.get("setup", {})
        equipped = setup.get("equipped_items", {}) if isinstance(setup, dict) else {}
        return self.s.has_item("shield") or isinstance(equipped, dict) and equipped.get("shield", 0) > 0


    def _chapter_magic_choices(self):
        """현재 상태만 읽습니다. 조회로 물품·장착·동조·충전 상태를 만들지 않습니다."""
        if (not self._chapter_magic_enabled() or self.s.ended or self.s.pending
                or not self.hero.can_act() or any(condition in self.hero.conditions
                    for condition in ("in_pit", "incapacitated", "unconscious", "dead"))):
            return []
        rows, hero = [], self.hero
        bound = self.s.vars.get("attuned_items", [])
        loadout = self.s.vars.get("magic_loadout", {})

        def add(identifier, label):
            rows.append(ChoiceView(identifier, label, [hero.id], hero.id, key=identifier))

        if not self.s.combat:
            if self.s.has_item("shield_plus1") and (loadout.get("shield") != "shield_plus1" or not hero.shield):
                add("equip:shield_plus1", "+1 방패를 든다 (현재 미사용, 방어도 +1 추가)")
            if self._chapter_plain_shield_owned() and (loadout.get("shield") == "shield_plus1" or not hero.shield):
                add("equip:shield", "일반 방패를 든다")
            if hero.shield:
                add("unequip:shield", "들고 있는 방패를 내려놓는다")
            if self.s.has_item("mace_plus1"):
                if "mace_plus1" in hero.weapons:
                    add("unequip:mace_plus1", "+1 철퇴를 공격 준비에서 뺀다 (현재 준비됨)")
                else:
                    add("equip:mace_plus1", "+1 철퇴를 공격에 사용할 수 있게 준비한다")
            for item in ("cloak_elvenkind", "cloak_protection"):
                if self.s.has_item(item) and loadout.get("cloak") != item:
                    state = "동조됨" if item in bound else "동조 필요"
                    add("equip:" + item, josa(self.c.items[item]["name"], "를") + " 입는다 (" + state + ", 망토 한 벌)")
            if loadout.get("cloak"):
                item = loadout["cloak"]
                state = "효과 활성" if self._chapter_cloak_active(item) else "동조 필요"
                add("unequip:cloak", josa(self.c.items[item]["name"], "를") + " 벗는다 (현재 착용, " + state + ")")
            room = self.c.rooms[self.s.room]
            safe = room.get("rest") in {"short", "long"} and (self.s.room != "infirmary" or self.s.vars.get("pit_safe"))
            if safe and hero.hp >= 1:
                for item in CHAPTER_MAGIC_ATTUNED:
                    if (len(bound) < 3 and self.s.has_item(item) and item not in bound
                            and (item != "pearl_power" or self._chapter_caster(hero))):
                        add("attune:" + item, self.c.items[item]["name"] + "에 집중해 동조한다 (짧은 휴식 1시간)")
                for item in (*SCENE3_MAGIC, *CHAPTER_MAGIC_ATTUNED):
                    if self._scene3_attuned(item) and not self.c.items[item].get("cursed"):
                        add("unattune:" + item, self.c.items[item]["name"] + "의 동조를 해제한다 (별도 짧은 휴식 1시간)")
        turn = self.s.combat.get("turn", {}) if self.s.combat else None
        if (self._scene3_attuned("pearl_power") and self._chapter_caster(hero)
                and self.s.minutes >= self.s.vars.get("pearl_power_recharge_at", 0)
                and (not self.s.combat or turn.get("action", 0) > 0 and not turn.get("surged"))):
            current, maximum = hero.resources.get("slots", []), self.class_value(hero, "slots", [])
            for level in range(1, min(3, len(maximum), len(current)) + 1):
                if type(current[level - 1]) is int and 0 <= current[level - 1] < maximum[level - 1]:
                    add(f"magic:pearl_power:{level}", f"마력의 진주로 소모한 {level}레벨 주문 슬롯 하나를 회복한다 (마법 행동)")
        return rows


    def _chapter_equip_magic(self, identifier):
        operation, item = identifier.split(":", 1)
        loadout = self.s.vars.setdefault("magic_loadout", {})
        equipped = operation == "equip"
        if item in {"shield", "shield_plus1"}:
            self.hero.shield = equipped
            loadout["shield"] = "shield_plus1" if equipped and item == "shield_plus1" else None
        elif item == "mace_plus1":
            if equipped:
                self.hero.weapons.append(item)
            else:
                self.hero.weapons.remove(item)
        else:
            loadout["cloak"] = item if equipped else None
        name = self.c.items[item]["name"] if item in self.c.items else "망토"
        return [Event("status", name + (" 장착·준비를 마쳤다." if equipped else " 장착·준비를 해제했다.")
                      + " 동조와 재충전 기록은 유지된다.",
                      {"item": item, "equipped": equipped,
                       "magic_loadout": dict(loadout), "ac": self.armor_class(self.hero)})]


    def _scene3_magic_choose(self, identifier, actor_id, method_index):
        offered = {row.id: row for row in self._scene3_magic_choices()}
        if identifier not in offered or actor_id not in (None, self.hero.id) or method_index is not None:
            raise ValueError("현재 실행할 수 없는 마법 물품 행동입니다.")
        if identifier.startswith(("equip:", "unequip:")):
            return self._chapter_equip_magic(identifier)
        if identifier.startswith(("attune:", "unattune:")):
            releasing = identifier.startswith("unattune:")
            item = identifier.split(":", 1)[1]
            before = self.hero.hp
            events = self._pass_time(60)
            interrupted = (self.s.combat or self.s.ended or self.hero.hp < before or not self.hero.can_act()
                           or any(event.kind == "damage" or event.data.get("test") == "initiative"
                                  or event.kind == "spell" and event.data.get("level", 1) > 0 for event in events))
            if interrupted:
                text = "동조 해제는 이루어지지 않아 기존 동조를 유지한다." if releasing else "동조는 이루어지지 않았다."
                return events + [Event("say", "휴식 중 위험이 닥쳐 집중이 끊겼다. " + text)]
            bound = self.s.vars.setdefault("attuned_items", [])
            if self._chapter_magic_enabled() and (not self.s.has_item(item)
                    or not releasing and (len(bound) >= 3 or item == "pearl_power" and not self._chapter_caster(self.hero))
                    or releasing and (item not in bound or self.c.items[item].get("cursed"))):
                return events + [Event("say", "휴식이 끝났지만 물품의 소유·동조 조건이 달라져 동조 기록은 변경하지 않았다.")]
            if releasing:
                bound.remove(item)
            elif item not in bound:
                bound.append(item)
            text = ("에 한 시간 집중해 동조를 해제했다. 물품의 소유·착용·재충전 기록은 유지된다." if releasing else
                    "에 한 시간 집중해 동조를 마쳤다. 물품을 몸에 지니고 사용할 수 있다.")
            events.append(Event("rest", self.c.items[item]["name"] + text,
                                {"item": item, "attuned": not releasing, "minutes": 60}))
            if self._hd_useful(self.hero):
                self.s.pending = {"type": "hit_dice"}
                events.append(Event("status", "짧은 휴식으로 체력 주사위를 사용할 수 있다."))
            else:
                events += self._finish_short_rest()
            return events
        if identifier.startswith("magic:pearl_power:"):
            level = int(identifier.rsplit(":", 1)[1])
            self.hero.resources["slots"][level - 1] += 1
            if self.s.combat:
                self.s.combat["turn"]["action"] -= 1
            ready = self._scene3_next_dawn()
            self.s.vars["pearl_power_recharge_at"] = ready
            remaining = ready - self.s.minutes
            return [Event("status", f"마력의 진주로 소모한 {level}레벨 주문 슬롯 하나를 회복했다. "
                          f"다음 새벽까지 {remaining // 60}시간 {remaining % 60}분 후 다시 사용할 수 있다.",
                          {"item": "pearl_power", "slot_level": level, "restored": 1,
                           "recharge_at": ready, "magic_action": True})]
        if self.s.combat:
            self.s.combat["turn"]["action"] -= 1
        amount, rolls = self.dice.roll("2d4+2")
        before = self.hero.hp
        self.hero.hp = min(self.hero.max_hp, self.hero.hp + amount)
        ready = self._scene3_next_dawn()
        self.s.vars["periapt_health_recharge_at"] = ready
        remaining = ready - self.s.minutes
        return [Event("status", f"건강의 펜던트: {amount} 회복. "
                      f"HP {before} → {self.hero.hp}/{self.hero.max_hp}. 다음 새벽까지 게임 시간 {remaining // 60}시간 {remaining % 60}분 후 다시 사용할 수 있다.",
                      {"item": "periapt_health", "heal": self.hero.hp - before, "recharge_at": ready})]
