# 팀 공통 설정: 실행 환경마다 달라지는 값 (서버 주소·모델·키·저장 경로·기능 스위치)을 한곳에 모은다
# - 각 도메인의 튜닝 값(룰북 검색 비중, 출력 길이 등)은 그 도메인의 config.py에 둔다 (실험 근거와 같이 보려고)
# - 환경 변수가 있으면 그 값을 쓴다 (Docker는 .env·Dockerfile ENV로, Colab은 노트북에서 config.X = ... 로 바꿈)
# - 노트북에서 바꿀 때는 config.GEN_MODEL = "..." 처럼 바꾸기 (from ... import * 로 가져오면 바꿔도 반영 안 됨)
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent          # Code 폴더

# .env는 Code 폴더 또는 Colab의 /content 중 먼저 있는 것 하나만 읽는다 (python-dotenv가 없으면 건너뜀)
try:
    from dotenv import load_dotenv
    for env in (ROOT / ".env", Path("/content/.env")):
        if env.is_file():
            load_dotenv(env, interpolate=False)
            break
except ImportError:
    pass

# ── 모델 서버 ──
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")   # Ollama 서버 주소 (compose에서는 http://ollama:11434)
EMBED_MODEL = "embeddinggemma"           # 임베딩 모델 (글 → 숫자 벡터). 지금은 룰북만 씀 (12-11 bge-m3 → embeddinggemma, 룰북 실험17~19)
GEN_MODEL = "qwen3.5:9b"                  # 로컬 생성 모델 (LLM = "ollama"일 때 룰북·출력 공통)
NUM_PARALLEL = 4                          # 모델 하나가 동시에 처리할 요청 수 (L4 기준)

# ── 생성 모델 고르기 (룰북 번역·선택·검증과 출력 NPC 대사가 같이 따름) ──
LLM = os.environ.get("LLM", "ollama")    # "ollama"(GEN_MODEL, 키 없이 무료, 팀 기본) 또는 "gemini"(상용, GEMINI_API_KEY 필요)
GEMINI_MODEL = "gemini-3.1-flash-lite"    # AI Studio 모델 이름 (버전 박힌 이름: -latest 별칭은 가리키는 모델이 바뀜, 룰북 실험40~41)
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"   # OpenAI 호환 주소
GEMINI_KEY = "GEMINI_API_KEY"             # API 키를 담는 환경 변수 이름 (키 값은 파일·코드에 남기지 않음)

# ── 데이터·저장 ──
DATA = "https://raw.githubusercontent.com/TRPG-masterbot/data/main"   # 데이터 저장소 (사람별 폴더: Min/ …)
LOCAL = os.environ.get("LOCAL", "/content")   # 받은 파일·임베딩·기록을 둘 곳 (Colab 런타임, Docker는 /data 볼륨)
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()   # Postgres 주소. 비면 입력 기록·로그인이 꺼짐

# ── 로그인 ──
AUTH_SECRET = os.environ.get("AUTH_SECRET", "")   # 액세스 토큰 서명 키. 비면 켤 때마다 새로 만듦 (재시작하면 리프레시로 다시 받음)
