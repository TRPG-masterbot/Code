# LLM·임베딩 호출 (v1.9 Ex01-a 호출 수 · Ex01-b embed · Ex06 ask · Ex11 chat)
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import requests

from common import config as base
from rulebook import config

# 호출 수 세기 (실험 기록용): 동시 실행이라 잠금을 걸고 1씩 올림
CALLS = Counter()
LOCK = threading.Lock()

pool = ThreadPoolExecutor(max_workers=base.NUM_PARALLEL)   # 번역·검증을 동시에 실행

SYSTEM = "You are a D&D rules assistant."     # 근거 선택·검증용 시스템 프롬프트


def tally(name):                    # 호출 수 1 올리기
    with LOCK:
        CALLS[name] += 1


def embed(texts):                   # 글 여러 개 → 벡터 여러 개
    res = requests.post(
        f"{base.OLLAMA_URL}/api/embed",
        json={"model": base.EMBED_MODEL, "input": texts, "options": {"num_ctx": config.NUM_CTX}},
        timeout=300,
    )
    res.raise_for_status()
    tally("임베딩")
    return res.json()["embeddings"]


def ask(prompt):                    # 번역용 LLM 호출 (시스템 프롬프트 없음)
    options = {
        "temperature": 0.0,
        "seed": config.GEN_SEED,
        "num_ctx": config.NUM_CTX,
    }
    res = requests.post(
        f"{base.OLLAMA_URL}/api/chat",
        json={"model": base.GEN_MODEL,
              "messages": [{"role": "user", "content": prompt}],
              "stream": False,
              "think": False,                          # 생각 모드 끄기 (qwen3.5)
              "options": options},
        timeout=300,
    )
    res.raise_for_status()
    tally("번역")
    return res.json()["message"]["content"]


def chat(prompt, limit=None):       # 근거 선택·검증용 LLM 호출 (시스템 프롬프트 있음)
    options = {"num_ctx": config.NUM_CTX, "temperature": 0.0, "seed": config.GEN_SEED}
    if limit:
        options["num_predict"] = limit             # 출력 길이 제한 (짧은 답용)

    model = config.SELECT_MODEL or base.GEN_MODEL  # 선택·검증만 다른 모델로 바꿀 수 있게
    body = {"model": model,
            "messages": [{"role": "system", "content": SYSTEM},
                         {"role": "user", "content": prompt}],
            "stream": False,
            "options": options}
    if model.startswith("qwen3"):                  # 생각 모드가 있는 모델만 끄기 (qwen2.5 등은 이 옵션이 없음)
        body["think"] = False

    res = requests.post(f"{base.OLLAMA_URL}/api/chat", json=body, timeout=600)
    res.raise_for_status()
    tally("선택·검증")
    return res.json()["message"]["content"]


def ask3(prompt):                   # 짧은 답용 호출 (번호, 예/아니오): 최대 20토큰
    return chat(prompt, limit=20)
