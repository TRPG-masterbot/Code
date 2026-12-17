# LLM·임베딩 호출 (v1.9 Ex01-a 호출 수 · Ex01-b embed · Ex06 ask · Ex11 chat)
# 생성은 config.LLM에 따라 Gemini(상용) 또는 Ollama(로컬), 임베딩은 늘 Ollama
import getpass, os, threading, time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import requests

from common import config as base
from rulebook import config

# 호출 수 세기 (실험 기록용): 동시 실행이라 잠금을 걸고 1씩 올림
CALLS = Counter()
LOCK = threading.Lock()

# 단계별 토큰 (상용 모델 비용 어림용): "선택 입력"·"선택 출력"·"선택 글자"·"선택 호출"
# 입력 토큰은 Ollama·Gemini가 센 값 (Ollama는 앞부분이 캐시되면 적게 셀 수 있음) → 프롬프트 글자 수도 같이 셈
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


def login():                        # Gemini API 키 준비: 환경 변수에 없으면 한 번 물어봄 (main 스레드에서만, 화면·파일에 안 남음)
    if config.LLM != "gemini" or os.environ.get(config.KEY_NAME):
        return
    if threading.current_thread() is not threading.main_thread():
        raise RuntimeError(f"Gemini API 키가 없어요: 먼저 llm.login()을 실행하거나 환경 변수 {config.KEY_NAME}를 넣어 주세요")
    os.environ[config.KEY_NAME] = getpass.getpass("Gemini API 키: ")


def server(messages, limit):        # 로컬 Ollama 한 번 → (답 글, 입력 토큰, 출력 토큰)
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
    return reply["message"]["content"], reply.get("prompt_eval_count", 0), reply.get("eval_count", 0)


def gemini(messages, limit):        # Gemini 한 번 → (답 글, 입력 토큰, 출력 토큰): 429·5xx면 쉬었다가 다시
    login()
    body = {"model": config.GEMINI_MODEL, "messages": messages, "temperature": 0,
            "max_tokens": max(limit or 0, config.OUT_MIN), "reasoning_effort": config.THINK}
    head = {"Authorization": f"Bearer {os.environ[config.KEY_NAME]}"}
    for wait in [1, 2, 4, 8, 16, 0]:
        res = session.post(config.GEMINI_URL, headers=head, json=body, timeout=120)
        if res.status_code not in (429, 500, 502, 503) or wait == 0:
            break
        time.sleep(wait)
    if not res.ok:                                 # 실패 이유 보기 (키는 안 찍힘)
        print("Gemini 오류:", res.status_code, res.text[:300])
    res.raise_for_status()
    data = res.json()
    use = data.get("usage", {})
    text = data["choices"][0]["message"]["content"] or ""
    if limit:                                      # 짧은 답용(번호, 예/아니오)은 앞부분만 (로컬 20토큰 제한과 같은 조건)
        text = text[:80]
    out = use.get("total_tokens", 0) - use.get("prompt_tokens", 0)   # 출력 = 답 + 생각 토큰 (생각도 비용에 들어감)
    return text, use.get("prompt_tokens", 0), out


def post(messages, name, limit=None, stage=None):   # LLM 호출 한 번 (번역·선택·검증·재시도 공통): 메시지 → 답 글 (stage: 토큰 셀 단계 이름)
    if config.LLM == "gemini":
        text, tin, tout = gemini(messages, limit)
    else:
        text, tin, tout = server(messages, limit)
    tally(name)
    count(stage or name, {"prompt_eval_count": tin, "eval_count": tout}, sum(len(m["content"]) for m in messages))
    return text


def ask(prompt, name="번역"):        # 시스템 프롬프트 없는 호출 (번역, 재시도 가상 근거)
    return post([{"role": "user", "content": prompt}], name)


def chat(prompt, limit=None, stage="선택·검증"):   # 근거 선택·검증용 호출 (시스템 프롬프트 있음)
    messages = [{"role": "system", "content": SYSTEM},
                {"role": "user", "content": prompt}]
    return post(messages, "선택·검증", limit, stage)


def ask3(prompt, stage="선택·검증"):   # 짧은 답용 호출 (번호, 예/아니오): 최대 20토큰
    return chat(prompt, limit=20, stage=stage)
