# 룰북 RAG

한국어로 물은 D&D 규칙 질문에 맞는 근거 규칙 **하나**를 영어 룰북(SRD 5.2)에서 찾아 GM에게 넘긴다. 근거가 확실하지 않으면 거절한다.

- 자세한 실험 표 (12-15까지 전부): [`archive/experiments.md`](archive/experiments.md)
- 설정마다 왜 지금 값인지: [`DECISIONS.md`](DECISIONS.md)
- 리랭커 실험과 지운 코드: [`archive/reranker.md`](archive/reranker.md)

---

## 1. 다른 파트에서 쓰는 법

```python
from rulebook.graph import evidence
result = evidence("레인저는 11레벨에 무슨 기능을 얻어?")
```

| status | 들어 있는 키 |
|---|---|
| `ok` | `title` · `page` · `path` · `text`(영어 본문) · `queries` · `picked` · `tries` |
| `refuse` | `candidates`(제목·쪽 3개) · `queries` · `tries` |

- 입력 파트 `search_rag()`가 부른다. **키 이름은 바꾸지 않는다** (추가만)
- 첫 질문 때 룰북을 자동으로 준비한다 (`store.ready()`)

---

## 2. 현재 구성

```
질문 → 번역 ①② → 6갈래 검색 → 후보 3개 → 선택 → 검증 ─ 통과 → 근거 1개
                                                       └ 실패 → 재시도 1회 → 그래도 실패면 거절
```

| 단계 | 하는 일 | 설정 (`config.py`) |
|---|---|---|
| 번역 | ① 영어 검색 문장, ② 룰북 항목 이름 최대 3개 | |
| 검색 | 원문·번역①·번역② 임베딩 + 번역①② 키워드(BM25) + 번역② 제목 검색 → 가중 RRF | `SEARCH_WEIGHTS [1,1,1,0.5,0.5,1]` · `POOL_K 5` · `TOP_K 3` |
| 선택 | 후보 3개 중 번호 하나. 번역② 힌트와 장 이름을 같이 보여 줌 | `SELECT_HINT` · `SELECT_CHAPTER` |
| 검증 | 제목이 번역①에 있으면 바로 통과 (끝 변화 허용), 아니면 예/아니오 | `MATCH_ENDING` |
| 재시도 | 모두 떨어지면 가상 근거 글(HyDE)로 다시 검색, 이미 본 규칙 제외 | `MAX_RETRY 1` |

| 항목 | 값 |
|---|---|
| 생성 모델 | 팀 기본 **로컬 qwen3.5:9b** (`LLM = "ollama"`) · 내 노트북은 **Gemini 3.1 Flash-Lite** (`rb.LLM = "gemini"`) |
| 임베딩 | embeddinggemma (로컬 Ollama, `common/config.py`) |
| 청크 | `rules.jsonl` 2,204개 (데이터 v1.2: 표를 비전 모델로 읽기, 합자 고치기, 표 제자리 찾기) |
| 리랭커 | 없음 (기각 후 코드 삭제) |

**결과** (답 있는 질문 중 맞는 근거를 준 수)

| 질문 세트 | 기본 프로젝트 (v1.8) | 지금 · 로컬 9B | 지금 · Gemini |
|---|---|---|---|
| 개발셋 150 (답 있음 135) | 107 (79.3%) | 114 (84.4%) | **123 (91.1%)** |
| 테스트 120 (답 있음 100) | 75 | 74 | **88** |
| 질문당 시간 (테스트) | 1.74초 | 2.47초 | 3.98초 |

- 로컬 수치: 실험27·28·42·43 (L4, 동시 처리 1) · Gemini 수치: 실험41·45 (유료 등급)
- Gemini 테스트 세트: 다른 근거 10 · 잘못 거절 2 · 답 없는 질문 거절 18/20 · 한 번 재는 데 약 65원
- Gemini 시간에는 호출 사이 0.2초 간격과 네트워크 왕복이 들어 있다

---

## 3. 파일

| 파일 | 하는 일 |
|---|---|
| `config.py` | 설정값 (서버·모델 이름은 `common/config.py`) |
| `llm.py` | 임베딩·생성 호출 (Ollama / Gemini), 호출 수·토큰 세기 |
| `store.py` | 청크·임베딩·BM25 준비 (`ready()`) |
| `translate.py` · `search.py` · `bm25.py` · `titles.py` | 번역 ①②, 6갈래 검색과 RRF |
| `choose.py` · `verify.py` · `retry.py` | 선택 · 검증 · 재시도 |
| `graph.py` | LangGraph로 묶은 `evidence()` |
| `eval/record.py` · `eval/exam.py` | 개발셋 평가와 기록 · 테스트 세트 평가 |
| `study.ipynb` | 팀 코드에서 고친 것을 코드로 읽는 정리 노트 |
| `gemini_play.ipynb` | 팀 게임을 Gemini로 돌려 보는 개인 노트북 |

