# 출력 — 배준호 · 마지막 수정: 2026-12-10 09:41 (한국시간)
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


# 출력 실행 보조 함수: 노트북과 같은 전역 공간에서 원본 본문을 실행합니다.
from diagnostic_export import current_stage

class OutputStreamCancelled(RuntimeError):
    """종료된 화면·추천 요청의 생성을 중단합니다."""


def _raise_if_cancelled(cancel_event, *, inherited_events=None):
    """이미 끝난 화면 요청이나 취소된 추천 작업은 생성 전에 중단합니다."""
    inherited = _output_stream_cancel_events.get() if inherited_events is None else inherited_events
    for event in (*inherited, cancel_event):
        if event is None:
            continue
        if not callable(getattr(event, "is_set", None)):
            raise TypeError("cancel_event에는 is_set()이 필요합니다.")
        if event.is_set():
            raise OutputStreamCancelled("생성이 취소되었습니다.")


@contextmanager
def _generation_slot(cancel_event=None):
    """생성 차례를 기다리는 동안에도 취소를 확인하고, 끝나면 잠금을 반납합니다."""
    acquired = False
    waiting = time.perf_counter()
    current_stage("model_wait", detail="출력 모델 사용 순서 대기")
    try:
        while not acquired:
            _raise_if_cancelled(cancel_event)
            acquired = generation_lock.acquire(timeout=.05)
        _raise_if_cancelled(cancel_event)
        current_stage("model_ready", detail="출력 모델 사용 순서 확보",
                      model_wait_seconds=time.perf_counter() - waiting)
        yield
    finally:
        if acquired:
            generation_lock.release()


@contextmanager
def output_stream(callback, cancel_event=None):
    """화면 콜백과 취소 신호를 요청에 연결하고, 종료 시 부모 연결을 복원합니다."""
    _raise_if_cancelled(cancel_event)
    inherited = _output_stream_cancel_events.get()
    events = (*inherited, cancel_event) if cancel_event is not None else inherited
    cancel_token = _output_stream_cancel_events.set(events)
    token = _output_stream_sink.set(callback)
    try:
        yield
    finally:
        _output_stream_sink.reset(token)
        _output_stream_cancel_events.reset(cancel_token)


def _emit_output_stream(event):
    """화면에 사본을 보내므로 표시 과정에서 원본 응답이 바뀌지 않습니다."""
    callback = _output_stream_sink.get()
    if callback is not None and callback(deepcopy(event)) is False:
        raise OutputStreamCancelled("화면 요청이 종료되었습니다.")

