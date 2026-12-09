# 출력 — 배준호 · 마지막 수정: 2026-12-09 11:20 (한국시간)
# 기준 출력의 함수 본문을 같은 실행 컨텍스트에서 사용합니다.
# 직접 import하지 않고 outputs._context에서 한 번 구성합니다.

# O1. 공통 모델 설정을 출력에 연결하고 실행 제어 도구를 준비합니다.
# 실행 파일의 해시를 확인하고 공통 모델·문맥 길이 설정을 연결합니다.
import json
import hashlib
import re
import secrets
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
_SOURCE_SHA256 = None
OUTPUT_VERSION = "output-structural-fixes-20261207"
MODEL_NAME = GEN_MODEL
OLLAMA_BASE_URL = OLLAMA_URL
OLLAMA_KEEP_ALIVE = "30m"
OLLAMA_NUM_CTX = NUM_CTX
MAX_NEW_TOKENS = 384          # 한 번의 본문 생성 한도. 잘린 응답은 그대로 표시하지 않습니다.
MAX_INPUT_CHARACTERS = 24000  # 요청이 지나치게 커지면 오래된 대화부터 줄입니다.
HISTORY_MESSAGES = 12         # 현재 NPC와 나눈 최근 발언을 가져오는 최대 개수입니다.
SUGGESTION_COUNT = 2          # 생성 추천의 기본 개수. 실제 호출에서 조정할 수 있습니다.
DO_SAMPLE = False            # 임의 추출을 끄고 같은 설정의 답변 변동을 줄입니다.
TEMPERATURE, TOP_P, TOP_K = .7, .8, 20
output_model, input_namespace = None, None
_OUTPUT_RUNTIME_INFO = {"runtime_package": deepcopy(globals().get("BAE_RUNTIME_PREPARE_INFO", {}))}     # 실제 GPU·모델 연결 상태를 복사 기록에 함께 남깁니다.
generation_lock = threading.RLock()  # 동시에 여러 생성 요청이 GPU를 점유하지 않게 합니다.
_output_stream_sink = ContextVar("trpg_output_stream_sink", default=None)  # 현재 요청의 화면 콜백
_output_stream_cancel_events = ContextVar("trpg_output_stream_cancel_events", default=())

_bae_load_output_support("execution_control.py")