- 데이터(`rules.jsonl`, 질문 세트, 임베딩 캐시)는 데이터 저장소 `Min/` 폴더
- 실험은 개인 노트북 `lab.ipynb` (저장소에 안 올림)

---

## 4. 평가 방법

| 질문 세트 | 문항 | 쓰는 곳 |
|---|---|---|
| 개발셋 `golden_dev2.json` | 150 (답 있음 135 · 답 없음 15) | 오류를 보고 고치는 데 |
| 테스트 `golden_test.json` | 120 (답 있음 100 · 답 없음 20) | **점수 확인만**. 이걸 보고 설정을 고르지 않음 |

- **정답 근거**: 정답 규칙을 근거로 넘김 (가장 중요) · **다른 근거**: 틀린 규칙을 넘김 · **거절**: 답 있는 질문을 거절
- **답 없음 거절 / 통과**: 룰북에 없는 질문을 거절(맞음) / 통과(틀림)
- Hit@k: 정답이 검색 k등 안 · MRR: 정답 순위 역수 평균 · precision·recall은 근거를 낸 경우 기준
- 평가할 때마다 `record()`가 `rulerag_log.csv`에 한 줄 남긴다 (설정 전체·커밋 번호 자동)
- **같은 결과를 보려면 Ollama 동시 처리 1** (4이면 GPU 묶음 계산 때문에 ±2 흔들림). 서버를 다시 켜도 ±2는 흔들릴 수 있다

---

## 5. 걸어온 길

### 기본 프로젝트 (~11-28 · v1.0 ~ v1.8, 옛 개발셋 149문항)

