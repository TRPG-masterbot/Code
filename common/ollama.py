# Ollama 서버 켜기 · 모델 받기 (설치는 main.ipynb의 셀에서)
import os
import time
import subprocess
import requests

from common import config


def wait(url, seconds=120):         # 서버가 켜질 때까지 1초마다 확인
    for _ in range(seconds):
        try:
            if requests.get(url, timeout=2).status_code == 200:
                print("서버 준비 완료:", url)
                return
        except Exception:
            pass                    # 아직 안 켜짐 → 다시 확인
        time.sleep(1)
    print("서버가 아직 준비되지 않았습니다. ollama.log를 확인하세요")


def start():                        # 서버를 백그라운드로 켜기
    os.environ["OLLAMA_KEEP_ALIVE"] = "1h"                         # 모델을 1시간 동안 메모리에 유지
    os.environ["OLLAMA_NUM_PARALLEL"] = str(config.NUM_PARALLEL)   # 요청을 동시에 처리
    subprocess.Popen("nohup ollama serve > ollama.log 2>&1 &", shell=True)
    wait(config.OLLAMA_URL)


def pull(models):                   # 모델을 백그라운드로 받고, 다 받을 때까지 기다리기 (최대 10분)
    names = " && ".join(f"ollama pull {m}" for m in models)
    subprocess.Popen(f'nohup sh -c "{names}" > pull.log 2>&1 &', shell=True)

    t0 = time.time()
    while time.time() - t0 < 600:
        out = subprocess.run(["ollama", "list"], capture_output=True, text=True).stdout   # 받은 모델 목록
        if all(m in out for m in models):
            print(f"모델 준비 완료 ({int(time.time() - t0)}초 기다림)")
            return True
        print("아직 받는 중...", int(time.time() - t0), "초")
        time.sleep(15)

    print("10분이 지나도 안 받아졌어요. pull.log를 확인하세요:")
    print(open("pull.log").read()[-500:])
    return False
