# 카드 가져오기 (v5 ##1)
import os
import json

from common import config as base
from common import data
from scenario import config


def load():                         # 데이터 저장소 → /content/cards.json → (카드 목록, 방 이름표)
    data.fetch(config.FOLDER, [config.CARDS_NAME])
    path = os.path.join(base.LOCAL, config.CARDS_NAME)
    with open(path, "r", encoding="utf-8") as f:
        d = json.load(f)
    return d["cards"], d["rooms"]   # 카드 166장 / 방 id → 한글 이름표 (27개)
