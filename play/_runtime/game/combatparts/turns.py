"""능력치·주문 수치, 전투 시작·차례 넘기기·끝내기, 전투 선택지."""
from game.combatparts.base import *  # noqa: F401,F403  (상수·도우미·import를 원래 파일과 똑같이 씀)


class TurnMixin:
    # ================================================================== 캐릭터 전투 수치
    def class_value(self, char, key, default=0):
        """rules.json class_levels에서 이 캐릭터의 직업·레벨 값을 읽는다 (예: 도적 sneak_dice)."""
        return self.c.rules["class_levels"].get(char.cls, {}).get(str(char.level), {}).get(key, default)


    def init_resources(self, char):
        """레벨 표의 사용 횟수로 채운다 (긴 휴식·레벨업)."""
        table = self.c.rules["class_levels"].get(char.cls, {}).get(str(char.level), {})
        # 주문 슬롯 목록을 복사하여 사용 횟수가 줄어도 원본 직업·레벨 표는 유지합니다.
        char.resources = {k: (list(v) if isinstance(v, list) else v) for k, v in table.items() if k != "sneak_dice"}


    def armor_class(self, char):
        """[SRD p.92] 방어구 기본값 + 민첩(상한) + 방패 2, Defense +1 [SRD p.88], 점액 부식 −n [SRD p.290]."""
        arm = self.c.rules["armor"][char.armor]
        dex = char.mod("dex") if arm["dex_max"] is None else min(char.mod("dex"), arm["dex_max"])
        ac = arm["base"] + dex - (char.armor_penalty if char.armor != "none" else 0)
        if char.shield:
            ac += self.c.rules["shield_bonus"]
        if char.fighting_style == "defense" and char.armor != "none":
            ac += 1
        return ac


    def weapon_proficient(self, char, wid):
        """무기 숙련 여부. martial_finesse_light = 도적처럼 군용 무기 중 Finesse·Light 무기만 숙련."""
        w = self.c.rules["weapons"][wid]
        if w["category"] == "simple":
            return "simple" in char.weapon_profs
        if "martial" in char.weapon_profs:
            return True
        return "martial_finesse_light" in char.weapon_profs and ("finesse" in w["props"] or "light" in w["props"])


    def weapon_attack(self, char, wid):
        """(능력치, 명중 보너스). 근접=근력, 원거리=민첩, Finesse=둘 중 높은 것 [SRD p.15]."""
        w = self.c.rules["weapons"][wid]
        if "finesse" in w["props"]:
            ab = max(("str", "dex"), key=char.mod)
        elif w["kind"] == "ranged":
            ab = "dex"
        else:
            ab = "str"
        bonus = char.mod(ab) + (char.proficiency_bonus if self.weapon_proficient(char, wid) else 0)
        return ab, bonus - char.weapon_penalty.get(wid, 0)


    def spell_attack_bonus(self, char):
        """주문 시전 능력 수정치와 숙련 보너스로 주문 명중 보너스를 구합니다."""
        return char.mod(char.spellcasting) + char.proficiency_bonus      # [SRD p.106]


    def spell_dc(self, char):
        """주문 시전 능력과 숙련 보너스로 상대가 넘어야 할 주문 구원 DC를 구합니다."""
        return 8 + char.mod(char.spellcasting) + char.proficiency_bonus  # [SRD p.106]


    def _slot_level(self, char, level):
        """쓸 수 있는 가장 낮은 슬롯 레벨 (없으면 None). 상위 슬롯 사용은 자동 [보완]."""
        slots = char.resources.get("slots", [])
        for lv in range(level, len(slots) + 1):
            if slots[lv - 1] > 0:
                return lv
        return None

    # ================================================================== 레벨업 [SRD p.23]
    def _level_up(self, char, to_level):
        """to_level까지 한 단계씩 올린다 ({"level_up": n} 효과, 전투 시험장의 레벨 맞추기)."""
        events = []
        fixed = self.c.rules["fixed_hp_per_level"][char.cls]
        while char.level < to_level:
            char.level += 1
            gain = fixed + char.mod("con")   # 고정 HP 방식 [SRD p.23 Fixed Hit Points by Class]
            char.hp_max += gain
            char.hp += gain
            char.hd_left += 1
            self.init_resources(char)        # 새 레벨의 사용 횟수로 채움 [보완]
            events.append(Event("status", f"{josa(char.name, '가')} {char.level}레벨이 되었다. 최대 HP +{gain} → {char.max_hp}"))
        return events

    # ================================================================== 전투 시작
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
        hero_init = d + hero.mod("dex")
        tag = " (기습당함: 불리)" if surprised and not adv else " (이점)" if adv and not surprised else ""
        events.append(Event("check", f"{hero.name}의 우선권: d20 {rolls if len(rolls) > 1 else d} {hero.mod('dex'):+d} = {hero_init}{tag}",
                            {"char": hero.id, "actor": hero.id, "side": "player", "test": "initiative",
                             "roll": d, "rolls": rolls, "mod": hero.mod("dex"), "total": hero_init}))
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


    def living_enemies(self):
        """아직 싸우는 적 (out이 ""인 것). out = "dead"(쓰러짐) / "fled"(달아남)."""
        return [m for m in self.s.combat["enemies"].values() if not m["out"]]


    def wound_text(self, m):
        """적 HP 숫자 대신 화면에 보여 줄 상태 말 (멀쩡함 / 다침 / 피투성이)."""
        if m["hp"] >= m["hp_max"]:
            return "멀쩡함"
        return "피투성이" if m["hp"] * 2 <= m["hp_max"] else "다침"     # Bloodied = 절반 이하 [SRD p.16]

    # ================================================================== 진행
    def _run_until_hero(self):
        """적의 차례를 진행하다 주인공 입력을 받을 차례에 멈춥니다.

        전투 종료·게임 오버도 중단 조건입니다. 각 차례가 만든 Event를 모아 반환하며,
        반복 상한은 잘못된 전투 상태에서 무한 반복되는 것을 드러내는 안전장치입니다."""
        events = []
        for _ in range(5000):
            cb = self.s.combat
            if not cb or self.s.ended:
                return events
            who = cb["order"][cb["idx"]]
            if who == "hero":
                ev, ready = self._hero_turn_start()
                events += ev
                if ready:
                    return events
            else:
                events += self._monster_turn(who)
            if self.s.ended == "game_over" and self.s.combat:
                # 사망으로 끝난 전투도 승리·안정 패배와 같은 종료 기록을 남깁니다.
                events += self._end_combat("defeat")
            if not self.s.combat or self.s.ended:
                return events
            events += self._check_end()
            if not self.s.combat:
                return events
            self._next_slot()
        raise RuntimeError("전투가 끝나지 않음")


    def _next_slot(self):
        """순서표의 다음 칸으로 이동하고 끝에 닿으면 라운드를 하나 올립니다."""
        cb = self.s.combat
        cb["idx"] += 1
        if cb["idx"] >= len(cb["order"]):
            cb["idx"] = 0
            cb["round"] += 1


    def _hero_turn_start(self):
        """주인공 차례 시작. (Event 목록, 선택지를 받을 준비가 됐는지)를 돌려준다.
        쓰러져 있으면 죽음 구원만 굴리고 False — 혼자 안정 상태가 되면 1인 패배로 게임 오버."""
        cb, hero = self.s.combat, self.hero
        cb["dodging"] = False                                # Dodge는 다음 턴 시작까지 [SRD 용어집]
        cb["turn"] = {"action": 1, "bonus": 1, "sneak": False, "surged": False, "slot_spent": False}
        events = [Event("combat", f"— {cb['round']}라운드: {hero.name}의 차례 —", {"round": cb["round"]})]
        if not hero.down:
            return events, True
        # 쓰러짐: 자기 턴마다 죽음 구원 [SRD p.17-18]. 적은 쓰러진 캐릭터를 공격하지 않음 [보완 05-6 D2]
        if "dying" in hero.conditions:
            events += self._death_save(hero)
        if "dead" in hero.conditions:
            return events, False
        if not hero.down:
            events.append(Event("status", f"{josa(hero.name, '가')} 다시 일어선다!"))
            return events, True
        if "stable" in hero.conditions:                      # 혼자 쓰러진 채 안정 → 1인 패배 [보완 05-6 D4]
            events += self._end_combat("defeat")
            self.s.ended = "game_over"
            events.append(Event("end", f"전투에서 쓰러져 패배했다. 게임 오버. 체크포인트({self.checkpoint_label})에서 다시 시작할 수 있다."))
        return events, False


    def _end_hero_turn(self):
        cb = self.s.combat
        g = cb.get("guided")
        if g and g["round"] < cb["round"]:                 # Guiding Bolt: 다음 턴이 끝날 때까지 [SRD p.138]
            cb["guided"] = None
        self._next_slot()
        return self._run_until_hero()


    def _check_end(self):
        """싸울 수 있는 적이 더 없으면 승리 종료를 실행하고, 아니면 빈 결과를 반환합니다."""
        if self.s.combat and not self.living_enemies():
            return self._end_combat("victory")
        return []


    def _end_combat(self, outcome, text=None):
        """전투 결과를 기록하고 장면의 결과별 후속 효과로 돌아갑니다.

        NPC 전투 상태와 붙잡힘을 정리하고 s.combat을 비웁니다.
        승패·경험치를 기록하며, 패배가 아닌 결과에는 경과 시간과 on_end 효과를 적용합니다.
        반환되는 Event를 통해 화면과 대화 처리가 실제 종료 이유를 읽습니다."""
        cb = self.s.combat
        enc_id, rounds, hero = cb["enc"], cb["round"], self.hero
        self._sync_npc_combat(cb)
        self.s.combat = None
        hero.conditions.pop("grappled", None)
        if hero.conditions.get("restrained") == "grapple":
            hero.conditions.pop("restrained")
        events = [Event("say", text)] if text else []
        events.append(Event("combat", f"전투 종료: {OUTCOME_KO[outcome]} ({rounds}라운드)",
                            {"outcome": outcome, "encounter": enc_id, "rounds": rounds, "xp": cb["xp"]}))
        self.s.vars[f"combat:{enc_id}"] = outcome
        self.s.vars["xp"] = self.s.vars.get("xp", 0) + cb["xp"]
        if outcome != "defeat":
            events += self._pass_time(max(1, math.ceil(rounds * 6 / 60)))   # 1라운드 = 6초 [SRD p.13]
            events += self._apply(cb["on_end"].get(outcome, []), hero)
        return events

    # ================================================================== 선택지
    def combat_choices(self):
        """현재 차례의 남은 행동·보너스 행동과 자원에 맞는 전투 선택지를 만듭니다.

        cmb: 형식 ID에 공격 방식·주문·대상을 담아 Engine.available_choices로 전달합니다.
        선택지 표시는 실행 전 단계이며 실제 횟수 소모와 굴림은 combat_choose가 처리합니다."""
        cb, hero = self.s.combat, self.hero
        t, out = cb["turn"], []
        foes = self.living_enemies()
        spells = self.c.rules["spells"]
        n = [0]

        def add(cid, label, key=None):
            if key is None:
                n[0] += 1
                key = str(n[0])
            out.append(ChoiceView(cid, label, [hero.id], hero.id, key=key))

        if t["action"] > 0:
            if self.c.encounters[cb["enc"]].get("npc_card_id"):
                unarmed_bonus = hero.mod("str") + hero.proficiency_bonus
                for m in foes:
                    add(f"cmb:unarmed:{m['id']}", f"맨손 공격 → {m['name']} [명중 {unarmed_bonus:+d}, 피해 {max(0, 1 + hero.mod('str'))}]")
                    add(f"cmb:subdue:{m['id']}", f"맨손으로 제압 → {m['name']} [명중 {unarmed_bonus:+d}, 0 HP 대신 1 HP·기절]")
            for wid in hero.weapons:
                w = self.c.rules["weapons"][wid]
                ab, bonus = self.weapon_attack(hero, wid)
                for m in foes:
                    add(f"cmb:attack:{wid}:{m['id']}", f"공격: {w['name']} → {m['name']} ({self.wound_text(m)}) [명중 {bonus:+d}, 피해 {spread(w['damage'], hero.mod(ab))}]")
            for sid in hero.cantrips + hero.spells:
                sp = spells[sid]
                # Action Surge의 추가 행동은 Magic 불가, 슬롯은 턴당 한 번만 사용 [SRD p.48·105].
                if (sp["time"] != "action" or t["surged"]
                        or (sp["level"] and (t.get("slot_spent") or self._slot_level(hero, sp["level"]) is None))):
                    continue
                slot = f", 슬롯 {self._slot_level(hero, sp['level'])}" if sp["level"] else ""
                if sp["kind"] in ("attack", "save", "missile"):
                    for m in foes:
                        add(f"cmb:cast:{sid}:{m['id']}", f"주문: {sp['name']} → {m['name']} ({self.wound_text(m)}){slot}")
                elif sp["kind"] == "heal" and hero.hp < hero.max_hp:
                    add(f"cmb:cast:{sid}:self", f"주문: {sp['name']} (자신 치유{slot})")
                elif sp["kind"] == "ward" and hero.concentration != sid and self.s.has_item(sp["material"]):
                    add(f"cmb:cast:{sid}:self", f"주문: {sp['name']} (성수 1병 소모, 집중{slot})")
            if self.s.has_item("holy_water"):
                for m in foes:
                    add(f"cmb:holy:{m['id']}", f"성수 투척 → {m['name']} (남은 {self.s.inventory['holy_water']}병)")
            if (not t["surged"] and "turn_undead" in hero.features and hero.resources.get("channel_divinity", 0) > 0
                    and any(self.c.monsters[m["kind"]]["type"] == "undead" for m in foes)):
                add("cmb:turn", f"언데드 퇴치 (신성 전달 남은 {hero.resources['channel_divinity']}회)")
            if "grappled" in hero.conditions:
                g = next(iter(hero.conditions["grappled"].values()))
                add("cmb:escape", f"붙잡힘에서 벗어난다 (근력(운동)/민첩(곡예) DC {g['dc']})")
            add("cmb:dodge", "회피 (다음 차례까지 공격받을 때 불리)")
            for i, opt in enumerate(self.c.encounters[cb["enc"]].get("options", []), 1):
                if opt["result"] == "retreat" and ("grappled" in hero.conditions or "restrained" in hero.conditions):
                    continue                                   # 속도 0이면 물러날 수 없다 [SRD 용어집 Grappled]
                if self.cond(opt.get("requires"), hero):
                    add(f"cmb:option:{opt['id']}", opt["label"], key=f"x{i}")
        if t["bonus"] > 0:
            for i, item_id in enumerate(self.c.use_order, 1):   # 물약은 보너스 행동 [SRD p.99]
                if self.s.has_item(item_id) and self._usable(hero, self.c.items[item_id]["use"]):
                    add(f"cmb:use:{item_id}", f"(보너스) {self.c.items[item_id]['use']['label']}", key=f"b{i}")
            if "second_wind" in hero.features and hero.resources.get("second_wind", 0) > 0 and hero.hp < hero.max_hp:
                add("cmb:wind", f"(보너스) 숨 고르기: 체력 {spread('1d10', hero.level)} 회복 (남은 {hero.resources['second_wind']}회)", key="b8")
            for sid in hero.spells:
                sp = spells[sid]
                if (sp["time"] == "bonus" and not t.get("slot_spent")
                        and hero.hp < hero.max_hp and self._slot_level(hero, sp["level"])):
                    add(f"cmb:cast:{sid}:self", f"(보너스) 주문: {sp['name']} (자신 치유, 슬롯 {self._slot_level(hero, sp['level'])})", key="b9")
        if (t["action"] == 0 and not t["surged"] and "action_surge" in hero.features
                and hero.resources.get("action_surge", 0) > 0):
            add("cmb:surge", "행동 연쇄: 행동을 한 번 더 한다", key="v")
        add("cmb:end", "차례를 마친다", key="z")
        return out


    def combat_choose(self, cid):
        """검증된 전투 선택지를 받아 사용 횟수를 소모하고 해당 행동을 실행합니다.

        Engine.choose에서 현재 선택지인지 확인한 뒤 호출됩니다.
        공격·주문·물품·직업 기능별 처리를 마치면 승패를 확인하고,
        더 할 수 있는 행동이 없을 때는 다음 차례로 진행하여 Event 목록을 반환합니다."""
        parts = cid.split(":")[1:]
        kind = parts[0]
        cb, hero = self.s.combat, self.hero
        t = cb["turn"]
        if kind == "end":
            return self._end_hero_turn()
        if kind == "option":
            opt = next(o for o in self.c.encounters[cb["enc"]]["options"] if o["id"] == parts[1])
            return self._end_combat(opt["result"], opt.get("text"))
        events = []
        if kind == "attack":
            t["action"] -= 1
            events += self._hero_weapon_attack(parts[1], cb["enemies"][parts[2]])
        elif kind in {"unarmed", "subdue"}:
            t["action"] -= 1
            events += self._hero_unarmed_attack(cb["enemies"][parts[1]], subdue=kind == "subdue")
        elif kind == "cast":
            sp = self.c.rules["spells"][parts[1]]
            t["bonus" if sp["time"] == "bonus" else "action"] -= 1
            events += self._cast(parts[1], None if parts[2] == "self" else cb["enemies"][parts[2]])
        elif kind == "holy":
            t["action"] -= 1
            events += self._holy_water(cb["enemies"][parts[1]])
        elif kind == "turn":
            t["action"] -= 1
            events += self._turn_undead()
        elif kind == "escape":
            t["action"] -= 1
            events += self._escape_grapple()
        elif kind == "dodge":
            t["action"] -= 1
            cb["dodging"] = True
            events.append(Event("combat", f"{josa(hero.name, '가')} 몸을 낮추고 공격을 피할 준비를 한다."))
        elif kind == "use":
            t["bonus"] -= 1
            events += self._use_item(parts[1], hero)
        elif kind == "wind":                                   # [SRD p.47] 보너스 행동, 1d10 + 전사 레벨
            t["bonus"] -= 1
            hero.resources["second_wind"] -= 1
            r, _ = self.dice.roll("1d10")
            before, hero.hp = hero.hp, min(hero.max_hp, hero.hp + r + hero.level)
            events.append(Event("status", f"숨 고르기: 체력 {hero.hp - before} 회복. HP {before} → {hero.hp}/{hero.max_hp}"))
        elif kind == "surge":                                  # [SRD p.47] 행동 1회 추가 (Magic 행동 제외)
            hero.resources["action_surge"] -= 1
            t["action"] += 1
            t["surged"] = True
            events.append(Event("combat", f"{josa(hero.name, '가')} 한계를 넘어 한 번 더 움직인다! (행동 연쇄)"))
        if self.s.combat and not self.s.ended:
            events += self._check_end()
        if self.s.combat and not self.s.ended:
            if not [v for v in self.combat_choices() if v.id != "cmb:end"]:
                events += self._end_hero_turn()                # 더 할 것이 없으면 자동으로 차례 종료
        return events
