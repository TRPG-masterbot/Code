"""전투 믹스인들이 같이 쓰는 import·상수·도우미 (원래 combat.py 앞뒤 부분)."""
import math
import re

from ..dice import DICE_EXPR, spread
from ..events import ChoiceView, Event, josa

OUTCOME_KO = {"victory": "승리", "retreat": "물러남", "avoid": "전투 회피", "peace": "적대 해제", "defeat": "패배"}
DTYPE_KO = {"slashing": "베기", "piercing": "관통", "bludgeoning": "타격", "fire": "화염", "cold": "냉기",
            "radiant": "광휘", "necrotic": "사령", "acid": "산성", "force": "역장", "poison": "독", "psychic": "정신"}
TURN_UNDEAD_ROUNDS = 10        # 1분 [SRD p.37 Turn Undead]
FIEND_UNDEAD = ("fiend", "undead")   # Holy Water [SRD p.97]


def _mode(adv, dis):
    """이점과 불리가 함께 있으면 상쇄 [SRD p.7]."""
    if adv and dis:
        return "normal"
    return "advantage" if adv else "disadvantage" if dis else "normal"


def _add_dice(base, extra, times):
    """'4d6' + '1d6' × 2 → '6d6' (같은 주사위만)."""
    b, e = re.match(r"(\d+)d(\d+)", base), re.match(r"(\d+)d(\d+)", extra)
    return f"{int(b.group(1)) + int(e.group(1)) * times}d{b.group(2)}" + base[b.end():]


# 믹스인 파일들이 밑줄 이름까지 그대로 쓰도록 전부 내보낸다
__all__ = [name for name in dir() if not name.startswith("__")]