| 실험 | 주제 | 정답 근거 |
|---|---|---|
| [A → B](archive/experiments.md#basic) | 한국어 그대로 검색 → 번역①으로 검색 | 64 → 78 |
| [B → E](archive/experiments.md#basic) | 세 검색을 RRF로 합치기 | 78 → 81 |
| [F → G](archive/experiments.md#basic) | 후보 5개 중 LLM이 번호 고르기 | 82 → 89 |
| [G → 1](archive/experiments.md#basic) | 모델 7B → 14B | 89 → 103 |
| [1 → 2](archive/experiments.md#basic) | 근거 검증 (아니오면 거절) | 103 → 91 |
| [5 → 6](archive/experiments.md#basic) | 긴 규칙 나누기 + 원본 전체로 검증 | 96 → 104 |
| [6 → 7](archive/experiments.md#basic) | 검증 실패 시 다음 후보도 검증 | 104 → 112 |
| [26 → 31](archive/experiments.md#basic) | 갈래당 후보 10 → 5 · 제목 검색 갈래 추가 | 108 → 115 |

최종: 9B 모델로 정답 근거 117 / 137 (85.4%), 질문당 1.40초

### 심화 프로젝트 (12-07 ~)

실험 번호는 `lab.ipynb` 실험 번호. 누르면 자세한 표로 간다.

| 날짜 | 실험 | 주제 | 판정 |
|---|---|---|---|
| 12-07 | [심화 2](archive/experiments.md#simhwa) | 표를 비전 모델로 읽기 (데이터 v1.2) | 채택 |
| 12-07 | [심화 3](archive/experiments.md#simhwa) | 재시도 1회 (HyDE) | 채택 |
| 12-07 | [심화 4](archive/experiments.md#simhwa) | 검증에서 번역① 빼기 | 기각 |
| 12-08 | [심화 5 · 7](archive/experiments.md#simhwa) | 선택 전에 생각 쓰기 (CoT) | 기각 |
| 12-08 | [심화 6](archive/experiments.md#simhwa) | 선택에 번역② 힌트 + 장 이름 | 채택 |
| 12-09 | [코드 분리](archive/experiments.md#after) | 노트북 → `rulebook/*.py` 모듈 | 정리 |
| 12-10 | [지표](archive/experiments.md#metric) | precision · recall · NDCG 추가 | 정리 |
| 12-10 | [실험2](archive/experiments.md#e2) | 틀린 몫 나누기 (검색 vs LLM) | 진단 |
| 12-10~11 | [실험3 · 4 · 6 · 8 · 10](archive/experiments.md#e3) | 리랭커 붙이기 (R0 ~ R3) | 보류 |
| 12-11 | [실험7](archive/experiments.md#e7) | LLM 오류 나누기, 선택 문장 손보기 | 기각 |
| 12-11 | [실험1](archive/experiments.md#ending) | 검증 바로 통과에 단어 끝 변화 허용 | 채택 |
| 12-11 | [실험11](archive/experiments.md#e11) | 테스트 세트 첫 측정 | 기록 |
| 12-11 | [실험12 · 13](archive/experiments.md#e12) | 큰 모델 qwen3:14b | 기각 |
| 12-11 | [GraphRAG](archive/experiments.md#graph) | GraphRAG 검토 | 기각 |
| 12-11 | [근거 2개](archive/experiments.md#two) | 근거 2개 넘기기 | 기각 |
| 12-11 | [실험16](archive/experiments.md#e16) | 장 추정 가산점 | 기각 |
| 12-11 | [실험17 ~ 19](archive/experiments.md#e17) | 임베딩 모델 5개 비교 | 채택 (embeddinggemma) |
| 12-11~14 | [실험20 ~ 23](archive/experiments.md#e20) | 리랭커 모델 4개 비교 | 기각 |
| 12-11 | [실험15](archive/experiments.md#e15) | 기본 vs 심화 비교 (심화3-2) | 기록 |
| 12-14 | [테스트 확장](archive/experiments.md#test120) | 테스트 세트 60 → 120문항 | 정리 |
| 12-14 | [실험26](archive/experiments.md#e26) | 흔들림 원인 (동시 처리) | 채택 (동시 처리 1) |
| 12-14 | [실험27](archive/experiments.md#e27) | 새 테스트 세트로 기본 vs 지금 | 기록 |
| 12-14 | [개발셋 보강](archive/experiments.md#dev150) | 개발셋 다시 만들기 (150문항) | 정리 |
| 12-14 | [실험28 · 29](archive/experiments.md#e28) | 새 개발셋 측정, 틀린 원인 나누기 | 기록 |
| 12-14 | [실험31 ~ 35](archive/experiments.md#e31) | 검증 문장 풀기 | 기각 |
| 12-14 | [실험36](archive/experiments.md#e36) | 번역 전에 제목 후보 보여 주기 | 기각 |
| 12-14 | [실험37](archive/experiments.md#e37) | 선택 방식 비교 | 유지 |
| 12-14 | [실험38](archive/experiments.md#e38) | 엉뚱한 청크에 붙은 표 떼어 내기 | 채택 |
| 12-14 | [실험39](archive/experiments.md#e39) | 호출 · 토큰 줄이기 (로컬) | 기각 |
| 12-14~15 | [실험40 · 41](archive/experiments.md#e40) | 상용 모델 Gemini 3.1 Flash-Lite | 채택 (노트북에서) |
| 12-15 | [실험42 ~ 44](archive/experiments.md#e42) | 후보 개수 1 · 2 · 3 · 5 · 7 | 채택 (3개) |
| 12-15 | [실험45](archive/experiments.md#e45) | 호출 줄이기 (Gemini) | 기각 |
| 12-15 | [실험46](archive/experiments.md#e46) | RRF 가중치 | 유지 |
| 12-16~17 | [결정 기록](DECISIONS.md) | 리랭커 코드 삭제 ([보관](archive/reranker.md)), 평가 코드 `eval/`로, 팀 기본 Ollama · Gemini는 노트북에서 | 정리 |

### 배운 것

- **개발셋에서 오른 점수가 처음 보는 질문으로 이어지지 않았다.** 개발셋 오류를 보며 고친 몫이 컸다. 그래서 테스트 세트는 점수 확인에만 쓴다
- **흔들림부터 잡아야 비교가 의미 있다.** ±2 차이는 설정 효과가 아니었다
- **검색 순위가 올라도 최종 답은 그대로일 수 있다** (리랭커). 병목은 고르기·검증이었다
- 가장 큰 개선은 프롬프트가 아니라 **번역을 잘하는 모델**이었다 (Gemini: 검색 1등 +17)

---

## 6. 남은 오류

| 종류 | 예 |
|---|---|
| 비슷한 규칙 고르기 | Sanctuary → Warding Bond, Rage → Persistent Rage, 상위·옆 항목 |
| 검증이 맞는 근거를 떨어뜨림 | 로컬 9B에서 가장 큼 (새 개발셋 틀린 23개 중 11개) |
| 한국어 이름 번역 오류 | 비히르 → Bilgher, 두꺼비 → Giant Eagle (로컬 9B) |
| 룰북 밖 질문 통과 | 2014년판 비교, 주사위 구입처 (Gemini 테스트 세트 2개) |

- 이 문항들에 맞춰 예외를 만들지 않는다 (개발셋 문항별 예외·용어표·하드코딩 금지)

---

## 7. 남은 할 일

- 새 질문 세트로 최종 1회 확인 (지금 테스트 세트는 임베딩을 고를 때 써서 점수가 좋게 나올 수 있음)
- RAG 실험이 끝나면 심화3-2 엑셀을 지금 구성 기준으로 한 번에 갱신
- 실험이 끝나면 `lab.ipynb` 준비 셀의 `config.NUM_PARALLEL = 1` · `= 4` 두 줄 삭제 (`common/config.py`는 4 그대로라 팀 영향 없음)
- Gemini API 키는 각자 발급, 실행할 때 입력창으로만 넣기 (코드·파일·채팅에 남기지 않음)
