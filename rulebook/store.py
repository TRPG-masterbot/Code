# 청크 읽기 · 임베딩 · Chroma · BM25 · 제목 벡터 (v1.9 Ex01 · Ex08 · Ex09-a · Ex13)
# load()를 한 번 부르면 아래 값들이 채워짐. 다른 파일은 store.rulechunks처럼 꺼내 씀
import os
import re
import json
import hashlib
import numpy as np
import chromadb
from tqdm import tqdm               # 글자 막대 (VS Code + Colab에서는 위젯 막대가 안 움직임)
import threading

from common import config as base
from common import data
from rulebook import config
from rulebook import llm
from rulebook.llm import embed
from rulebook.bm25 import BM25, tokenize

rulechunks = []     # 검색 대상 청크
emb = None          # 청크 임베딩 (청크 수 × 1024)
rulebase = None     # Chroma 컬렉션
bm25 = None         # 키워드 검색
heads = []          # (제목, 쪽)마다 첫 청크 하나
headvec = None      # 제목 임베딩 (길이 1)
parts = {}          # 나뉜 조각 모음: (제목, 쪽) → {조각 번호: 청크}
done = False        # load()가 끝까지 마쳤는지 (rulechunks만 차고 중간에 멈춘 상태를 준비 완료로 보지 않게)
built = None        # 준비할 때 쓴 (청크 파일, 임베딩 모델, 청크 머리말) → 설정이 바뀌면 다시 준비
LOADLOCK = threading.Lock()     # 첫 질문이 동시에 여러 개 와도 준비는 한 번만

def read(path):                     # 청크 파일 → 규칙 청크만
    chunks = []
    for line in open(path, encoding="utf-8"):   # jsonl = 한 줄에 청크 하나
        c = json.loads(line)
        if c["meta"]["type"] == "rule":         # 규칙 청크만 검색 대상
            chunks.append(c)
    return chunks


def vectors(chunks):                # 청크 임베딩: 로컬 → 데이터 저장소 → 새로 계산 순서로 찾기
    # 청크 내용 지문: 청크나 머리말이 한 글자라도 바뀌면 다른 파일 이름 → 옛 임베딩이 섞이지 않음
    stamp = hashlib.md5((config.DOC_PREFIX + "".join(c["text"] for c in chunks)).encode("utf-8")).hexdigest()[:8]
    tag = re.sub(r"[^\w.-]", "-", base.EMBED_MODEL)          # 모델 이름도 파일 이름에 (모델이 바뀌면 다른 파일): "qwen3-embedding:0.6b" → "qwen3-embedding-0.6b"
    name = f"{config.CHUNK_NAME}_{stamp}_{tag}_emb.npy"
    path = os.path.join(base.LOCAL, name)
    print("임베딩 파일:", name)

    if not os.path.exists(path):                # 새 런타임: 데이터 저장소에 올려 둔 게 있으면 받기
        data.fetch2(config.FOLDER, name)

    if os.path.exists(path):
        saved = np.load(path)
        if saved.shape[0] == len(chunks):
            print("캐시 사용:", saved.shape)
            return saved

    vecs = []
    for i in tqdm(range(0, len(chunks), config.BATCH)):   # 32개씩 묶어서 요청
        batch = [c["text"] for c in chunks[i:i + config.BATCH]]
        vecs += embed(batch, "doc")
    result = np.array(vecs, dtype="float32")
    np.save(path, result)
    print("새로 계산:", result.shape, "→ 데이터 저장소 Min/에 올려 두면 다음 런타임부터 받아 씀")
    return result


def collection(chunks, vecs):       # Chroma 컬렉션 (메모리에만, 있으면 지우고 새로)
    client = chromadb.Client()
    try:
        client.delete_collection("rules")
    except Exception:
        pass

    col = client.create_collection(
        name="rules",
        configuration={"hnsw": {"space": "cosine",    # 코사인 유사도로 비교
                                "ef_search": 200}},   # 검색할 때 더 넓게 살펴봄
    )
    ids = [str(i) for i in range(len(chunks))]                # Chroma id = 청크 순서 번호 (문자열)
    metadatas = [{"h1": c["meta"]["h1"]} for c in chunks]     # 장 이름
    col.add(ids=ids, embeddings=vecs.tolist(), metadatas=metadatas)
    print("컬렉션에 들어간 벡터 수:", col.count())
    return col


