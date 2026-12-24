# 출력 — 배준호 · 마지막 수정: 2026-12-16 17:07 (한국시간)
"""선택지 실행, 규칙 판정, 게임 상태 변경의 중심입니다.

입력: Content, 선택한 캐릭터 ID, 주사위 객체와 현재 실행할 선택지 ID입니다.
처리: available_choices로 가능한 행동을 구한 뒤 choose가 실제 실행 경로를 고릅니다.
장면 선택지는 판정과 효과 목록을 처리하며, 이동·구매·휴식·함정도 엔진 값에 반영합니다.
출력: 바뀐 GameState와 화면·대화 처리에서 읽을 Event 목록입니다.

content.py는 정의 자료, model.py는 현재 상태, dice.py는 굴림, events.py는 결과 형식입니다.
전투와 인물 충돌은 CombatMixin·SocialMixin으로 나누어 같은 엔진에 연결합니다.
gameplay.py가 사용자의 대화·행동을 이 실행 경로와 연결하고 결과를 출력에 전달합니다.

읽는 순서: Engine.__init__ → available_choices → choose → _run_choice/_apply.
이후 필요한 기능에 따라 판정, 피해, 휴식, 이동 함수를 살펴보면 됩니다.
세부 규칙 근거는 각 함수의 SRD 표기와 game/data의 규칙 자료에 남아 있습니다."""
from game.engineparts.base import *  # noqa: F401,F403  (예전처럼 from engine import ... 가 되게 다시 내보냄)
from game.engineparts.views import ViewMixin
from game.engineparts.choices import ChoiceMixin
from game.engineparts.life import LifeMixin
from game.engineparts.world import WorldMixin


class Engine(ViewMixin, ChoiceMixin, LifeMixin, WorldMixin, CombatMixin, SocialMixin):
    """한 판의 데이터·상태·주사위를 연결하는 게임 처리 객체입니다.

    self.c는 Content의 정의 자료, self.s는 현재 GameState, self.dice는 굴림을 담당합니다.
    opening에는 첫 방 진입 시 나온 Event를 보관하고, checkpoint에는 되돌릴 상태 사본을 둡니다.
    일반 행동은 현재 가능한 선택지로 확인한 뒤 choose를 통해 실행합니다."""


    def __init__(self, content=None, dice=None, seed=None, char_id=None):
        """선택한 캐릭터로 새 상태를 만들고 첫 방의 결과·자원·체크포인트를 준비합니다.

        content와 dice를 주면 그 객체를 사용하고, 생략하면 기본 자료와 주사위를 만듭니다.
        캐릭터 ID가 없으면 새 게임을 진행할 수 없으므로 오류를 냅니다."""
        if char_id is None:
            raise ValueError("플레이할 캐릭터를 골라야 합니다 (char_id). 1인 1캐릭터 [05-6 ①]")
        self.c = content or Content()
        self.dice = dice or Dice(seed)
        start = self.c.start_room
        self.s = GameState(party=self.c.new_party(char_id), room=start, scene=self.c.start_scene)
        self.s.vars["last_long_rest_end"] = None
        self.s.stock = {k: v.get("stock") for k, v in self.c.items.items() if "price_cp" in v}
        for m in self.s.party:
            self.init_resources(m)    # 주문 슬롯·Second Wind 등 (W6)
        self.checkpoint = None
        self.checkpoint_label = ""
        self.opening = self._enter(start)
        self._save_checkpoint("게임 시작")


    @property
    def hero(self):
        """플레이어 캐릭터. 1인 1캐릭터라 파티는 항상 한 명이다 (party 목록 구조는 핫시트용으로 남겨 둠)."""
        return self.s.party[0]
