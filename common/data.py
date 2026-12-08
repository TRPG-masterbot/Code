# 데이터 저장소(TRPG-masterbot/data)에서 파일 받기
import os
import requests

from common import config


def fetch(folder, names):           # 데이터 저장소의 folder/name 파일들 → /content/name
    for name in names:
        res = requests.get(f"{config.DATA}/{folder}/{name}", timeout=60)
        res.raise_for_status()                     # 파일 이름이나 주소가 틀리면 여기서 멈춤
        with open(os.path.join(config.LOCAL, name), "wb") as f:
            f.write(res.content)
        print("받음:", name, len(res.content), "bytes")


def fetch2(folder, name):           # 있으면 받고 없으면 넘어가기 (캐시 파일용): 받았으면 True
    res = requests.get(f"{config.DATA}/{folder}/{name}", timeout=60)
    if res.status_code != 200:
        return False
    with open(os.path.join(config.LOCAL, name), "wb") as f:
        f.write(res.content)
    return True
