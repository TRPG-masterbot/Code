# 룰북 RAG 설정값 (서버·모델은 common/config.py)
# 노트북에서 바꿀 때: from rulebook import config → config.MAX_RETRY = 0

FOLDER = "Min"                                # 데이터 저장소 안 내 폴더
CHUNK_NAME = "rules"                          # 청크 파일 rules.jsonl (데이터 v1.2: 표 비전 읽기 + 합자 수정)
TABLE_NAME = "rules.jsonl"                    # 평가에서 표 질문을 가를 때 읽는 파일 (meta의 table, 지금은 청크 파일과 같음)
DEV_NAME = "golden_dev2.json"                 # 개발 질문 세트 150문항 (답 있음 135 · 답 없음 15, 모두 한국어)
TEST_NAME = "golden_test.json"                # 테스트 질문 세트 120문항 (합성 · 답 있음 100 · 답 없음 20, 점수 확인용 → exam.py)
LOG_NAME = "rulerag_log.csv"                  # 실험 기록 (평가할 때마다 한 줄)

# ── 검색 ──
TOP_K = 3                                 # 최종으로 가져올 청크 수 (12-15 실험42·43: 5와 정답 근거 같고 다른 근거 −4 · 토큰 −26%)
POOL_K = 5                                # 검색 하나당 후보 수 (합치기 전)
SEARCH_WEIGHTS = [1, 1, 1, 0.5, 0.5, 1]   # 검색 비중: 임베딩 3개, 키워드 2개, 제목 1개
RRF_C = 60                                # RRF 점수 = 비중 / (RRF_C + 순위)
NUM_CTX = 8192                            # 문맥 길이

# ── 임베딩 (모델 이름은 common/config.py의 EMBED_MODEL. 실험할 땐 노트북에서 base.EMBED_MODEL만 바꿈, "/"가 있으면 허깅페이스 모델을 직접 불러옴) ──
# 머리말은 모델 카드에 적힌 형식 그대로. 모델을 바꾸면 같이 바꾸기 (bge-m3는 둘 다 "", e5는 "query: " / "passage: ")
QUERY_PREFIX = "task: search result | query: "    # 질문 쪽 머리말 (embeddinggemma)
DOC_PREFIX = "title: none | text: "               # 청크·제목 쪽 머리말 (embeddinggemma)
BATCH = 32                                # 임베딩 한 번에 보낼 글 수

# ── 생성 모델 (번역·선택·검증·재시도) ──
# 12-15 실험41: Gemini 3.1 Flash-Lite가 로컬 qwen3.5:9b보다 테스트 세트 정답 근거 +14 (74 → 88), 개발셋 한 번 약 70원
# 임베딩은 그대로 로컬 Ollama (embeddinggemma). 다른 파트(시나리오·출력)는 common/config.py의 GEN_MODEL 그대로
LLM = "ollama"                            # "ollama"(common/config.py의 GEN_MODEL, 키 없이 무료, 팀 기본) 또는 "gemini" (노트북에서 rb.LLM = "gemini")
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"   # OpenAI 호환 주소
GEMINI_MODEL = "gemini-3.1-flash-lite"    # AI Studio 모델 이름 (버전 박힌 이름: -latest 별칭은 가리키는 모델이 바뀜)
THINK = "minimal"                         # 생각 정도: 3 이후 모델은 끌 수 없어 최소로 (2.5 모델이면 "none")
OUT_MIN = 1024                            # 출력 상한 (생각 토큰도 이 안에서 써서, 짧은 답용 20이면 답이 비어 버림)
KEY_NAME = "GEMINI_API_KEY"               # API 키를 담는 환경 변수 이름 (없으면 store.ready()에서 한 번 물어봄, 파일·코드에 안 남김)

# ── 근거 고르기 ──
GEN_SEED = 42                             # 같은 질문 → 같은 결과
SELECT_CHARS = 300                        # 근거 고를 때 후보마다 보여 줄 글자 수
RULE_CHARS = 4000                         # 원본 전체로 검증할 때 보여 줄 글자 수
SELECT_HINT = True                        # 근거 고를 때 번역②(질문만 보고 추정한 룰북 항목)를 함께 보여 주기
SELECT_CHAPTER = True                     # 후보 제목 옆에 장 이름 붙이기 (Spells, Magic Items, Rules Glossary …)
MATCH_ENDING = True                       # 검증 제목 바로 통과에 단어 끝 변화 허용 (Surprise → surprised, 12-11 채택 · False면 기본 프로젝트와 같음)

# ── 재시도 (검증에서 후보가 모두 떨어지면 다른 방식으로 다시 검색) ──
MAX_RETRY = 1                             # 재시도 횟수 상한 (0이면 재시도 안 함 = v1.8과 같음)
RETRY_POOL = 10                           # 재시도 검색에서 가져올 후보 수 (이미 본 규칙을 빼기 전)
RETRY_WEIGHTS = [1, 0.5]                  # 재시도 검색 비중: 임베딩 1, 키워드 0.5

# 리랭커
RERANK = False                            # 리랭커 7번째 갈래 (12-11 끔: embeddinggemma와 함께면 bge 리랭커가 다른 근거를 늘리고, 끔·mxbai가 같은 수준이라 빠른 쪽, 실험20·21)
RERANK_MODEL = "BAAI/bge-reranker-v2-m3"  # 크로스 인코더 리랭커
RERANK_POOL = 20                          # 리랭커가 다시 매길 후보 수 (RRF 상위 20)
RERANK_WEIGHT = 1                         # 7번째 갈래 비중
RERANK_QUERY = "원문"                     # 리랭커에 넣을 질문: "원문"(사용자 질문) 또는 "번역1"(번역①, 청크와 같은 영어)
