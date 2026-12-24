"""선택지 만들기·고르기와 효과 실행, 함정·추락."""
from game.engineparts.base import *  # noqa: F401,F403  (상수·도우미·import를 원래 파일과 똑같이 씀)


class ChoiceMixin:

    def available_choices(self):
        """현재 실행할 수 있는 행동을 ChoiceView 목록으로 만듭니다.

        대기 판정·전투·게임 종료 같은 현재 단계를 먼저 보고, 그 단계에서 받을 행동을 정합니다.
        일반 장면에서는 공개 조건·장소·행동 가능 캐릭터·소지품 등을 확인합니다.
        이 결과가 화면 선택지의 기준이며 choose도 같은 목록으로 실행 가능 여부를 재확인합니다."""
        if self.s.ended:
            return []
        p = self.s.pending
        if p and p["type"] == "inspire":  # 실패한 판정을 영웅적 영감으로 다시 굴릴지 먼저 정한다
            return [ChoiceView("inspire:yes", "영웅적 영감을 써서 다시 굴린다", [], key="i"),
                    ChoiceView("inspire:no", "결과를 받아들인다", [], key="n")]
        if p and p["type"] == "hit_dice":  # 짧은 휴식: Hit Point Die를 하나씩 굴리고 더 쓸지 정한다 [SRD Short Rest]
            h = self.hero
            out = []
            if h.hd_left > 0 and h.hp < h.max_hp:
                out.append(ChoiceView("hd:spend", f"체력 주사위 1개를 쓴다 ({spread(f'1d{h.hit_die}', h.mod('con'), 1)} 회복, 남은 {h.hd_left}개)", [], key="t"))
            out.append(ChoiceView("hd:done", "짧은 휴식을 끝낸다", [], key="n"))
            return out
        if self.s.combat:
            return self.combat_choices()
        dying = [m for m in self.s.party if m.down and m.conditions.get("dying") is not None]
        if dying:  # 동료가 있으면 안정시키기가 먼저 [SRD p.18] (1인에서는 자동 처리되어 여기에 오지 않음)
            return self._stabilize_choices(dying[0])
        out = []
        for idx, ch in enumerate(self.c.choices_in_room(self.s.room), 1):  # 키 = 그 방 선택지 목록에서의 고정 순번
            if ch["id"] in self.s.done or not self.cond(ch.get("requires")):
                continue
            person = self.npc_for_choice(ch["id"])
            if person and not self.npc_can_talk(person):
                continue
            pool = self._actor_pool(ch)
            if ch.get("actor", "any") != "party" and not pool:
                continue
            rec, chk_text = "", ""
            if pool:
                if "check" in ch:
                    best = max(pool, key=lambda m: self.check_mod(m, self.best_option(m, ch["check"]))[0])
                    rec = best.id
                    mod, name = self.check_mod(best, self.best_option(best, ch["check"]))
                    chk_text = f"{name} DC {ch['check']['dc']}, {best.name} {mod:+d}"
                else:
                    rec = pool[0].id
            out.append(ChoiceView(ch["id"], ch["label"], [m.id for m in pool], rec, chk_text, key=str(idx)))
        if self._ready_deferred():
            out.append(ChoiceView(f"revisit:{self.s.room}", "다시 둘러보며 새 소식을 듣는다", [], key="r"))
        for stable in [m for m in self.s.party if m.down and "stable" in m.conditions]:
            out.append(ChoiceView(f"wake:{stable.id}", f"안정된 {josa(stable.name, '가')} 깨어날 때까지 기다린다 (1~4시간)", [], key="w"))
        hero = self.hero
        for i, item_id in enumerate(self.c.use_order, 1):  # 소모품 사용 (W5)
            if hero.can_act() and self.s.has_item(item_id) and self._usable(hero, self.c.items[item_id]["use"]):
                it = self.c.items[item_id]
                out.append(ChoiceView(f"use:{item_id}", f"{it['use']['label']} (남은 {self.s.inventory[item_id]}개)",
                                      [hero.id], hero.id, key=f"u{i}"))
        if self.c.rooms[self.s.room].get("rest") == "short" and self._short_rest_useful():
            out.append(ChoiceView("rest:short", f"짧은 휴식을 한다 (1시간, 체력 주사위 남은 {hero.hd_left}개)", [], key="t"))
        if self.c.rooms[self.s.room].get("shop") and "scn-m-shop-goods" in self.s.shown:
            for i, item_id in enumerate(self.c.shop_order, 1):
                it = self.c.items[item_id]
                if self.s.stock.get(item_id) == 0:
                    continue
                label = f"구입: {it['name']} ({fmt_money(it['price_cp'])})"
                if self.s.gold_cp < it["price_cp"]:   # 돈이 모자라도 숨기지 않고 이유를 보여 준다 (누르면 사지 않음)
                    label += f" — 돈 부족 (가진 돈 {fmt_money(self.s.gold_cp)})"
                out.append(ChoiceView(f"buy:{item_id}", label, [], key=f"p{i}"))
        gates = self.c.rooms[self.s.room].get("exit_requires", {})  # 조건이 붙은 출구 (W7, 예: 밧줄을 고정해야 내려감)
        for i, ex in enumerate(self.c.exits(self.s.room)):
            if self.cond(gates.get(ex)):
                out.append(ChoiceView(f"move:{ex}", f"이동: {self.c.room_name(ex)}", [], key=MOVE_KEYS[i]))
        out += self.npc_attack_choices()
        return out


    def _stabilize_choices(self, target):
        """쓰러진 동료를 돕는 선택지 (응급 처치 도구 / 응급 처치). 1인 플레이에서는 도울 동료가 없어 나오지 않는다."""
        out = []
        helpers = [m for m in self.s.party if m.can_act()]
        if self.s.has_item("healers_kit") and self.s.vars.get("healers_kit_uses", 0) > 0 and helpers:
            out.append(ChoiceView(f"kit:{target.id}", f"응급 처치 도구로 쓰러진 {josa(target.name, '를')} 안정시킨다",
                                  [h.id for h in helpers], helpers[0].id, key="x1"))
        if helpers:
            best = max(helpers, key=lambda m: self.check_mod(m, {"ability": "wis", "skill": "medicine"})[0])
            out.append(ChoiceView(f"aid:{target.id}", f"쓰러진 {target.name}에게 응급 처치를 한다 (지혜(의학) DC 10)",
                                  [h.id for h in helpers], best.id, "지혜(의학) DC 10", key="x2"))
        return out

    # ------------------------------------------------------------------ 선택 실행
    def choose(self, choice_id, actor_id=None, method_index=None):
        """선택지 ID를 검증하고 실제 처리 함수로 연결하는 일반 행동의 진입점입니다.

        available_choices에 없는 ID나 허용되지 않은 행동자를 거절합니다.
        move:는 이동, buy:는 구매, cmb:는 전투처럼 접두어로 처리 경로를 나누며,
        일반 장면 ID는 _run_choice에서 판정과 효과를 적용합니다.
        반환값은 Event 목록이고, 실행한 선택지·행동자·설명은 s.log에 남습니다."""
        # 화면에 선택지가 나온 뒤 상태가 달라질 수 있으므로 실행 직전에도 가능 여부를 확인합니다.
        views = {v.id: v for v in self.available_choices()}
        if choice_id not in views:
            raise ValueError(f"지금 고를 수 없는 선택지: {choice_id}")
        view = views[choice_id]
        actor = None
        if view.actors:
            actor_id = actor_id or view.recommended
            if actor_id not in view.actors:
                raise ValueError(f"{actor_id}는 이 행동을 할 수 없음")
            actor = self.s.member(actor_id)
        definition = self.c.choices.get(choice_id, {})
        if method_index is not None:
            if "check" not in definition or actor is None:
                raise ValueError("이 행동에는 선택할 판정 방법이 없습니다.")
            self.selected_check(actor, definition["check"], method_index)
        kind, _, arg = choice_id.partition(":")
        if kind == "cmb":
            events = self.combat_choose(choice_id)
        elif choice_id.startswith("npc:attack:"):
            events = self.npc_attack(choice_id[len("npc:attack:"):])
        elif kind == "hd":
            events = self._spend_hit_die() if arg == "spend" else self._finish_short_rest()
        elif kind == "move":
            events = self._enter(arg)
        elif kind == "buy":
            events = self._buy(arg)
        elif kind == "revisit":
            events = self._revisit()
        elif kind in ("kit", "aid"):
            events = self._stabilize(kind, self.s.member(arg), actor)
        elif kind == "wake":
            events = self._wake(self.s.member(arg))
        elif kind == "use":
            events = self._use_item(arg, actor)
        elif kind == "rest":
            events = self._short_rest()
        elif kind == "inspire":
            events = self._inspire(arg == "yes")
        else:
            events = self._run_choice(self.c.choices[choice_id], actor, method_index)
        self.s.log.append({"choice": choice_id, "actor": actor.id if actor else None,
                           "events": [e.text for e in events]})
        return events


    def _run_choice(self, ch, actor, method_index=None):
        """장면 JSON의 한 선택지를 판정 전 효과→판정→결과 효과 순서로 실행합니다.

        판정이 없으면 effects를 적용합니다. 실패 후 영웅적 영감 재굴림을 선택할 수 있으면
        최종 실패 효과를 적용하기 전에 pending으로 멈추고 플레이어의 선택을 기다립니다."""
        events = self._apply(ch.get("before", []), actor)  # 판정 전에 항상 일어나는 일 (NPC의 대답 등)
        if "check" in ch:
            ok, ev = self.roll_check(actor, ch["check"], method_index)
            events.append(ev)
            if not ok and actor.heroic_inspiration:  # 결과를 적용하기 전에 다시 굴릴지 묻는다 [SRD Rules Glossary]
                self.s.pending = {"type": "inspire", "choice": ch["id"], "actor": actor.id,
                                  "method_index": method_index}
                events.append(Event("say", f"{actor.name}에게 영웅적 영감이 있다. 이 판정을 다시 굴릴 수 있다."))
                return events
            events += self._resolve_check(ch, actor, ok)
        else:
            events += self._apply(ch.get("effects", []), actor)
            if ch.get("once"):
                self.s.done.add(ch["id"])
        return events


    def _resolve_check(self, ch, actor, ok):
        """판정 결과를 적용한다. 성공+once → 다시 안 나옴(done), 실패 → 같은 캐릭터 재시도 금지(failed, path 판정은 예외)."""
        events = self._apply(ch["success"] if ok else ch["failure"], actor)
        if ok and ch.get("once"):
            self.s.done.add(ch["id"])
        elif not ok and not ch.get("path"):  # 길을 가는 판정(path)은 다시 시도할 수 있다 [보완 M3]
            self.s.failed.add((ch["id"], actor.id))
        return events


    def _inspire(self, use):
        """Heroic Inspiration: 주사위를 굴린 직후 다시 굴리고, 새 결과를 써야 한다 [SRD Rules Glossary].
        W5에서는 선택지의 능력 판정에만 적용 (구원·공격 굴림은 전투 구현 때)."""
        p = self.s.pending
        ch, actor = self.c.choices[p["choice"]], self.s.member(p["actor"])
        if use:
            self.selected_check(actor, ch["check"], p.get("method_index"))
        self.s.pending = None
        if not use:
            return self._resolve_check(ch, actor, False)
        actor.heroic_inspiration = False
        ok, ev = self.roll_check(actor, ch["check"], p.get("method_index"))
        return [Event("say", f"{josa(actor.name, '가')} 영웅적 영감을 써서 다시 굴린다."), ev] + self._resolve_check(ch, actor, ok)

    # ------------------------------------------------------------------ 효과 (05-2 5장)
    def _apply(self, effects, actor):
        """JSON 효과 목록을 읽어 상태 변경과 Event 생성을 차례로 처리합니다.

        flag·var·give·gold_cp·show 같은 키를 실제 엔진 작업에 연결합니다.
        공유 효과(use)와 조건 분기(if)는 같은 함수를 다시 호출하며, 전투·이동·휴식도
        각 전용 처리 함수로 보냅니다. 알 수 없는 효과는 오류로 드러냅니다.
        한 번의 선택에 여러 효과가 있으면 이 순서가 실제 적용 순서가 됩니다."""
        events = []
        for e in effects:
            if self.s.ended == "game_over":
                break
            if "use" in e:
                events += self._apply(self.c.effect_sets[e["use"]], actor)
            elif "enter" in e:  # 다른 방(다른 장면 포함)으로 이동 [W3]
                events += self._enter(e["enter"])
            elif "if" in e:
                events += self._apply(e["then"] if self.cond(e["if"], actor) else e.get("else", []), actor)
            elif "show" in e:
                events += self._show(e["show"], actor)
            elif "flag" in e:
                if e["flag"] not in self.s.flags:
                    self.s.flags.add(e["flag"])
                    events.append(Event("flag", f"(상태: {e['flag']})", {"flag": e["flag"]}))
            elif "var" in e:
                self.s.vars[e["var"]] = e["value"]
            elif "anchor_rope" in e:
                events += self._anchor_rope()
            elif "give" in e:
                self.s.inventory[e["give"]] = self.s.inventory.get(e["give"], 0) + e.get("n", 1)
                events.append(Event("item", f"획득: {self.c.items[e['give']]['name']}", {"item": e["give"]}))
            elif "gold_cp" in e:
                self.s.gold_cp += e["gold_cp"]
                events.append(Event("gold", f"돈 {fmt_money(e['gold_cp'])} 획득 (소지금 {fmt_money(self.s.gold_cp)})"))
            elif "say" in e:
                events.append(Event("say", e["say"]))
            elif "trap" in e:
                events += self._trap(e["trap"], actor)
            elif "disarm_trap" in e:
                self.s.traps.setdefault(e["disarm_trap"], {"count": 0, "disarmed": False})["disarmed"] = True
            elif "add_condition" in e:
                (actor or self.hero).conditions[e["add_condition"]] = e.get("minutes")
            elif "remove_condition" in e:
                (actor or self.hero).conditions.pop(e["remove_condition"], None)
            elif "inspiration" in e:
                events += self._gain_inspiration(actor or self.hero)
            elif "combat" in e:  # 전투 시작 (W6): {"combat": 조우 id, "on_victory": [...], "on_retreat": [...]}
                on_end = {k[3:]: v for k, v in e.items() if k.startswith("on_")}
                events += self.start_combat(e["combat"], on_end)
            elif "level_up" in e:
                events += self._level_up(actor or self.hero, e["level_up"])
            elif "long_rest" in e:
                events += self._long_rest(e["long_rest"]["cost_cp_per_person"])
            elif "fall" in e:  # 낙하 (W7): d6 × 10ft, 이 구간의 높이까지만 [보완], 10ft당 1d6 [SRD Falling]
                events += self._fall(actor or self.hero, e["fall"])
            elif "end_scene" in e:
                self.s.ended = f"scene{self.s.scene}_complete"
                events.append(Event("end", e["end_scene"]))
            else:
                raise ValueError(f"알 수 없는 효과: {e}")
        return events


    def _anchor_rope(self):
        """설치할 장비를 한 번에 확인하고 가방에서 설치 상태로 옮깁니다."""
        if self.s.vars.get("rope_anchored"):
            raise ValueError("이미 고정한 밧줄이 있습니다. 설치한 밧줄을 이용하세요.")
        if self.s.room != "shaft_upper" or not self.s.has_item("rope"):
            raise ValueError("갱도 상부에서 설치할 밧줄이 필요합니다.")
        support = ("iron_spikes" if self.s.has_item("iron_spikes") else
                   "climbing_gear" if self.s.has_item("climbing_gear") else None)
        if support is None:
            raise ValueError("밧줄을 고정할 쐐기 또는 등반 장비가 필요합니다.")
        installed = {"rope": 1}
        if support == "iron_spikes":
            installed["iron_spikes"] = 1
        # 모든 조건을 확인한 뒤 차감합니다. 등반 장비 묶음 전체를 소모하지 않습니다.
        for item, count in installed.items():
            remaining = self.s.inventory[item] - count
            if remaining:
                self.s.inventory[item] = remaining
            else:
                self.s.inventory.pop(item)
        self.s.vars["rope_installation"] = {"room": self.s.room, "items": installed,
                                           "support": support}
        self.s.vars["rope_anchored"] = True
        return [Event("item", f"{josa(self.c.items[item]['name'], '를')} {count}개 설치해 가방에서 꺼냈다. 설치한 장비는 그대로 남는다.",
                      {"item": item, "quantity_change": -count, "installed_items": dict(installed),
                       "support": support}) for item, count in installed.items()]

    # ------------------------------------------------------------------ 함정 (W5: traps.json 데이터로 처리)
    def trap_active(self, trap_id):
        """해제되지 않았고, 발동 횟수가 한도 미만이면 작동한다.
        한도: 지속 시간에 재장전이 없으면 1회 [SRD p.199], 독침 다트는 3회 [SRD p.200]."""
        st = self.s.traps.get(trap_id, {"count": 0, "disarmed": False})
        limit = self.c.traps[trap_id].get("max_triggers")
        return not st["disarmed"] and (limit is None or st["count"] < limit)


    def resists(self, char, damage_type):
        """종족 특성으로 이 피해 종류에 저항하는지 (드워프 → 독). 함정·몬스터 공격 피해에서 절반 처리에 쓴다."""
        return any(damage_type in TRAIT_RESIST.get(t, ()) for t in char.traits)


    def _trap(self, trap_id, actor):
        """함정 발동 ({"trap": id} 효과). 수치는 모두 traps.json에서 읽는다.
        순서: 발동 횟수 +1 → 발동 문장 → 구원 굴림 → 실패 시 상태 → 피해(성공 시 절반·저항 절반) → 뒤 문장·소음 기록."""
        t = self.c.traps[trap_id]
        victim = actor or self.hero
        if not self.trap_active(trap_id):
            return []
        self.s.traps.setdefault(trap_id, {"count": 0, "disarmed": False})["count"] += 1
        events = [Event("say", t["trigger_text"], {"trap": trap_id})]
        save = t.get("save")
        ok = False
        if save:
            ok, ev = self.roll_save(victim, save["ability"], save["dc"], avoids=save.get("avoids"))
            events.append(ev)
        fc = t.get("fail_condition")
        if fc and not ok:  # 상태는 맞는 순간 걸린다 (쓰러져 시간이 흐르면 그만큼 줄어듦)
            victim.conditions[fc["name"]] = fc["minutes"]
        if "damage" in t and not (ok and t.get("on_save_success") == "none"):
            n, why = 1, ""
            if "damage_count" in t:  # 예: 다트 1d3개, 개당 1d6 [원본 scn-g-darts-trap]
                n, _ = self.dice.roll(t["damage_count"])
                why = f"{n}개 × "
            rolls = []
            for _ in range(n):
                rolls += self.dice.roll(t["damage"])[1]
            dmg = sum(rolls)
            dtype = t.get("damage_type", "")
            why += f"{DAMAGE_KO.get(dtype, dtype)} 피해"
            if ok:  # 성공 시 절반, 내림 [SRD p.17]
                dmg //= 2
                why += " 절반"
            if self.resists(victim, dtype):
                dmg //= 2
                why += " · 저항"
            events += self._damage(victim, dmg, why)
        if fc and not ok and not victim.down and t.get("fail_condition_text") and fc["name"] in victim.conditions:
            events.append(Event("status", t["fail_condition_text"].format(name=victim.name, subject=josa(victim.name, "가"))))
        if t.get("after_text") and self.s.ended != "game_over":
            events.append(Event("say", t["after_text"]))
        if t.get("noise"):
            self.s.vars[f"noise:{trap_id}"] = True  # 소음 → 몬스터 반응은 해당 장면에서 처리 [원본]
        return events


    def _fall(self, char, spec):
        """[원본 scn-s2-check-descend] 실패하면 d6 × 10피트 낙하, 10피트당 1d6 (최대 20d6) [SRD Falling].
        [보완 W7] 떨어지는 거리는 그 구간의 높이(max_ft)를 넘지 않는다."""
        n, _ = self.dice.roll("1d6")
        feet = min(n * 10, spec.get("max_ft", 200))
        dice = min(20, feet // 10)
        dmg, rolls = self.dice.roll(f"{dice}d6")
        events = [Event("say", f"손이 미끄러진다! {feet}피트 아래로 떨어졌다.", {"fall_ft": feet})]
        return events + self._damage(char, dmg, f"낙하 {feet}피트")
