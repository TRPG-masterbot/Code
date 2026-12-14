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

# 단계별 토큰 (상용 모델 비용 어림용): "선택 입력"·"선택 출력"·"선택 글자"·"선택 호출"
# 입력 토큰은 Ollama가 센 값 (앞부분이 캐시되면 적게 셀 수 있음) → 프롬프트 글자 수도 같이 셈
TOKENS = Counter()

pool = ThreadPoolExecutor(max_workers=base.NUM_PARALLEL)   # 번역·검증을 동시에 실행
session = requests.Session()        # 서버 연결을 다시 씀 (호출마다 새로 연결하지 않게)

SYSTEM = "You are a D&D rules assistant."     # 근거 선택·검증용 시스템 프롬프트


def tally(name):                    # 호출 수 1 올리기
    with LOCK:
        CALLS[name] += 1


def count(stage, reply, chars):     # 단계별 토큰·글자·호출 수 더하기
    with LOCK:
        TOKENS[f"{stage} 입력"] += reply.get("prompt_eval_count", 0)
        TOKENS[f"{stage} 출력"] += reply.get("eval_count", 0)
        TOKENS[f"{stage} 글자"] += chars
        TOKENS[f"{stage} 호출"] += 1


def embed(texts, kind="query"):     # 글 여러 개 → 벡터 여러 개 (kind: 질문 쪽 "query" / 청크·제목 쪽 "doc" → 모델이 요구하는 머리말)
    head = config.QUERY_PREFIX if kind == "query" else config.DOC_PREFIX
    texts = [head + t for t in texts]
    if "/" in base.EMBED_MODEL:                 # 허깅페이스 이름 (예: intfloat/multilingual-e5-small) → 이 런타임 GPU에서 직접
        vecs = local(texts)
    else:                                       # Ollama 모델 (embeddinggemma, bge-m3 등)
        res = session.post(
            f"{base.OLLAMA_URL}/api/embed",
            json={"model": base.EMBED_MODEL, "input": texts, "options": {"num_ctx": config.NUM_CTX}},
            timeout=300,
        )
        res.raise_for_status()
        vecs = res.json()["embeddings"]
    tally("임베딩")
    return vecs


encoder = None                      # 허깅페이스 임베딩 모델 (쓸 때만 불러옴)
encoded = None                      # 지금 불러온 모델 이름 (바뀌면 다시 불러옴)
ENCLOCK = threading.Lock()


def local(texts):                   # sentence-transformers 모델로 임베딩 (길이 1로 맞춤)
    global encoder, encoded
    with ENCLOCK:
        if encoded != base.EMBED_MODEL:
            from sentence_transformers import SentenceTransformer   # 쓸 때만 torch를 불러옴
            encoder = SentenceTransformer(base.EMBED_MODEL)
            encoded = base.EMBED_MODEL
    vecs = encoder.encode(texts, normalize_embeddings=True, batch_size=config.BATCH, show_progress_bar=False)
    return vecs.tolist()


def post(messages, name, limit=None, stage=None):   # LLM 호출 한 번 (번역·선택·검증·재시도 공통): 메시지 → 답 글 (stage: 토큰 셀 단계 이름)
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
    reply = res.json()
    tally(name)
    count(stage or name, reply, sum(len(m["content"]) for m in messages))
    return reply["message"]["content"]


def ask(prompt, name="번역"):        # 시스템 프롬프트 없는 호출 (번역, 재시도 가상 근거)
    return post([{"role": "user", "content": prompt}], name)


def chat(prompt, limit=None, stage="선택·검증"):   # 근거 선택·검증용 호출 (시스템 프롬프트 있음)
    messages = [{"role": "system", "content": SYSTEM},
                {"role": "user", "content": prompt}]
    return post(messages, "선택·검증", limit, stage)


def ask3(prompt, stage="선택·검증"):   # 짧은 답용 호출 (번호, 예/아니오): 최대 20토큰
    return chat(prompt, limit=20, stage=stage)
