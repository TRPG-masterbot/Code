"""물건 쓰기, 짧은 휴식, 피해·쓰러짐·죽음 내성·안정."""
from game.engineparts.base import *  # noqa: F401,F403  (상수·도우미·import를 원래 파일과 똑같이 씀)


class LifeMixin:
    # ------------------------------------------------------------------ 소모품 (W5)
    def _usable(self, char, use):
        """소모품을 지금 쓰는 의미가 있는지 (HP가 가득이면 물약 선택지를 숨긴다 등). use = items.json의 "use" 값."""
        if "heal" in use:
            return char.hp < char.max_hp
        if "condition" in use:
            return use["condition"] not in char.conditions
        return True


    def _use_item(self, item_id, user):
        """전투 밖에서는 시간 비용 없이 바로 사용 (보너스 행동은 전투 구현 W6에서 행동 경제에 연결)."""
        it, use = self.c.items[item_id], self.c.items[item_id]["use"]
        self.s.inventory[item_id] -= 1
        events = [Event("item", f"{josa(user.name, '가')} {josa(it['name'], '을')} 사용했다. (남은 {self.s.inventory[item_id]}개)", {"item": item_id})]
        if "heal" in use:
            amount, rolls = self.dice.roll(use["heal"])
            before = user.hp
            user.hp = min(user.max_hp, user.hp + amount)
            events.append(Event("status", f"{amount} 회복. "
                                          f"HP {before} → {user.hp}/{user.max_hp}", {"heal": user.hp - before}))
        if "condition" in use:
            user.conditions[use["condition"]] = use["minutes"]
            events.append(Event("status", f"{josa(user.name, '는')} {use['minutes'] // 60}시간 동안 중독을 피하거나 끝내는 구원 굴림에 이점을 얻는다."))
        return events

    # ------------------------------------------------------------------ 짧은 휴식·Hit Point Dice (W5)
    def _hd_useful(self, m):
        """체력 주사위를 쓸 수 있고 쓸 이유가 있는지 (의식이 있고, 다쳤고, 주사위가 남음)."""
        return m.hp >= 1 and m.hp < m.max_hp and m.hd_left > 0


    def _recharge_pending(self, m):
        """짧은 휴식으로 회복할 직업 기능이 남아 있는지 (재기의 바람 1회, 행동 연쇄, 신성 전달 1회, 비전 회복)."""
        full = self.c.rules["class_levels"].get(m.cls, {}).get(str(m.level), {})
        for k in ("second_wind", "action_surge", "channel_divinity"):
            if k in full and m.resources.get(k, 0) < full[k]:
                return True
        slots = m.resources.get("slots")
        return bool(m.resources.get("arcane_recovery") and slots and slots != full.get("slots"))


    def _short_rest_useful(self):
        """짧은 휴식 선택지를 보여 줄지. 회복할 것이 없으면 숨긴다 (휴식 가능한 방 = 방 데이터의 "rest": "short")."""
        return any(m.hp >= 1 and (self._hd_useful(m) or self._recharge_pending(m)) for m in self.s.party)


    def _short_rest(self):
        """[SRD Rules Glossary: Short Rest] 1시간, HP 1 이상이어야 시작. 끝날 때 Hit Point Dice를 원하는 만큼 쓴다:
        주사위 하나마다 굴린 값 + 건강 수정치(최소 1), 한 개씩 굴리고 더 쓸지 정한다 (W6: 플레이어가 고름)."""
        events = self._pass_time(SHORT_REST_MIN)
        events.append(Event("rest", "잠시 숨을 돌리며 상처를 살핀다. (짧은 휴식 1시간)"))
        if self._hd_useful(self.hero):
            self.s.pending = {"type": "hit_dice"}
            events.append(Event("status", f"체력 주사위를 몇 개 쓸지 고른다. (남은 {self.hero.hd_left}개, d{self.hero.hit_die})"))
            return events
        return events + self._finish_short_rest()


    def _spend_hit_die(self):
        """'hd:spend' — 체력 주사위 1개를 굴려 회복. 더 쓸 수 없게 되면 휴식을 자동으로 끝낸다."""
        m = self.hero
        r, _ = self.dice.roll(f"1d{m.hit_die}")
        gain = max(1, r + m.mod("con"))
        twice = ""
        if self.s.has_item(PERIAPT_WOUND):  # [원본 scn-h-fighter-periapt] Hit Point Die 회복량 두 배
            gain, twice = gain * 2, " ×2 (부적)"
        m.hd_left -= 1
        before, m.hp = m.hp, min(m.max_hp, m.hp + gain)
        events = [Event("status", f"{josa(m.name, '가')} 체력 주사위를 썼다: {gain} 회복{twice}. "
                                  f"HP {before} → {m.hp}/{m.max_hp} (남은 주사위 {m.hd_left}/{m.hd_max})")]
        if not self._hd_useful(m):  # 더 쓸 주사위가 없거나 HP가 가득 차면 휴식을 마친다
            events += self._finish_short_rest()
        return events


    def _finish_short_rest(self):
        """짧은 휴식이 끝날 때 회복되는 기능 [SRD p.37·47·78]."""
        self.s.pending = None
        events = [Event("rest", "짧은 휴식을 마쳤다.")]
        for m in self.s.party:
            full = self.c.rules["class_levels"].get(m.cls, {}).get(str(m.level), {})
            r = m.resources
            if "second_wind" in full and r.get("second_wind", 0) < full["second_wind"]:
                r["second_wind"] += 1                 # 1회 회복 [SRD p.47]
                events.append(Event("status", f"숨 고르기(체력 회복) 사용 횟수 1회 회복 (남은 {r['second_wind']}회)"))
            if "action_surge" in full and r.get("action_surge", 0) < full["action_surge"]:
                r["action_surge"] = full["action_surge"]   # [SRD p.47]
                events.append(Event("status", "행동 연쇄 회복"))
            if "channel_divinity" in full and r.get("channel_divinity", 0) < full["channel_divinity"]:
                r["channel_divinity"] += 1            # 1회 회복 [SRD p.37]
                events.append(Event("status", f"신성 전달 1회 회복 (남은 {r['channel_divinity']}회)"))
            if r.get("arcane_recovery") and r.get("slots") and r["slots"] != full.get("slots"):
                # Arcane Recovery: 합계 레벨 ≤ 마법사 레벨의 절반(올림), 긴 휴식마다 1회 [SRD p.78]
                # 쓴 슬롯이 있으면 자동 사용, 높은 슬롯부터 [보완]
                budget = math.ceil(m.level / 2)
                got = []
                for lv in range(len(r["slots"]), 0, -1):
                    while budget >= lv and r["slots"][lv - 1] < full["slots"][lv - 1]:
                        r["slots"][lv - 1] += 1
                        budget -= lv
                        got.append(lv)
                if got:
                    r["arcane_recovery"] = 0
                    events.append(Event("status", f"비전 회복: 주문 슬롯 회복 {got} (남은 슬롯 {r['slots']})"))
        return events

    # ------------------------------------------------------------------ 영웅적 영감 (W5)
    def _gain_inspiration(self, char):
        """이미 있으면 새로 얻은 것은 다른 PC에게 줄 수 있다. 1인이라 줄 사람이 없으므로 사라진다 [SRD Rules Glossary]."""
        if char.heroic_inspiration:
            return [Event("status", f"{josa(char.name, '는')} 이미 영웅적 영감을 가지고 있다. (새로 얻은 영감은 사라짐)")]
        char.heroic_inspiration = True
        return [Event("status", f"{josa(char.name, '가')} 영웅적 영감을 얻었다. 실패한 판정을 한 번 다시 굴릴 수 있다.")]

    # ------------------------------------------------------------------ 피해·0 HP [SRD p.17-18] + [보완 05-6 ②]
    def _damage(self, char, amount, why, critical=False):
        """캐릭터가 피해를 받는 유일한 통로 (함정·낙하·몬스터 공격 모두 여기로 온다).

        HP가 0이 되면: 남은 피해 ≥ 최대 HP → 즉사, 아니면 dying(빈사) 상태가 되고 _after_dropping으로 넘어간다.
        이미 0 HP일 때 맞으면 죽음 구원 실패가 1회(치명타 2회) 늘어난다.
        """
        events = []
        if "dead" in char.conditions:
            return events
        if getattr(self, "developer", False) and char in self.s.party:
            # 개발자 모드는 테스트가 막히지 않도록 일행의 HP를 줄이지 않습니다. 맞은 기록은 남깁니다.
            return [Event("damage", f"{josa(char.name, '가')} {amount}의 피해를 받았지만 개발자 모드라 HP가 줄지 않았다 ({why}). "
                                    f"HP {char.hp}/{char.max_hp}", {"char": char.id, "amount": 0, "developer_ignored": amount})]
        if char.hp == 0:  # 이미 0 HP에서 피해 [SRD p.18]
            events.append(Event("damage", f"{josa(char.name, '가')} 쓰러진 채로 {amount}의 피해를 입었다 ({why})."))
            if amount >= char.max_hp:
                return events + self._die(char, "쓰러진 상태에서 최대 HP 이상의 피해")
            char.conditions.pop("stable", None)
            st = char.conditions.setdefault("dying", {"success": 0, "fail": 0})
            st["fail"] += 2 if critical else 1
            if st["fail"] >= 3:
                return events + self._die(char, "죽음 구원 실패 3회")
            return events + self._after_dropping(char)
        remainder = amount - char.hp
        char.hp = max(0, char.hp - amount)
        events.append(Event("damage", f"{josa(char.name, '가')} {amount}의 피해를 입었다 ({why}). HP {char.hp}/{char.max_hp}",
                            {"char": char.id, "amount": amount}))
        events += self._concentration_check(char, amount)  # 집중 유지 [SRD 용어집 Concentration]
        if char.hp > 0:
            return events
        if remainder >= char.max_hp:  # 즉사: 남은 피해 ≥ 최대 HP [SRD p.17]
            return events + self._die(char, f"초과 피해 {remainder} ≥ 최대 HP {char.max_hp}")
        char.conditions["dying"] = {"success": 0, "fail": 0}
        events.append(Event("status", f"{josa(char.name, '가')} 쓰러져 의식을 잃었다!"))
        return events + self._after_dropping(char)


    def _after_dropping(self, char):
        """도와줄 동료가 없으면 죽음 구원을 결과가 날 때까지 자동으로 굴린다 [보완 05-6 D1].
        (전투 밖이므로 '턴'이 없어 1회 = 1턴으로 본다. 전투 중에는 자기 턴마다 1회 — combat.py D2·D4)"""
        if self.s.combat:
            return []
        helpers = [m for m in self.s.party if m is not char and m.can_act()]
        if helpers:
            return []
        events = []
        while "dying" in char.conditions:
            events += self._death_save(char)
        if "stable" in char.conditions:
            events += self._wake(char)
        return events


    def _death_save(self, char):
        """죽음 구원 1회 [SRD p.17-18]: 10 이상 성공, 1은 실패 2회, 20은 1 HP 회복."""
        st = char.conditions["dying"]
        d, _ = self.dice.d20()
        if d == 20:
            char.conditions.pop("dying")
            char.hp = 1
            return [Event("check", f"{char.name}의 죽음 구원 굴림: d20 20 → 기적처럼 의식을 되찾았다! HP 1/{char.max_hp}")]
        note = ""
        if d <= 9 and self.s.has_item(PERIAPT_WOUND):
            # [원본 scn-h-fighter-periapt] 착용하면 죽음 구원 굴림에서 9 이하가 나와도 10으로 바꿀 수 있다
            note, d = f" (상처 봉합의 부적: {d} → 10)", 10
        if d == 1:
            st["fail"] += 2
            result = "실패 2회 (1)"
        elif d >= 10:
            st["success"] += 1
            result = "성공"
        else:
            st["fail"] += 1
            result = "실패"
        events = [Event("check", f"{char.name}의 죽음 구원 굴림: d20 {d}{note} → {result} (성공 {st['success']} / 실패 {st['fail']})")]
        if st["fail"] >= 3:
            events += self._die(char, "죽음 구원 실패 3회")
        elif st["success"] >= 3:
            events += self._make_stable(char)
        return events


    def _die(self, char, why):
        """사망 처리. 파티 전원이 죽으면 s.ended = "game_over" (화면은 이 값을 보고 게임 오버 창을 띄운다)."""
        char.conditions.pop("dying", None)
        char.conditions.pop("stable", None)
        char.conditions["dead"] = None
        events = [Event("status", f"{josa(char.name, '가')} 숨을 거두었다. ({why})")]
        if all("dead" in m.conditions for m in self.s.party):
            self.s.ended = "game_over"
            events.append(Event("end", f"게임 오버. 체크포인트({self.checkpoint_label})에서 다시 시작할 수 있다."))
        return events


    def _make_stable(self, char):
        char.conditions.pop("dying", None)
        char.conditions["stable"] = None
        return [Event("status", f"{josa(char.name, '가')} 안정되었다. 의식은 없지만 더는 위험하지 않다.")]


    def _stabilize(self, kind, target, helper):
        """동료가 쓰러진 캐릭터를 돕는다 (kit: 응급 처치 도구 / aid: 지혜(의학) DC 10). 먼저 그 턴의 죽음 구원을 굴린다."""
        events = self._death_save(target)
        if "dying" not in target.conditions:
            return events
        if kind == "kit":
            # [원본 scn-g-chest-loot] Healer's Kit: 판정 없이 안정
            self.s.vars["healers_kit_uses"] -= 1
            events.append(Event("say", f"{josa(helper.name, '가')} 응급 처치 도구로 상처를 묶는다. (남은 사용 {self.s.vars['healers_kit_uses']}회)"))
            return events + self._make_stable(target)
        ok, ev = self.roll_check(helper, {"ability": "wis", "skill": "medicine", "dc": 10})
        events.append(ev)
        if ok:
            events += self._make_stable(target)
        return events


    def _wake(self, char):
        hours, _ = self.dice.roll("1d4")  # 치료받지 않은 안정 상태는 1d4시간 뒤 1 HP [SRD p.18]
        events = self._pass_time(hours * 60)
        char.conditions.pop("stable", None)
        char.hp = 1
        events.append(Event("status", f"{hours}시간이 지나 {josa(char.name, '가')} 깨어났다. HP 1/{char.max_hp}"))
        return events