def load():                         # 청크 파일을 읽고 검색 준비를 모두 마치기
    global rulechunks, emb, rulebase, bm25, heads, headvec, parts, done, built

    # 데이터 저장소에서 청크 파일 받기 (평가용 파일은 record.py에서)
    data.fetch(config.FOLDER, [f"{config.CHUNK_NAME}.jsonl"])

    rulechunks = read(os.path.join(base.LOCAL, f"{config.CHUNK_NAME}.jsonl"))
    print("검색 대상 청크:", len(rulechunks))

    emb = vectors(rulechunks)
    rulebase = collection(rulechunks, emb)

    # 키워드 검색: 제목을 두 번 넣어서 제목 단어가 점수를 더 받게
    docs = []
    for c in rulechunks:
        title = c["meta"]["title"]
        docs.append(tokenize(title + " " + title + " " + c["text"]))
    bm25 = BM25(docs)

    # 제목 검색: (제목, 쪽)마다 첫 청크 하나만 → 제목만 임베딩
    heads = []
    seen = set()
    for c in rulechunks:
        key = (c["meta"]["title"], c["meta"]["page"])
        if key not in seen:
            seen.add(key)
            heads.append(c)
    vecs = []
    for i in range(0, len(heads), config.BATCH):
        batch = [c["meta"]["title"] for c in heads[i:i + config.BATCH]]
        vecs += embed(batch, "doc")
    headvec = np.array(vecs, dtype="float32")
    headvec = headvec / np.linalg.norm(headvec, axis=1, keepdims=True)   # 길이 1로 → 내적 = 코사인 유사도
    print("제목 수:", len(heads))

    # 나뉜 조각끼리 모아 두기
    parts = {}
    for c in rulechunks:
        meta = c["meta"]
        if "part" not in meta:                  # 나뉘지 않은 청크는 건너뜀
            continue
        key = (meta["title"], meta["page"])
        if key not in parts:
            parts[key] = {}
        parts[key][meta["part"]] = c

    done = True                                 # 끝까지 왔을 때만 준비 완료 (중간에 실패하면 다음 질문 때 처음부터 다시)
    built = setting()


def setting():                      # 준비 결과를 좌우하는 설정: 하나라도 바뀌면 옛 벡터와 질문 벡터가 안 맞음
    return (config.CHUNK_NAME, base.EMBED_MODEL, config.DOC_PREFIX)


def ready():                        # 준비가 안 됐거나 설정이 바뀌었으면 준비하기 (그 밖엔 바로 넘어감)
    llm.login()                     # Gemini면 API 키를 여기서 한 번 받음 (노트북 준비 셀은 main 스레드라 입력창이 뜸)
    with LOADLOCK:
        if not done or built != setting():
            load()


# ── 청크 다루기 (검색은 나뉜 조각으로, 검증·GM 전달은 원본 전체로) ──

def heading(chunk):                 # 청크 머리줄: "Rules Glossary > Rules Definitions > Prone\n..." → "Rules Glossary > Rules Definitions > Prone"
    return chunk["text"].split("\n", 1)[0]


def content(chunk):                 # 청크 본문 (둘째 줄부터)
    return chunk["text"].split("\n", 1)[1]


def place(chunk):                   # 규칙 위치 (제목, 쪽): 같은 규칙의 다른 조각을 한 번만 검증하려고
    return (chunk["meta"]["title"], chunk["meta"]["page"])


def expand(chunk):                  # 나뉜 조각 → 원본 전체: 조각 2/3 → 조각 1 + 2 + 3 이어 붙인 청크
    meta = chunk["meta"]
    if "part" not in meta:
        return chunk

    group = parts[(meta["title"], meta["page"])]

    texts = []
    for k in range(1, meta["parts"] + 1):       # 1번 조각부터 마지막 조각까지 순서대로
        texts.append(content(group[k]))
    whole = " ".join(texts)

    return {"id": chunk["id"], "text": heading(chunk) + "\n" + whole, "meta": meta}
