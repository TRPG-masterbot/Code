"""영웅 공격·주문·성수·언데드 퇴치와 몬스터 차례·공격, 집중 유지."""
from game.combatparts.base import *  # noqa: F401,F403  (상수·도우미·import를 원래 파일과 똑같이 씀)


class AttackMixin:
    # ================================================================== PC의 공격
    def _hero_unarmed_attack(self, target, subdue=False):
        """맨손 명중은 d20+근력+숙련, 피해는 1+근력입니다. 제압은 명시적으로 선택합니다."""
        modifier = self.hero.mod("str")
        hit, critical, _, event = self._attack_roll(target, modifier + self.hero.proficiency_bonus, "맨손 공격")
        if not hit:
            return [event]
        damage = max(0, 1 + modifier)
        return [event] + self._hurt_monster(target, damage, "bludgeoning", critical,
                                           f"맨손 1{modifier:+d}", knockout=subdue)


    def _roll_damage(self, expr, crit=False):
        """치명타: 피해 주사위를 두 번 굴림 (수정치는 한 번) [SRD p.15]."""
        m = DICE_EXPR.match(expr)
        count, sides = int(m.group(1) or 1), int(m.group(2))
        bonus = int(m.group(3).replace(" ", "")) if m.group(3) else 0
        rolls = [self.dice.die(sides) for _ in range(count * (2 if crit else 1))]
        return sum(rolls) + bonus, rolls


    def _hero_attack_flags(self, m):
        """주인공이 적 m을 공격할 때의 (이점, 불리). 둘 다 있으면 _mode가 상쇄한다."""
        hero, cb = self.hero, self.s.combat
        adv = bool(cb.get("guided") and cb["guided"]["mid"] == m["id"])
        adv = adv or "restrained" in m["conditions"]
        dis = "poisoned" in hero.conditions or "restrained" in hero.conditions      # [SRD 용어집]
        grapplers = hero.conditions.get("grappled", {})
        dis = dis or (bool(grapplers) and m["id"] not in grapplers)                  # Grappled [SRD 용어집]
        dis = dis or "hidden" in m["conditions"]                                     # 보이지 않는 대상 [SRD p.14]
        return adv, dis


    def _attack_roll(self, m, bonus, label):
        """PC → 몬스터 공격 굴림. (명중, 치명타, 모드, 이벤트)."""
        md = self.c.monsters[m["kind"]]
        adv, dis = self._hero_attack_flags(m)
        mode = _mode(adv, dis)
        if self.s.combat.get("guided") and self.s.combat["guided"]["mid"] == m["id"]:
            self.s.combat["guided"] = None                    # 다음 공격 1회에만 [SRD p.138]
        d, rolls = self.dice.d20(mode)
        total = d + bonus
        crit = d == 20
        hit = d != 1 and (crit or total >= md["ac"])          # 1은 빗나감, 20은 명중 [SRD p.15]
        tag = {"advantage": " (이점)", "disadvantage": " (불리)"}.get(mode, "")
        res = "치명타!" if crit else "명중" if hit else "빗나감"
        text = f"{self.hero.name}의 {label}: d20 {rolls if len(rolls) > 1 else d} {bonus:+d} = {total} vs AC {md['ac']} → {res}{tag}"
        return hit, crit, mode, Event("check", text,
                                     {"char": self.hero.id, "actor": self.hero.id, "side": "player",
                                      "roll": d, "rolls": rolls, "mod": bonus, "total": total,
                                      "ac": md["ac"], "hit": hit, "crit": crit})


    def _hero_weapon_attack(self, wid, m):
        """무기 공격: 공격 굴림 → 피해(+능력 수정치) → 조건이 맞으면 암습 → 몬스터에게 피해 → 점액이면 무기 부식."""
        hero, w = self.hero, self.c.rules["weapons"][wid]
        md = self.c.monsters[m["kind"]]
        ab, bonus = self.weapon_attack(hero, wid)
        hit, crit, mode, ev = self._attack_roll(m, bonus, f"{w['name']} 공격")
        events = [ev]
        if not hit:
            return events
        dmg, rolls = self._roll_damage(w["damage"], crit)
        dmg = max(0, dmg + hero.mod(ab))
        why = w["name"]
        t = self.s.combat["turn"]
        if ("sneak_attack" in hero.features and not t["sneak"] and mode == "advantage"
                and ("finesse" in w["props"] or w["kind"] == "ranged")):
            # Sneak Attack: 이점이 있고 Finesse·원거리 무기. 1인이라 '아군이 5ft 안' 조건은 쓰지 않음 [SRD p.61-62]
            nd = self.class_value(hero, "sneak_dice", 1)
            extra, er = self._roll_damage(f"{nd}d6", crit)
            dmg += extra
            t["sneak"] = True
            why += f" + 암습 {extra}"
        events += self._hurt_monster(m, dmg, w["type"], crit, why)
        if "corrosive_form" in md["traits"] and dmg > 0 and w["kind"] == "melee" and not w.get("thrown"):
            # 비마법 무기: 피해를 준 뒤 명중 −1 누적, −5면 파괴 [SRD p.290]
            hero.weapon_penalty[wid] = hero.weapon_penalty.get(wid, 0) + 1
            if hero.weapon_penalty[wid] >= 5:
                hero.weapons.remove(wid)
                events.append(Event("status", f"{josa(w['name'], '이')} 점액에 녹아 부서졌다!"))
            else:
                events.append(Event("status", f"{josa(w['name'], '이')} 부식되었다 (명중 −{hero.weapon_penalty[wid]})."))
        return events


    def _cast(self, sid, m):
        """주문 시전. rules.json spells의 kind로 처리 방식이 갈린다:
        attack(주문 공격 굴림) / save(대상 구원 실패 시 피해) / missile(자동 명중) / heal(자신 회복) / ward(보호 결계, 집중).
        1레벨 이상 주문은 쓸 수 있는 가장 낮은 슬롯을 쓰고, 높은 슬롯이면 upcast만큼 주사위가 늘어난다."""
        hero, sp = self.hero, self.c.rules["spells"][sid]
        events = []
        up = 0
        if sp["level"]:
            lv = self._slot_level(hero, sp["level"])
            hero.resources["slots"][lv - 1] -= 1
            self.s.combat["turn"]["slot_spent"] = True
            up = lv - sp["level"]
            events.append(Event("status", f"{sp['name']} 시전 (주문 슬롯 {lv}레벨 사용, 남은 슬롯 {hero.resources['slots']})"))
        if sp["kind"] == "attack":
            hit, crit, _, ev = self._attack_roll(m, self.spell_attack_bonus(hero), f"{sp['name']} 주문 공격")
            events.append(ev)
            if hit:
                expr = sp["damage"] if not up else _add_dice(sp["damage"], sp["upcast"], up)
                dmg, rolls = self._roll_damage(expr, crit)
                events += self._hurt_monster(m, dmg, sp["type"], crit, sp["name"])
                if sp.get("guide") and not m["out"]:
                    self.s.combat["guided"] = {"mid": m["id"], "round": self.s.combat["round"]}
                    events.append(Event("status", f"{josa(m['name'], '이')} 빛에 휩싸였다. 다음 공격은 이점을 받는다."))
        elif sp["kind"] == "save":
            ok, ev = self._monster_save(m, sp["save"], self.spell_dc(hero))
            events.append(ev)
            if not ok:
                dmg, rolls = self._roll_damage(sp["damage"])
                events += self._hurt_monster(m, dmg, sp["type"], False, sp["name"])
        elif sp["kind"] == "missile":                           # 자동 명중 [SRD p.146]
            darts = sp["darts"] + up
            total, all_rolls = 0, []
            for _ in range(darts):
                v, r = self._roll_damage(sp["damage"])
                total += v
                all_rolls += r
            events += self._hurt_monster(m, total, sp["type"], False, f"{sp['name']} {darts}발")
        elif sp["kind"] == "heal":
            expr = sp["heal"] if not up else _add_dice(sp["heal"], sp["upcast"], up)
            v, r = self._roll_damage(expr)
            amount = v + hero.mod(hero.spellcasting)
            before, hero.hp = hero.hp, min(hero.max_hp, hero.hp + amount)
            events.append(Event("status", f"{sp['name']}: {amount} 회복. HP {before} → {hero.hp}/{hero.max_hp}"))
        elif sp["kind"] == "ward":                              # [SRD p.157] 성수 소모, 집중 10분
            self.s.inventory[sp["material"]] -= 1
            self._end_concentration(hero)
            hero.concentration = sid
            hero.conditions[sid] = sp["minutes"]
            events.append(Event("status", f"{josa(hero.name, '가')} 보호의 결계를 두른다. 언데드 등은 {josa(hero.name, '를')} 공격할 때 불리 (집중)."))
        return events


    def _monster_save(self, m, ability, dc):
        """몬스터 구원 굴림 (수정치는 monsters.json saves). (성공 여부, Event)."""
        md = self.c.monsters[m["kind"]]
        d, rolls = self.dice.d20()
        total = d + md["saves"][ability]
        ok = total >= dc
        return ok, Event("check", f"{m['name']}의 {ability.upper()} 구원: d20 {d} {md['saves'][ability]:+d} = {total} vs DC {dc} → {'성공' if ok else '실패'}",
                         {"actor": m["id"], "side": "enemy", "roll": d, "rolls": rolls,
                          "mod": md["saves"][ability], "total": total, "dc": dc, "success": ok, "save": ability})


    def _holy_water(self, m):
        """[SRD p.97] 공격 1회 대신. 민첩 구원 DC = 8 + 던진 사람 민첩 + 숙련, 실패 시 마귀·언데드에 2d8 광휘."""
        hero = self.hero
        self.s.inventory["holy_water"] -= 1
        dc = 8 + hero.mod("dex") + hero.proficiency_bonus
        events = [Event("item", f"{josa(hero.name, '가')} 성수를 {m['name']}에게 던진다. (남은 {self.s.inventory['holy_water']}병)")]
        ok, ev = self._monster_save(m, "dex", dc)
        events.append(ev)
        if not ok and self.c.monsters[m["kind"]]["type"] in FIEND_UNDEAD:
            dmg, rolls = self._roll_damage("2d8")
            events += self._hurt_monster(m, dmg, "radiant", False, "언데드 퇴치")
        elif not ok:
            events.append(Event("combat", "성수가 튀었지만 아무 효과가 없다."))
        return events


    def _turn_undead(self):
        """[SRD p.37] 30ft 안의 언데드: 지혜 구원 실패 → Frightened + Incapacitated 1분. 피해를 받으면 끝."""
        hero = self.hero
        hero.resources["channel_divinity"] -= 1
        events = [Event("combat", f"{josa(hero.name, '가')} 성표를 높이 든다! (언데드 퇴치)")]
        for m in self.living_enemies():
            md = self.c.monsters[m["kind"]]
            if md["type"] != "undead":
                continue
            ok, ev = self._monster_save(m, "wis", self.spell_dc(hero))
            events.append(ev)
            if ok:
                continue
            got = [c for c in ("frightened", "incapacitated") if c not in md["condition_immune"]]
            for c in got:
                m["conditions"][c] = TURN_UNDEAD_ROUNDS
            m["conditions"]["turned"] = TURN_UNDEAD_ROUNDS
            names = {"frightened": "겁에 질림", "incapacitated": "행동 불능"}
            events.append(Event("status", f"{m['name']}: {', '.join(names[c] for c in got) or '효과 없음 (면역)'}"))
        return events


    def _escape_grapple(self):
        """[SRD p.182] 행동으로 근력(운동) 또는 민첩(곡예) 판정 vs 탈출 DC."""
        hero = self.hero
        mid, g = next(iter(hero.conditions["grappled"].items()))
        ok, ev = self.roll_check(hero, {"options": [{"ability": "str", "skill": "athletics"},
                                                    {"ability": "dex", "skill": "acrobatics"}], "dc": g["dc"]})
        events = [ev]
        if ok:
            self._release(mid)
            events.append(Event("status", f"{josa(hero.name, '가')} {self.s.combat['enemies'][mid]['name']}에게서 빠져나왔다."))
        return events


    def _release(self, mid):
        """몬스터 mid가 주인공을 붙잡고 있었다면 풀어 준다 (탈출 성공, 그 몬스터가 쓰러짐·달아남).
        hero.conditions["grappled"] = {몬스터 id: {"dc", "restrained"}} — 여러 몬스터가 동시에 붙잡을 수 있는 구조."""
        hero = self.hero
        grapplers = hero.conditions.get("grappled")
        if not grapplers or mid not in grapplers:
            return
        grapplers.pop(mid)
        if not grapplers:
            hero.conditions.pop("grappled")
        if hero.conditions.get("restrained") == "grapple" and not any(g.get("restrained") for g in grapplers.values()):
            hero.conditions.pop("restrained")


    def _hurt_monster(self, m, dmg, dtype, crit, why, knockout=False):
        """몬스터가 피해를 받는 유일한 통로. 면역 → 0, 저항 → 절반, 취약 → 2배를 적용하고,
        0 HP면 Undead Fortitude(좀비) 구원을 먼저 본 뒤 쓰러뜨린다. 문어는 피해를 받으면 먹물을 뿜고 달아난다."""
        md = self.c.monsters[m["kind"]]
        note = ""
        if dtype in md["immune"]:
            dmg, note = 0, " · 면역"
        elif dtype in md["resist"]:
            dmg, note = dmg // 2, " · 저항"
        elif dtype in md["vulnerable"]:
            dmg, note = dmg * 2, " · 취약"
        m["hp"] = max(0, m["hp"] - dmg)
        knocked_out = knockout and m["hp"] == 0
        if knocked_out:
            m["hp"], m["out"] = 1, "unconscious"
            m["conditions"]["unconscious"] = None
        result = "의식을 잃음" if knocked_out else self.wound_text(m) if m["hp"] else "쓰러짐"
        events = [Event("damage", f"{m['name']}에게 {dmg}의 {DTYPE_KO.get(dtype, dtype)} 피해를 주었다 ({why}{note}) → {result}",
                        {"target": m["id"], "amount": dmg, "hp": m["hp"]})]
        if dmg > 0 and "turned" in m["conditions"]:            # Turn Undead는 피해를 받으면 끝 [SRD p.37]
            for c in ("turned", "frightened", "incapacitated"):
                m["conditions"].pop(c, None)
        if knocked_out:
            self._release(m["id"])
            events.append(Event("status", f"{josa(m['name'], '을')} 제압했다. 1 HP로 기절하고 짧은 휴식을 시작한다.",
                                {"target": m["id"], "knockout": True}))
        elif m["hp"] == 0:
            if "undead_fortitude" in md["traits"] and dtype != "radiant" and not crit and dmg > 0:
                ok, ev = self._monster_save(m, "con", 5 + dmg)   # DC 5 + 받은 피해 [SRD p.340]
                events.append(ev)
                if ok:
                    m["hp"] = 1
                    events.append(Event("status", f"{josa(m['name'], '이')} 쓰러졌다가 다시 몸을 일으킨다! (언데드의 강인함)"))
                    return events
            m["out"] = "dead"
            self.s.combat["xp"] += md["xp"]
            self._release(m["id"])
            events.append(Event("status", f"{josa(m['name'], '이')} 쓰러졌다."))
        elif (dmg > 0 and "ink_cloud" in md["traits"] and not m["used"].get("ink")
              and self.c.encounters[self.s.combat["enc"]].get("underwater")):
            # Ink Cloud (1/Day): 물속에서 피해를 받으면 먹물을 뿜고 헤엄쳐 감 [SRD p.349, 원본 scn-v8-octopus]
            m["used"]["ink"] = True
            m["out"] = "fled"
            self._release(m["id"])
            events.append(Event("status", f"{josa(m['name'], '이')} 먹물 구름을 뿜고 물속 깊이 숨어 버렸다."))
        self._sync_npc_combat()
        return events

    # ================================================================== 몬스터 차례
    def _monster_turn(self, mid):
        """몬스터 1마리의 차례. 남은 라운드가 있는 상태를 1 줄이고, 행동 불능이 아니면 첫 번째 공격을 multiattack번 한다.
        몬스터 AI는 단순하다: 대상은 항상 주인공, 쓰러진 주인공은 공격하지 않는다."""
        cb = self.s.combat
        m = cb["enemies"][mid]
        if m["out"]:
            return []
        md = self.c.monsters[m["kind"]]
        for c, left in list(m["conditions"].items()):
            if isinstance(left, int):
                m["conditions"][c] = left - 1
                if m["conditions"][c] <= 0:
                    del m["conditions"][c]
        if "incapacitated" in m["conditions"]:
            return [Event("combat", f"{josa(m['name'], '은')} 겁에 질려 움직이지 못한다.")]
        if not md["attacks"]:
            return []
        hero = self.hero
        if hero.down:                                            # 쓰러진 캐릭터는 공격하지 않음 [보완 05-6 D2]
            return []
        events = []
        for _ in range(md["multiattack"]):                       # Multiattack [SRD 몬스터 블록]
            if hero.down or self.s.ended:
                break
            events += self._monster_attack(m, md["attacks"][0])
        if "shadow_stealth" in md["traits"] and self.c.encounters[cb["enc"]].get("dim_light"):
            # Shadow Stealth: 어둑한 빛·어둠에서 보너스 행동으로 Hide (민첩(은신) DC 15) [SRD p.320, 용어집 Hide]
            d, _ = self.dice.d20()
            if d + md.get("stealth", 0) >= 15:
                m["conditions"]["hidden"] = None
                events.append(Event("combat", f"{josa(m['name'], '이')} 어둠 속으로 스며들어 보이지 않는다."))
        return events


    def _monster_attack(self, m, atk):
        """몬스터 공격 1회: 명중 굴림 vs 주인공 AC → 피해(Engine._damage) → 공격의 추가 효과
        (최대 HP 흡수, 근력 흡수, 붙잡기, 방어구 부식). 추가 효과는 monsters.json attacks의 키로 켜진다."""
        cb, hero = self.s.combat, self.hero
        md = self.c.monsters[m["kind"]]
        adv = "hidden" in m["conditions"] or "restrained" in hero.conditions
        dis = cb["dodging"]
        ward = "protection_from_evil_and_good"
        if ward in hero.conditions and md["type"] in self.c.rules["spells"][ward]["vs_types"]:
            dis = True                                           # [SRD p.157]
        m["conditions"].pop("hidden", None)                      # 공격하면 숨은 상태가 끝남 [SRD 용어집 Hide]
        mode = _mode(adv, dis)
        ac = self.armor_class(hero)
        d, rolls = self.dice.d20(mode)
        total = d + atk["to_hit"]
        crit = d == 20
        hit = d != 1 and (crit or total >= ac)
        tag = {"advantage": " (이점)", "disadvantage": " (불리)"}.get(mode, "")
        events = [Event("check", f"{m['name']}의 {atk['name']}: d20 {rolls if len(rolls) > 1 else d} {atk['to_hit']:+d} = {total} vs AC {ac} → "
                                 f"{'치명타!' if crit else '명중' if hit else '빗나감'}{tag}",
                        {"actor": m["id"], "side": "enemy", "roll": d, "rolls": rolls,
                         "mod": atk["to_hit"], "total": total, "ac": ac, "hit": hit, "crit": crit})]
        if not hit:
            return events
        expr = atk["damage"]
        if atk.get("bloodied_damage") and m["hp"] * 2 <= m["hp_max"]:
            expr = atk["bloodied_damage"]                        # 쥐 떼: 피투성이면 1d4 [SRD p.359]
        dmg, r = self._roll_damage(expr, crit)
        why = f"{m['name']}의 {atk['name']}, {DTYPE_KO.get(atk['type'], atk['type'])}"
        if self.resists(hero, atk["type"]):
            dmg //= 2
            why += " · 저항"
        before_down = hero.down
        events += self._damage(hero, dmg, why, critical=crit)
        if "dead" in hero.conditions:
            return events
        if getattr(self, "developer", False):
            return events                                        # 개발자 모드: 흡수·붙잡기 같은 추가 효과도 걸지 않음
        if atk.get("max_hp_drain") and dmg > 0:                  # Life Drain [SRD p.324]
            hero.hp_max_loss += dmg
            hero.hp = min(hero.hp, hero.max_hp)
            events.append(Event("status", f"{hero.name}의 최대 HP가 {dmg} 줄었다 → {hero.max_hp}"))
        if atk.get("str_drain"):                                 # Draining Swipe [SRD p.320]
            n, _ = self.dice.roll(atk["str_drain"])
            hero.ability_loss["str"] = hero.ability_loss.get("str", 0) + n
            events.append(Event("status", f"{hero.name}의 근력이 {n} 줄었다 → {hero.score('str')}"))
            if hero.score("str") <= 0:
                return events + self._die(hero, "근력 0 — 원본: 그 자리에서 새 그림자가 된다")
        if hero.down or before_down:
            return events
        if atk.get("grapple"):                                   # [SRD 블록: 중형 이하 대상, 탈출 DC]
            g = hero.conditions.setdefault("grappled", {})
            g[m["id"]] = {"dc": atk["grapple"]["dc"], "restrained": bool(atk["grapple"].get("restrained"))}
            text = f"{josa(hero.name, '가')} {m['name']}에게 붙잡혔다 (붙잡힘, 탈출 DC {atk['grapple']['dc']})"
            if atk["grapple"].get("restrained"):
                hero.conditions.setdefault("restrained", "grapple")
                text += " · 포박"
            events.append(Event("status", text + "."))
        if atk.get("corrode_armor") and hero.armor != "none":    # 비마법 방어구 AC −1, 10이 되면 파괴 [SRD p.290]
            hero.armor_penalty += 1
            arm = self.c.rules["armor"][hero.armor]
            dex = hero.mod("dex") if arm["dex_max"] is None else min(hero.mod("dex"), arm["dex_max"])
            if arm["base"] + dex - hero.armor_penalty <= 10:
                events.append(Event("status", f"{josa(arm['name'], '이')} 녹아 부서졌다!"))
                hero.armor, hero.armor_penalty = "none", 0
            else:
                events.append(Event("status", f"{josa(arm['name'], '이')} 부식되었다 (AC −{hero.armor_penalty} → {self.armor_class(hero)})."))
        return events

    # ================================================================== 집중 [SRD 용어집 Concentration]
    def _end_concentration(self, char):
        """집중 중인 주문을 끝낸다 (주문 효과는 같은 이름의 condition으로 저장되어 있어 그것을 지운다)."""
        if char.concentration:
            char.conditions.pop(char.concentration, None)
            char.concentration = ""


    def _concentration_check(self, char, amount):
        """피해를 받았을 때 집중 유지 건강 구원 (DC = 피해의 절반, 10~30). Engine._damage가 부른다."""
        if not char.concentration or amount <= 0:
            return []
        name = self.c.rules["spells"][char.concentration]["name"]
        if char.down:
            self._end_concentration(char)
            return [Event("status", f"{name}의 집중이 끊겼다.")]
        dc = min(30, max(10, amount // 2))
        ok, ev = self.roll_save(char, "con", dc)
        if ok:
            return [ev]
        self._end_concentration(char)
        return [ev, Event("status", f"{name}의 집중이 끊겼다.")]
