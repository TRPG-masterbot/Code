"""화면에 보일 글·카드와 조건식, 능력 판정·내성 굴림."""
from game.engineparts.base import *  # noqa: F401,F403  (상수·도우미·import를 원래 파일과 똑같이 씀)


class ViewMixin:
    # ------------------------------------------------------------------ 카드 열람/표시 (05-2a 3장)
    def eligible(self, card_id, char=None):
        """열람 가능: 기획서의 2축 필터(장면·대상) + flag + 방. char가 주어지면 그 캐릭터 기준."""
        card = self.c.cards[card_id]
        s = self.s
        if s.scene < card["reveal_after"]:
            return False
        if card["req_flag"] and card["req_flag"] not in s.flags:
            return False
        if card["room"] and card["room"] not in s.visited:
            return False
        if card["owner"] != "all":
            members = [char] if char else s.party
            if not any(m.cls == card["owner"] for m in members):
                return False
        return True


    def _view_text(self, card_id):
        """플레이어용 문장. card_views(보완)가 있으면 조건부 반응 문장을 빼고, 조건이 맞는 문장만 붙인다.
        문장은 원본 player_text의 문장을 그대로 쓴다(새 문장을 만들지 않음)."""
        card = self.c.cards[card_id]
        view = self.c.card_views.get(card_id)
        if not view:
            return card["player_text"], []
        sents = [x for x in SENTENCE_SPLIT.split(card["player_text"]) if x.strip()]
        hide = view.get("drop", []) + [p["match"] for p in view.get("parts", [])]
        kept = [x for x in sents if not any(h in x for h in hide)]
        later = []
        for i, part in enumerate(view.get("parts", [])):
            text = " ".join(x for x in sents if part["match"] in x)
            if self.cond(part.get("when")):
                kept.append(text)
            else:
                later.append((f"{card_id}#{i}", text, part.get("when")))
        return " ".join(kept), later


    def _show(self, card_id, actor=None):
        """카드를 플레이어에게 보여 준다 ({"show": 카드 id} 효과, 방 진입 묘사).

        - 이미 보여 준 카드, player_text가 빈 GM 전용 카드는 무시한다.
        - 아직 열람 조건(장면·flag)이 안 되면 deferred에 적어 두었다가, 이 방에서 '다시 둘러보기'로 보여 준다.
        - 보여 준 카드는 s.shown[카드 id] = [알게 된 캐릭터 id]로 기록한다. 화면의 단서 탭과
          선택지 조건 {"shown": …}이 이 기록을 쓴다.
        """
        card = self.c.cards[card_id]
        if npc_name(card) and not self.npc_can_talk(card_id):
            return []
        if card_id in self.s.shown or not card["player_text"]:
            return []
        if not self.eligible(card_id):
            # 공개 시점·flag가 아직이면 나중에 이 방에서 다시 볼 수 있게 기록 (지연 공개)
            if card["owner"] == "all" or any(m.cls == card["owner"] for m in self.s.party):
                self.s.deferred[card_id] = {"room": self.s.room, "card": card_id}
            return []
        self.s.deferred.pop(card_id, None)
        if card["owner"] == "all":
            knowers = [m.id for m in self.s.party]
            who = ""
        else:  # 역할 전용 카드: 그 역할 캐릭터만 앎 (플레이어 축)
            knowers = [m.id for m in self.s.party if m.cls == card["owner"]]
            who = "·".join(self.s.member(k).name for k in knowers)
        text, later = self._view_text(card_id)
        for key, part_text, when in later:
            self.s.deferred[key] = {"room": self.s.room, "part": part_text, "when": when, "card": card_id}
        self.s.shown[card_id] = knowers
        head = f"[{card['label']}]" + (f" ({who}만 알아챘다)" if who else "")
        return [Event("card", f"{head} {text}", {"id": card_id, "known_by": knowers})]


    def _ready_deferred(self):
        """지연 공개 목록 중 '지금 이 방에서' 보여 줄 수 있게 된 것의 key 목록 ('r' 선택지를 띄울지 판단)."""
        out = []
        for key, d in self.s.deferred.items():
            if d["room"] != self.s.room:
                continue
            if "part" in d:
                if d["card"] in self.s.shown and self.cond(d.get("when")):
                    out.append(key)
            elif self.eligible(d["card"]):
                out.append(key)
        return out


    def _revisit(self):
        """'다시 둘러보며 새 소식을 듣는다'(revisit:방) — 준비된 지연 카드·문장을 한꺼번에 보여 준다."""
        events = []
        for key in self._ready_deferred():
            d = self.s.deferred.pop(key)
            if "part" in d:
                card = self.c.cards[d["card"]]
                events.append(Event("card", f"[{card['label']}] {d['part']}", {"id": d["card"], "part": key}))
            else:
                events += self._show(d["card"])
        return events


    def player_known_cards(self, char_id=None):
        """플레이어에게 이미 보여 준 카드 id 목록 (char_id를 주면 그 캐릭터가 아는 것만). 서버 단서 탭·CLI 'k'가 쓴다."""
        return [cid for cid, ks in self.s.shown.items() if char_id is None or char_id in ks]

    # ------------------------------------------------------------------ 조건식 (05-2 4장)
    def cond(self, c, actor=None):
        """장면 데이터의 조건식을 참/거짓으로 계산한다. None(조건 없음)은 항상 참.

        조건식은 키 하나짜리 dict이며 all/any/not으로 묶을 수 있다. 예:
          {"all": [{"item": "rope"}, {"not": {"var": "rope_anchored"}}]}  → 밧줄이 있고, 아직 고정하지 않았다
        쓰는 곳: 선택지 requires, 출구 exit_requires, 효과 {"if": …}, 방 진입 on_enter, card_views의 when.
        새 조건 종류를 추가하면 데이터에서 바로 쓸 수 있다 (모르는 키는 ValueError로 바로 드러난다).
        """
        if c is None:
            return True
        if "all" in c:
            return all(self.cond(x, actor) for x in c["all"])
        if "any" in c:
            return any(self.cond(x, actor) for x in c["any"])
        if "not" in c:
            return not self.cond(c["not"], actor)
        if "flag" in c:
            return c["flag"] in self.s.flags
        if "var" in c:
            return bool(self.s.vars.get(c["var"]))
        if "item" in c:
            return self.s.has_item(c["item"])
        if "shown" in c:
            return c["shown"] in self.s.shown
        if "scene_at_least" in c:
            return self.s.scene >= c["scene_at_least"]
        if "darkvision" in c:  # 행동하는 캐릭터(없으면 주인공)에게 암시야가 있는지 (W7)
            return (actor or self.hero).darkvision > 0
        if "room_loaded" in c:  # 그 방의 장면 파일이 불러와졌는지 (아직 없는 장면으로 가는 임시 선택지용)
            return c["room_loaded"] in self.c.rooms
        if "trap_active" in c:
            return self.trap_active(c["trap_active"])
        if "condition" in c:  # 행동하는 캐릭터(없으면 주인공)의 상태
            return c["condition"] in (actor or self.hero).conditions
        raise ValueError(f"알 수 없는 조건: {c}")

    # ------------------------------------------------------------------ 판정
    def check_mod(self, char, chk):
        """(수정치, 설명). 숙련이면 숙련 보너스 추가 [SRD p.8]."""
        ab = chk["ability"]
        mod = char.mod(ab)
        name = ABILITY_KO[ab]
        prof = False
        if "skill" in chk:
            prof = chk["skill"] in char.skill_profs
            name += f"({SKILL_KO[chk['skill']]})"
        elif "tool" in chk:
            prof = chk["tool"] in char.tool_profs
            name += f"·{TOOL_KO.get(chk['tool'], chk['tool'])}"
        if prof:
            mod += char.proficiency_bonus
        return mod, name


    def best_option(self, char, chk):
        """판정에 여러 방법이 있으면(options, 예: 운동 또는 곡예) 이 캐릭터에게 수정치가 가장 높은 것을 고른다."""
        if "options" in chk:
            opts = [dict(o, dc=chk["dc"]) for o in chk["options"]]
            return max(opts, key=lambda o: self.check_mod(char, o)[0])
        return chk


    def check_options(self, char, chk):
        """장면에 정의된 판정 수단과 실제 수정치를 표시용으로 반환합니다."""
        methods = [dict(option, dc=chk["dc"]) for option in chk["options"]] if "options" in chk else [dict(chk)]
        rows = []
        for index, method in enumerate(methods):
            modifier, label = self.check_mod(char, method)
            rows.append({"index": index, "label": label, "modifier": modifier, "dc": method["dc"],
                         "formula": f"d20 {modifier:+d}", "check": method})
        return rows


    def selected_check(self, char, chk, method_index=None):
        """선택한 번호를 원래 판정 정의와 대조합니다. 미지정 호출은 기존 추천을 사용합니다."""
        if method_index is None:
            return self.best_option(char, chk)
        methods = self.check_options(char, chk)
        if type(method_index) is not int or not 0 <= method_index < len(methods):
            raise ValueError("현재 판정에 없는 방법입니다.")
        return methods[method_index]["check"]


    def roll_check(self, char, chk, method_index=None):
        """능력 판정: d20 + 수정치 ≥ DC 이면 성공. (성공 여부, 화면용 check Event)를 돌려준다.
        chk 예: {"ability": "str", "skill": "athletics", "dc": 15}. 상태는 바꾸지 않는다 (결과 적용은 호출한 쪽)."""
        chk = self.selected_check(char, chk, method_index)
        mod, name = self.check_mod(char, chk)
        # 중독: 능력 판정에 불리 [SRD Rules Glossary: Poisoned]
        mode = "disadvantage" if "poisoned" in char.conditions else "normal"
        d, rolls = self.dice.d20(mode)
        total = d + mod
        ok = total >= chk["dc"]
        tag = " (중독: 불리)" if mode == "disadvantage" else ""
        text = (f"{char.name}의 {name} 판정: d20 {rolls if len(rolls) > 1 else d} "
                f"{mod:+d} = {total} vs DC {chk['dc']} → {'성공' if ok else '실패'}{tag}")
        return ok, Event("check", text, {"char": char.id, "roll": d, "rolls": rolls, "mod": mod,
                                          "total": total, "dc": chk["dc"], "success": ok,
                                          "method_index": method_index, "ability": chk["ability"],
                                          **{key: chk[key] for key in ("skill", "tool") if key in chk}})


    def save_mode(self, char, ability, avoids=None, advantage=False):
        """구원 굴림의 이점/불리. 둘 다 있으면 상쇄 [SRD p.7]."""
        adv = advantage
        if avoids:
            adv = adv or any(avoids in TRAIT_SAVE_ADV.get(t, ()) for t in char.traits)
            adv = adv or any(avoids in EFFECT_SAVE_ADV.get(cn, ()) for cn in char.conditions)
        dis = ability == "dex" and "restrained" in char.conditions  # Restrained: 민첩 구원에 불리 [SRD Rules Glossary]
        if adv and dis:
            return "normal"
        return "advantage" if adv else "disadvantage" if dis else "normal"


    def roll_save(self, char, ability, dc, advantage=False, avoids=None):
        """구원 굴림 (함정·몬스터 효과·집중 유지). avoids = 이 구원으로 피하려는 상태 이름 (드워프·해독제 이점 판단용)."""
        mod = char.mod(ability) + (char.proficiency_bonus if ability in char.save_profs else 0)
        mode = self.save_mode(char, ability, avoids, advantage)
        d, rolls = self.dice.d20(mode)
        total = d + mod
        ok = total >= dc
        tag = {"advantage": " (이점)", "disadvantage": " (불리)"}.get(mode, "")
        text = (f"{char.name}의 {ABILITY_KO[ability]} 구원 굴림: d20 {rolls if len(rolls) > 1 else d} "
                f"{mod:+d} = {total} vs DC {dc} → {'성공' if ok else '실패'}{tag}")
        return ok, Event("check", text, {"char": char.id, "actor": char.id, "side": "player",
                                         "roll": d, "rolls": rolls, "mod": mod,
                                         "total": total, "dc": dc, "success": ok, "save": ability})

    # ------------------------------------------------------------------ 선택지 목록
    def _actor_pool(self, ch):
        """이 선택지를 할 수 있는 캐릭터 목록. 비어 있으면 선택지가 화면에 나오지 않는다.
        actor 값: any(기본) / party(누가 하든 상관없는 일행 행동) / cls:직업 / not_cls:직업 / tool:도구."""
        spec = ch.get("actor", "any")
        if spec == "party":
            return []
        pool = [m for m in self.s.party if m.can_act()]
        if spec.startswith("cls:"):
            pool = [m for m in pool if m.cls == spec[4:]]
        elif spec.startswith("not_cls:"):
            pool = [m for m in pool if m.cls != spec[8:]]
        elif spec.startswith("tool:"):
            tool = spec[5:]
            pool = [m for m in pool if tool in m.tools or self.s.has_item(tool)]
        # M3: 같은 캐릭터는 실패한 판정을 다시 할 수 없다 [보완]
        return [m for m in pool if (ch["id"], m.id) not in self.s.failed]
