# 팀 공통 설정값 (모든 파트가 같이 씀)
# 노트북에서 바꿀 때는 config.GEN_MODEL = "..." 처럼 바꾸기 (from ... import * 로 가져오면 바꿔도 반영 안 됨)

OLLAMA_URL = "http://localhost:11434"     # Ollama 서버 주소
EMBED_MODEL = "embeddinggemma"           # 임베딩 모델 (글 → 숫자 벡터). 지금은 룰북만 씀 (12-11 bge-m3 → embeddinggemma, 룰북 실험17~19)
GEN_MODEL = "qwen3.5:9b"                  # 생성 모델 (룰북 번역·선택·검증 + 시나리오 + 출력 공통)

DATA = "https://raw.githubusercontent.com/TRPG-masterbot/data/main"   # 데이터 저장소 (사람별 폴더: Min/ …)
LOCAL = "/content"                        # 받은 파일·임베딩·기록을 둘 곳 (Colab 런타임)

NUM_PARALLEL = 4                          # 모델 하나가 동시에 처리할 요청 수 (L4 기준)
