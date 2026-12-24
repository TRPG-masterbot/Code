"""장면 진행 믹스인들이 같이 쓰는 import·상수·도우미 (원래 campaign.py 앞부분을 stages·install로 나눔)."""
# 원래 모듈의 import도 그대로 둬서, 이 모듈에서 가져가던 이름이 하나도 빠지지 않게 한다
from copy import deepcopy
import hashlib
import json
from pathlib import Path
from game.combat import _mode
from game.dice import spread
from game.engine import PERIAPT_WOUND
from game.events import ChoiceView, Event, josa
from game.model import ABILITY_KO
# 내용은 같은 폴더의 stages·install에 역할별로 나눠 두고, 여기서는 예전 import가 그대로 되게 전부 다시 내보낸다
from campaignparts.stages import *  # noqa: F401,F403
from campaignparts.install import *  # noqa: F401,F403

__all__ = [name for name in dir() if not name.startswith("__")]
