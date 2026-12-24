# 출력 — 배준호 · 마지막 수정: 2026-12-14 16:35 (한국시간)
"""공개 사실과 질문 범위를 정리하고 답변의 사실 일치를 검사합니다."""
# 원래 모듈의 import도 그대로 둬서, 이 모듈에서 가져가던 이름이 하나도 빠지지 않게 한다
from copy import copy, deepcopy
from functools import lru_cache
import hashlib
import json
import math
import re
from copy import deepcopy
# 내용은 evidenceparts/ 폴더에 역할별로 나눠 두고, 여기서는 예전 import가 그대로 되게 전부 다시 내보낸다
from evidenceparts.observations import *  # noqa: F401,F403
from evidenceparts.projection import *  # noqa: F401,F403
from evidenceparts.claims import *  # noqa: F401,F403
from evidenceparts.answers import *  # noqa: F401,F403

__all__ = [name for name in dir() if not name.startswith("__")]
