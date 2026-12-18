# 리랭커 실험 보관 (12-10 ~ 12-14 · 결론: 끔 → 코드 삭제 12-17)

리랭커는 기각되어 코드에서 지웠다. 이 파일에 **실험 요약과 지우기 직전 코드**를 그대로 남긴다.
숫자의 자세한 표는 `experiments.md`의 같은 이름 실험에 있다. 결정 요약은 `DECISIONS.md`.

- 지우기 직전 커밋: `6478a19` (main-test) → `git show 6478a19:rulebook/rerank.py` 로 원본 파일도 꺼낼 수 있다
- 다시 켜려면: 아래 세 코드를 원래 자리(`rerank.py` 새 파일 · `config.py` 끝 · `search.py`의 `retrieve`)에 되돌리고 `RERANK = True`

---

## 실험 요약

| 실험 | 날짜 · lab | 무엇을 | 결과 | 판정 |
|---|---|---|---|---|
| R0 | 12-10 · 실험3 | 갈래당 20개로 넓혀 정답이 몇 등까지 들어오나 | Hit@5 124 · @10 131 · @20 134. 5등 밖·20등 안 10문항이 리랭커로 올릴 수 있는 최대치 | R1 진행 |
| R1 | 12-10 · 실험4 | bge-reranker-v2-m3를 7번째 갈래로 (RRF 상위 20 → 5, 비중 1, 원문 질문) | 검색 Hit@5 128 → 131, MRR 0.80 → 0.82. 정답 근거는 118로 그대로 (재시도가 살리던 문항과 겹침), +0.5초 · GPU +1.6GB | 보류 |
| L4 재측정 | 12-11 | R1을 같은 서버에서 다시 · 재시도 없음과 비교 | R1 정답 근거 120 (기준 121), 시간 +4.6%. R1 + 재시도 없음은 −6 → 재시도는 유지 | R1 채택 가능 |
| R2 | 12-11 · 실험6 | 리랭커 질문을 번역①(영어)으로 | 모든 지표가 R1과 같거나 조금 낮음 (119 vs 120) | 기각, 원문 유지 |
| 리랭커 1등 vs LLM 선택 | 12-11 · 실험8 | 고르는 일을 리랭커 1등에 맡기면 | LLM 선택 110 맞음 vs 리랭커 1등 87. 확신할 때만 써도 많아야 +1 | 기각 |
| R3 | 12-11 · 실험10 | 리랭커 최고 점수로 룰북 밖 질문 거절 | 답 있는 질문도 점수가 0 근처라 두 무리가 겹침. 기준 0.01에서도 26문항 잘못 거절 | 기각 |
| 모델 비교 | 12-11 · 실험20·21 | embeddinggemma로 바꾼 뒤 끔 · bge · Qwen3 · mxbai · gte | 끔 124~125 · bge 120 (다른 근거 8 → 12) · mxbai 124.3 (+0.3초) | **끔 채택** |
| 테스트 세트 | 12-11 · 실험22 | 끔 vs mxbai | 끔 36 · mxbai 38 (흔들림 안). 사람 말투 질문에서 mxbai가 검색 3등 안 +6 | 끔 유지 |
| 번역① 다시 | 12-14 · 실험23 | mxbai에 번역① | 정답 근거 같고 답 없는 질문 통과 1 → 3 | 원문 유지 |
| 기본 vs 심화 단계별 | 12-11 · 실험15 | 단계별 누적에 리랭커 단계 | 122 → 119 (검색 순위만 오르고 정답 근거는 안 오름) | – |

**배운 것**
- 리랭커는 검색 순위(Hit·MRR)는 확실히 올리지만, 병목이 LLM의 선택·검증이라 최종 정답 근거로 이어지지 않았다
- 한국어 질문 ↔ 영어 본문이라 리랭커 점수의 절댓값이 낮다. 순서 비교에는 쓸 수 있어도 거절 기준값으로는 못 쓴다
- embeddinggemma로 바꾼 뒤에는 검색이 이미 좋아져 리랭커가 비슷한 규칙을 위로 올리는 손해가 더 컸다
- 3-2 엑셀 단계별 표의 리랭커 단계(119)는 이 코드로 잰 값이다. 다시 재려면 코드를 되돌려야 한다

---

## 지우기 직전 코드

### `rulebook/rerank.py` (파일 전체)

```python
# 리랭커 (R1) : 질문과 후보를 한 쌍씩 점수 매겨 다시 줄 세우기
import threading

from rulebook import config

model = None                            # 처음 쓸 때 한 번만 불러옴
loaded = None                           # 지금 불러온 모델 이름 (RERANK_MODEL이 바뀌면 다시 불러옴)
LOCK = threading.Lock()


def ready():                            # 리랭커 모델 불러오기 (GPU 있으면 GPU, 절반 정밀도로 메모리 절약)
    global model, loaded
    with LOCK:
        if loaded != config.RERANK_MODEL:
            from sentence_transformers import CrossEncoder   # 리랭커를 켤 때만 torch를 불러옴 (끄면 RAM·시간 그대로)
            if model is not None:                            # 앞 모델을 GPU에서 내림 (실험에서 모델을 바꿀 때)
                import torch
                model = None
                torch.cuda.empty_cache()
            model = CrossEncoder(config.RERANK_MODEL, max_length=512,
                                 model_kwargs={"torch_dtype": "float16"})
            loaded = config.RERANK_MODEL
        return model


def top(question, chunks, k=5):         # 질문 + 후보들 → 리랭커 점수 높은 순 k개
    pairs = [(question, c["text"]) for c in chunks]
    s = ready().predict(pairs)
    order = sorted(range(len(chunks)), key=lambda i: -s[i])
    return [chunks[i] for i in order[:k]]
```

### `rulebook/config.py` (끝부분)

```python
# 리랭커
RERANK = False                            # 리랭커 7번째 갈래 (12-11 끔: embeddinggemma와 함께면 bge 리랭커가 다른 근거를 늘리고, 끔·mxbai가 같은 수준이라 빠른 쪽, 실험20·21)
RERANK_MODEL = "BAAI/bge-reranker-v2-m3"  # 크로스 인코더 리랭커
RERANK_POOL = 20                          # 리랭커가 다시 매길 후보 수 (RRF 상위 20)
RERANK_WEIGHT = 1                         # 7번째 갈래 비중
RERANK_QUERY = "원문"                     # 리랭커에 넣을 질문: "원문"(사용자 질문) 또는 "번역1"(번역①, 청크와 같은 영어)
```

### `rulebook/search.py`의 `retrieve` (리랭커 갈래 포함, 맨 위에 `from rulebook import rerank`)

```python
def retrieve(question, k=None):     # 최종 검색: 질문 → (청크 k개, [원문, 번역①, 번역②])
    if k is None:
        k = config.TOP_K
    wide = config.RERANK_POOL if config.RERANK else config.POOL_K       # 리랭커를 켜면 갈래마다 넉넉히 (20)

    job1 = pool.submit(translate1, question)
    job2 = pool.submit(translate2, question)
    job0 = pool.submit(semantic, question, wide)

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
        query = en1 if config.RERANK_QUERY == "번역1" else question   # 리랭커에 넣을 질문 (번역①이면 영어끼리 비교)
        lists.append(rerank.top(query, candidates, config.POOL_K))
        weights = weights + [config.RERANK_WEIGHT]

    return merge(lists, weights, k), [question, en1, en2]
```
