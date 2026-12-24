# 출력 — 배준호 · 마지막 수정: 2026-12-16 17:07 (한국시간)
"""Engine에 연결되는 전투 계산과 차례 진행을 담당합니다.

입력: 조우 ID, 플레이어·몬스터 상태, 규칙 표, 주사위와 cmb: 형식의 선택지 ID입니다.
처리: 우선권으로 순서를 정하고, 주인공 차례에는 남은 행동·보너스 행동에 맞는 선택지를 만듭니다.
공격·주문·직업 기능을 실행한 뒤 적의 차례와 전투 종료 조건을 처리합니다.
출력: GameState.combat·캐릭터 자원의 변경과 명중·피해·종료를 설명하는 Event 목록입니다.

Engine이 CombatMixin을 상속하여 self.c·self.s·self.dice를 공유합니다.
플레이어 피해는 Engine._damage, 인물 전투 상태 반영은 SocialMixin과 연결됩니다.
몬스터·조우는 Content에서, 무기·방어구·주문·직업 수치는 rules.json에서 읽습니다.

읽는 순서: start_combat → _run_until_hero → combat_choices → combat_choose → _end_combat.
현재 방식은 위치·엄폐·사거리·기회 공격을 계산하지 않는 1인 전투입니다.
행동 횟수와 주문 슬롯·직업 사용 횟수는 서로 다른 필드로 관리합니다."""
from game.combatparts.base import *  # noqa: F401,F403  (예전처럼 from combat import ... 가 되게 다시 내보냄)
from game.combatparts.turns import TurnMixin
from game.combatparts.attacks import AttackMixin


class CombatMixin(TurnMixin, AttackMixin):
    """같은 Engine의 데이터·상태·주사위를 사용하도록 나눈 전투 기능 묶음입니다.

    독립 게임 객체를 새로 만들지 않고 Engine에 상속되어 작동합니다.
    주인공 피해·시간·장면 효과는 Engine의 함수와, NPC 부상 기록은 SocialMixin과 연결됩니다."""


