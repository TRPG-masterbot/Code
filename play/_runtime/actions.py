# 출력 — 배준호 · 마지막 수정: 2026-12-16 17:07 (한국시간)
"""플레이어 행동 의도와 장비·탐사 준비 조건을 판별합니다."""
# 원래 모듈의 import도 그대로 둬서, 이 모듈에서 가져가던 이름이 하나도 빠지지 않게 한다
import re
import unicodedata
import html
from copy import deepcopy
from itertools import product
import json
from pathlib import Path
# 내용은 actionsparts/ 폴더에 역할별로 나눠 두고, 여기서는 예전 import가 그대로 되게 전부 다시 내보낸다
from actionsparts.intents import *  # noqa: F401,F403
from actionsparts.world import *  # noqa: F401,F403

__all__ = [name for name in dir() if not name.startswith("__")]
