"""Engine 믹스인들이 같이 쓰는 import·상수·도우미 (원래 engine.py 앞뒤 부분)."""
import copy
import math
import re

from ..combat import CombatMixin
from ..content import Content, npc_name
from ..dice import Dice, spread
from ..events import ChoiceView, Event, josa
from ..model import ABILITY_KO, GameState
from ..social import SocialMixin

SKILL_KO = {
    "athletics": "운동", "acrobatics": "곡예", "sleight_of_hand": "손재주", "stealth": "은신",
    "arcana": "비전", "history": "역사", "investigation": "수사", "nature": "자연", "religion": "종교",
    "animal_handling": "동물 조련", "insight": "통찰", "medicine": "의학", "perception": "감지",
    "survival": "생존", "deception": "기만", "intimidation": "위협", "performance": "공연",
    "persuasion": "설득",
}
TOOL_KO = {"thieves_tools": "도둑 도구"}
LONG_REST_MIN = 8 * 60          # [SRD Rules Glossary: Long Rest] 최소 8시간
LONG_REST_GAP_MIN = 16 * 60     # [SRD Rules Glossary: Long Rest] 끝난 뒤 16시간 대기
SHORT_REST_MIN = 60             # [SRD Rules Glossary: Short Rest] 1시간
# 종족 특성 → 피해 저항 / 상태를 피하는 구원에 이점. Dwarven Resilience [SRD p.84]
TRAIT_RESIST = {"dwarven_resilience": {"poison"}}
TRAIT_SAVE_ADV = {"dwarven_resilience": {"poisoned"}}
# 지속 효과(조건) → 그 상태를 피하는 구원에 이점. Antitoxin [SRD p.94]
EFFECT_SAVE_ADV = {"antitoxin": {"poisoned"}}
EXPIRE_TEXT = {"poisoned": "{name}의 중독이 풀렸다.", "antitoxin": "{subject} 마신 해독제의 효과가 끝났다."}
DAMAGE_KO = {"poison": "독", "bludgeoning": "타격"}
SENTENCE_SPLIT = re.compile(r'(?<=[.!?。])\s+|(?<=[.!?]")\s+')
PERIAPT_WOUND = "periapt_wound_closure"   # 장면 2 전사 아이템 [원본]. 동조 절차는 생략(얻으면 바로 착용) [보완 W7]
MOVE_KEYS = "abcde"            # 이동 선택지의 고정 키 (s/k/q/h/r/w와 겹치지 않음)


def fmt_money(cp):
    """cp 단위 정수를 화면용 글자로. 예: 1250 → '12 gp 5 sp'. 돈은 항상 cp 정수로 저장한다."""
    gp, rest = divmod(cp, 100)
    sp, cp_ = divmod(rest, 10)
    parts = [f"{gp} gp" if gp else "", f"{sp} sp" if sp else "", f"{cp_} cp" if cp_ else ""]
    return " ".join(p for p in parts if p) or "0 gp"


# 믹스인 파일들이 밑줄 이름까지 그대로 쓰도록 전부 내보낸다
__all__ = [name for name in dir() if not name.startswith("__")]
