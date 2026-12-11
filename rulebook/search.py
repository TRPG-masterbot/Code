# 최종 검색 retrieve: 임베딩 3갈래 + 키워드 2갈래 + 제목 1갈래 → 가중 RRF (v1.9 Ex08 keyword · Ex09)
import numpy as np

from rulebook import rerank
from rulebook import config, store
from rulebook.llm import embed, pool
from rulebook.translate import translate1, translate2


def keyword(question, k=10):        # 키워드 검색 → 점수 높은 청크 k개
    order = np.argsort(-store.bm25.scores(question))   # 점수 큰 순서
    return [store.rulechunks[i] for i in order[:k]]


def titlesearch(names, k=None):     # 번역② 이름들 → 제목이 가장 비슷한 청크 k개: ["Prone", "Stand Up"] → [Prone 청크, ...]
    if k is None:
        k = config.POOL_K
    vecs = np.array(embed(names), dtype="float32")
    vecs = vecs / np.linalg.norm(vecs, axis=1, keepdims=True)
    sims = vecs @ store.headvec.T           # 이름 × 제목 유사도 표
    best = sims.max(axis=0)                 # 제목마다 가장 잘 맞는 이름의 점수
    order = np.argsort(-best)[:k]
    return [store.heads[i] for i in order]


def semantic(texts, k=5):           # 임베딩 검색: 글 여러 개 → 비슷한 청크 k개 (글끼리 합침)
    vectors = embed(texts)
    res = store.rulebase.query(query_embeddings=vectors, n_results=k)

    best = {}                                                # 같은 청크가 여러 번 나오면 가장 높은 점수만
    for ids, dists in zip(res["ids"], res["distances"]):
        for key, dist in zip(ids, dists):
            i = int(key)                                     # Chroma id "12" → 청크 번호 12
            score = 1 - dist                                 # 코사인 거리 → 유사도 (클수록 비슷)
            best[i] = max(best.get(i, -1.0), score)

    order = sorted(best, key=best.get, reverse=True)
    return [store.rulechunks[i] for i in order[:k]]


def semantic2(texts, k=5):          # 임베딩 검색을 글마다 따로: [번역①, 번역②] → [[청크 k개], [청크 k개]]
    vectors = embed(texts)          # 임베딩 호출은 한 번에
    res = store.rulebase.query(query_embeddings=vectors, n_results=k)

    lists = []
    for ids in res["ids"]:
        found = []
        for key in ids:
            found.append(store.rulechunks[int(key)])
        lists.append(found)
    return lists


def merge(lists, weights, k=None):  # 여러 검색 결과 → 순위 점수(RRF)로 합친 청크 k개
    if k is None:
        k = config.TOP_K
    # 점수 = 비중 / (RRF_C + 순위): 여러 목록에서 위에 있을수록 점수가 높아짐
    score, lookup = {}, {}
    for items, w in zip(lists, weights):
        for r, c in enumerate(items, 1):           # r = 순위 (1부터)
            score[c["id"]] = score.get(c["id"], 0) + w / (config.RRF_C + r)
            lookup[c["id"]] = c

    order = sorted(score, key=score.get, reverse=True)
    return [lookup[i] for i in order[:k]]


def retrieve(question, k=None):     # 최종 검색: 질문 → (청크 k개, [원문, 번역①, 번역②])
    if k is None:
        k = config.TOP_K
    wide = config.RERANK_POOL if config.RERANK else config.POOL_K       # 리랭커를 켜면 갈래마다 넉넉히 (20)

    job1 = pool.submit(translate1, question)
    job2 = pool.submit(translate2, question)
    job0 = pool.submit(semantic, [question], wide)

    en1 = job1.result()
    en2 = job2.result()
    first = job0.result()

    pair = semantic2([en1, en2], wide)

    names = [n.strip() for n in en2.split(",") if n.strip()]   # "Grappling, Grappled" → ["Grappling", "Grappled"]
    if not names:
        names = [en2]

    full = [
        first,                                       # 임베딩: 원문 질문
        pair[0],                                     # 임베딩: 번역①
        pair[1],                                     # 임베딩: 번역②
        keyword(en1, wide),                          # 키워드: 번역①
        keyword(en2, wide),                          # 키워드: 번역②
        titlesearch(names, wide),                    # 제목: 번역② 이름들
    ]
    lists = [items[:config.POOL_K] for items in full]   # 기존 6갈래는 그대로 5개씩 (리랭커 꺼져 있으면 지금과 같음)
    weights = config.SEARCH_WEIGHTS

    if config.RERANK:
        candidates = merge(full, config.SEARCH_WEIGHTS, config.RERANK_POOL)
        asked = en1 if config.RERANK_QUERY == "번역1" else question      # R2: 리랭커도 영어 대 영어로 비교
        lists.append(rerank.top(asked, candidates, config.POOL_K))
        weights = weights + [config.RERANK_WEIGHT]

    return merge(lists, weights, k), [question, en1, en2]
