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
session = requests.Session()        # 서버 연결을 다시 씀 (호출마다 새로 연결하지 않게)

SYSTEM = "You are a D&D rules assistant."     # 근거 선택·검증용 시스템 프롬프트


def tally(name):                    # 호출 수 1 올리기
    with LOCK:
        CALLS[name] += 1


def embed(texts):                   # 글 여러 개 → 벡터 여러 개
    res = session.post(
        f"{base.OLLAMA_URL}/api/embed",
        json={"model": base.EMBED_MODEL, "input": texts, "options": {"num_ctx": config.NUM_CTX}},
        timeout=300,
    )
    res.raise_for_status()
    tally("임베딩")
    return res.json()["embeddings"]


def post(messages, name, limit=None):   # LLM 호출 한 번 (번역·선택·검증·재시도 공통): 메시지 → 답 글
    options = {"num_ctx": config.NUM_CTX, "temperature": 0.0, "seed": config.GEN_SEED}
    if limit:
        options["num_predict"] = limit             # 출력 길이 제한 (짧은 답용)

    res = session.post(
        f"{base.OLLAMA_URL}/api/chat",
        json={"model": base.GEN_MODEL,
              "messages": messages,
              "stream": False,
              "think": False,                          # 생각 모드 끄기 (qwen3.5)
              "options": options},
        timeout=600,
    )
    res.raise_for_status()
    tally(name)
    return res.json()["message"]["content"]


def ask(prompt, name="번역"):        # 시스템 프롬프트 없는 호출 (번역, 재시도 가상 근거)
    return post([{"role": "user", "content": prompt}], name)


def chat(prompt, limit=None):       # 근거 선택·검증용 호출 (시스템 프롬프트 있음)
    messages = [{"role": "system", "content": SYSTEM},
                {"role": "user", "content": prompt}]
    return post(messages, "선택·검증", limit)


def ask3(prompt):                   # 짧은 답용 호출 (번호, 예/아니오): 최대 20토큰
    return chat(prompt, limit=20)
