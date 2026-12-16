# 카드 가져오기 (v5 ##1)
import os
import json

from scenario import config

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # Code 저장소 맨 위 폴더


def load():                         # Code 저장소의 카드 파일 → (카드 목록, 방 이름표). 게임 엔진과 같은 파일
    path = os.path.join(ROOT, config.CARDS)
    with open(path, "r", encoding="utf-8") as f:
        d = json.load(f)
    return d["cards"], d["rooms"]   # 카드 166장 / 방 id → 한글 이름표 (27개)
