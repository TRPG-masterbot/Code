"""체크포인트, 시간 흐름, 긴 휴식, 장소 들어가기, 구매."""
from game.engineparts.base import *  # noqa: F401,F403  (상수·도우미·import를 원래 파일과 똑같이 씀)


class WorldMixin:
    # ------------------------------------------------------------------ 체크포인트 [보완 05-6 D5]
    def _save_checkpoint(self, label):
        """현재 GameState를 깊게 복사하고 되돌릴 지점의 이름을 기록합니다.

        나중의 상태 변경이 이미 저장한 사본에 함께 반영되지 않도록 deepcopy를 사용합니다."""
        self.checkpoint = copy.deepcopy(self.s)
        self.checkpoint_label = label


    def restart_from_checkpoint(self):
        """저장된 체크포인트의 상태 사본으로 돌아가고 위치 안내 Event를 반환합니다.

        주사위 객체는 그대로 두므로 상태 복원과 난수 순서의 되감기는 다른 동작입니다."""
        if self.checkpoint is None:
            raise RuntimeError("체크포인트가 없음")
        self.s = copy.deepcopy(self.checkpoint)
        return [Event("move", f"== 체크포인트({self.checkpoint_label})에서 다시 시작: {self.c.room_name(self.s.room)} ==",
                      {"room": self.s.room})]

    # ------------------------------------------------------------------ 시간·휴식·이동·상점
    def _pass_time(self, minutes):
        """게임 시간을 늘리고 시간이 정해진 상태 효과와 NPC의 회복 시간을 갱신합니다.

        분 단위 정수인 conditions만 남은 시간을 줄입니다. None이나 사전 형태의 상태는
        각 전용 규칙에서 다룹니다. 결과로 생긴 상태 해제·의식 회복은 Event 목록에 담습니다."""
        self.s.minutes += minutes
        events = []
        for m in self.s.party:  # 시간이 정해진 상태·효과(분 단위 정수)만 줄어든다
            for name, left in list(m.conditions.items()):
                if type(left) is not int:
                    continue
                m.conditions[name] = left - minutes
                if m.conditions[name] <= 0:
                    del m.conditions[name]
                    if m.concentration == name:  # 지속 시간이 끝난 집중 주문
                        m.concentration = ""
                    events.append(Event("status", EXPIRE_TEXT.get(name, "{name}의 " + name + " 상태가 끝났다.").format(name=m.name, subject=josa(m.name, "가"))))
        events += self._npc_pass_time()
        return events


    def _long_rest(self, cost_per_person):
        """여관 긴 휴식 ({"long_rest": …} 효과, 장면 1). 숙박비 지불 → 8시간 → HP·Hit Point Dice·직업 자원 전부 회복
        → 체크포인트 저장. 16시간 안에 다시 하거나 돈이 모자라면 문장만 돌려주고 아무것도 바꾸지 않는다."""
        s = self.s
        last = s.vars.get("last_long_rest_end")
        if last is not None and s.minutes - last < LONG_REST_GAP_MIN:
            return [Event("say", "긴 휴식을 마친 지 16시간이 지나지 않아 다시 긴 휴식을 할 수 없다.")]
        cost = cost_per_person * len([m for m in s.party if "dead" not in m.conditions])
        if s.gold_cp < cost:
            return [Event("say", f"숙박비({fmt_money(cost)})가 부족하다.")]
        s.gold_cp -= cost
        events = [Event("gold", f"숙박비 {fmt_money(cost)} 지불 (소지금 {fmt_money(s.gold_cp)})")]
        events += self._pass_time(LONG_REST_MIN)
        for m in s.party:
            if m.hp >= 1:  # 긴 휴식은 HP 1 이상이어야 시작할 수 있다 [SRD Rules Glossary]
                m.ability_loss = {}   # 줄어든 능력치 복구 [SRD Rules Glossary: Long Rest]
                m.hp_max_loss = 0     # Specter 생명 흡수: 회복 시점은 SRD 블록에 없음 → 긴 휴식에서 복구 [보완]
                m.hp = m.hp_max
                m.hd_left = m.hd_max  # 쓴 Hit Point Dice를 모두 회복 [SRD Rules Glossary: Long Rest]
                self.init_resources(m)  # 주문 슬롯·Second Wind 등 모두 회복 [SRD 직업 기능]
        s.vars["last_long_rest_end"] = s.minutes
        events.append(Event("rest", "여관에서 하룻밤을 보냈다. (긴 휴식: HP와 체력 주사위를 모두 회복) 종소리는 밤새 이어졌다."))
        self._save_checkpoint("긴 휴식 직후")
        events.append(Event("status", "(체크포인트 저장: 긴 휴식 직후)"))
        return events


    def _enter(self, room_id):
        """방에 들어간다 (move: 선택지, {"enter": 방} 효과, 게임 시작). 다른 장면의 방이면 장면 전환도 여기서 일어난다.

        순서: 위치·방문 기록·장면 번호 갱신 → (새 장면이면) 장면 전환 Event → 방 이름 Event
        → 그 방의 장면 묘사(desc) 카드 표시 → 방 진입 반응(on_enter, 한 번만) → (새 장면이면) 체크포인트 저장.
        """
        s = self.s
        if room_id not in self.c.rooms:
            raise ValueError(f"불러온 장면에 없는 방: {room_id}")
        prev_scene = s.scene
        new_scene = self.c.rooms[room_id]["scene"] > s.scene
        s.room = room_id
        s.visited.add(room_id)
        s.scene = max(s.scene, self.c.rooms[room_id]["scene"])  # 장면 번호는 올라가기만 함 [원본 p.3]
        events = []
        if new_scene:
            events.append(Event("scene", f"=== 장면 {prev_scene} 완료 → 장면 {s.scene}: {self.c.scene_titles[s.scene]} ===",
                                {"from": prev_scene, "to": s.scene}))
        events.append(Event("move", f"== {self.c.room_name(room_id)} ==", {"room": room_id}))
        for cid, card in self.c.cards.items():  # 방에 들어가면 장면 묘사 카드 표시
            if card["room"] == room_id and card["kind"] == "desc":
                events += self._show(cid)
        for i, hook in enumerate(self.c.rooms[room_id].get("on_enter", [])):  # 방 진입 반응 [보완]
            key = f"enter:{room_id}:{i}"
            if key not in s.once_done and self.cond(hook.get("requires")):
                s.once_done.add(key)
                events += self._apply(hook["effects"], None)
        if new_scene:
            if self.c.scene_status.get(s.scene) == "skeleton":
                events.append(Event("say", f"(장면 {s.scene}의 콘텐츠는 아직 구현되지 않았습니다. 방 이동만 가능합니다.)"))
            self._save_checkpoint(f"장면 {s.scene} 시작")
            events.append(Event("status", f"(체크포인트 저장: 장면 {s.scene} 시작)"))
        return events


    def _buy(self, item_id):
        """상점 구입 (buy: 선택지). 살 수 있는지(돈·재고)는 available_choices에서 이미 걸렀으므로 여기서는 바로 처리한다."""
        it = self.c.items[item_id]
        if self.s.gold_cp < it["price_cp"]:
            return [Event("status", f"돈이 모자라 {josa(it['name'], '을')} 살 수 없다. "
                                    f"(가격 {fmt_money(it['price_cp'])}, 가진 돈 {fmt_money(self.s.gold_cp)})")]
        self.s.gold_cp -= it["price_cp"]
        if self.s.stock.get(item_id) is not None:
            self.s.stock[item_id] -= 1
        self.s.inventory[item_id] = self.s.inventory.get(item_id, 0) + 1
        if item_id == "healers_kit":
            self.s.vars["healers_kit_uses"] = self.s.vars.get("healers_kit_uses", 0) + it["uses"]
        events = [Event("item", f"{josa(it['name'], '을')} 샀다. (소지금 {fmt_money(self.s.gold_cp)})", {"item": item_id})]
        reaction = self.c.buy_reactions.get(item_id)  # 구매 반응 [보완]
        if reaction and f"buy:{reaction['id']}" not in self.s.once_done and self.cond(reaction.get("requires")):
            self.s.once_done.add(f"buy:{reaction['id']}")
            events += self._apply(reaction["effects"], None)
        return events
