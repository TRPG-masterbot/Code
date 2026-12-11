# 룰북 RAG 설정값 (서버·모델은 common/config.py)
# 노트북에서 바꿀 때: from rulebook import config → config.MAX_RETRY = 0

FOLDER = "Min"                                # 데이터 저장소 안 내 폴더
CHUNK_NAME = "rules"                          # 청크 파일: "rules_new" (v1.1, 표 글자 기반) / "rules" (v1.2, 표 비전)
TABLE_NAME = "rules.jsonl"                    # 표 질문을 가를 때 쓰는 청크 파일 (meta에 table이 있는 v1.2)
DEV_NAME = "golden_dev2.json"                 # 개발 질문 세트 149문항
TEST_NAME = "golden_test.json"                # 테스트 질문 세트 60문항 (합성, 한 번만 재는 용도 → exam.py)
LOG_NAME = "rulerag_log.csv"                  # 실험 기록 (평가할 때마다 한 줄)

# ── 검색 ──
TOP_K = 5                                 # 최종으로 가져올 청크 수
POOL_K = 5                                # 검색 하나당 후보 수 (합치기 전)
SEARCH_WEIGHTS = [1, 1, 1, 0.5, 0.5, 1]   # 검색 비중: 임베딩 3개, 키워드 2개, 제목 1개
RRF_C = 60                                # RRF 점수 = 비중 / (RRF_C + 순위)
NUM_CTX = 8192                            # 문맥 길이
BATCH = 32                                # 임베딩 한 번에 보낼 글 수

# ── 근거 고르기 ──
GEN_SEED = 42                             # 같은 질문 → 같은 결과
SELECT_MODEL = None                       # 근거 선택·검증 모델 (None이면 common의 GEN_MODEL, 번역은 항상 GEN_MODEL)
SELECT_CHARS = 300                        # 근거 고를 때 후보마다 보여 줄 글자 수
RULE_CHARS = 4000                         # 원본 전체로 검증할 때 보여 줄 글자 수
SELECT_HINT = True                        # 근거 고를 때 번역②(질문만 보고 추정한 룰북 항목)를 함께 보여 주기
SELECT_CHAPTER = True                     # 후보 제목 옆에 장 이름 붙이기 (Spells, Magic Items, Rules Glossary …)

# ── 재시도 (검증에서 후보가 모두 떨어지면 다른 방식으로 다시 검색) ──
MAX_RETRY = 1                             # 재시도 횟수 상한 (0이면 재시도 안 함 = v1.8과 같음)
RETRY_POOL = 10                           # 재시도 검색에서 가져올 후보 수 (이미 본 규칙을 빼기 전)
RETRY_WEIGHTS = [1, 0.5]                  # 재시도 검색 비중: 임베딩 1, 키워드 0.5

# 리랭커
RERANK = True                             # 리랭커 7번째 갈래 켜기 (R1 채택: L4 기준 검색 Hit@1 100→103, MRR 0.806→0.833, 시간 +4.6%)
RERANK_MODEL = "BAAI/bge-reranker-v2-m3"  # 크로스 인코더 리랭커
RERANK_POOL = 20                          # 리랭커가 다시 매길 후보 수 (RRF 상위 20)
RERANK_WEIGHT = 1                         # 7번째 갈래 비중
