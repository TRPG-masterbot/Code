"""Gemini(OpenAI 호환 주소)로 본문을 스트리밍하는 전송 계층입니다.

OllamaBackend와 같은 generate() 모양이라 출력 코드는 그대로 씁니다.
API 키는 환경 변수에서만 읽고, 없으면 준비 때 한 번 묻습니다 (화면·파일·주소에 남기지 않음).
"""

# 출력 Gemini 연결 — 민관기 (rulebook/llm.py의 Gemini 호출을 옮김) · 2026-12-17

import getpass
import json
import os
import threading
import time

import requests
from diagnostic_export import current_stage

URL = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"   # OpenAI 호환 주소
KEY = "GEMINI_API_KEY"              # API 키를 담는 환경 변수 이름 (룰북과 같은 키)
WAITS = [1, 2, 4, 8, 16]            # 429·5xx면 쉬었다가 다시 (초)
ROOM = 512                          # 생각 토큰 몫: Gemini 3은 생각을 끌 수 없어 출력 상한에 더해 줌


def login():                        # API 키 준비: 환경 변수에 없으면 한 번 물어봄 (main 스레드에서만)
    if os.environ.get(KEY):
        return
    if threading.current_thread() is not threading.main_thread():
        raise RuntimeError(f"Gemini API 키가 없어요: 준비 셀에서 먼저 입력하거나 환경 변수 {KEY}를 넣어 주세요")
    os.environ[KEY] = getpass.getpass("Gemini API 키: ")


def shape(form):                    # 출력 코드의 response_format → OpenAI 호환 형식
    if form == "json":
        return {"type": "json_object"}
    if isinstance(form, dict):
        return {"type": "json_schema", "json_schema": {"name": "response", "schema": form}}
    raise ValueError("구조화 출력에는 JSON 스키마 또는 json 형식이 필요합니다.")


class GeminiBackend:
    """Gemini 한 모델을 OllamaBackend 자리에 씁니다."""

    def __init__(self, model, *, think="minimal", num_ctx=8192, timeout=120):
        self.model = str(model).strip()
        self.think = think
        self.num_ctx = int(num_ctx)            # 출력 코드의 길이 검사용 (Gemini 문맥은 이보다 훨씬 큼)
        self.timeout = float(timeout)
        self.base_url = URL
        self.digest, self.details = None, {"backend": "gemini"}
        self.session = requests.Session()
        if not self.model:
            raise ValueError("Gemini 모델 이름을 확인하세요.")

    def prepare(self, pull=False):     # 키 확인 (내려받을 모델 없음)
        login()
        return self

    def warmup(self):                  # 짧은 호출 한 번으로 키·모델 이름 확인
        started = time.perf_counter()
        self.generate([{"role": "user", "content": "OK라고만 답해."}], max_new_tokens=8, sample=False)
        return {"seconds": round(time.perf_counter() - started, 3), "load_seconds": None}

    def post(self, body, check):       # 요청 한 번: 429·5xx면 쉬었다가 다시, 스키마 거절(400)이면 json 형식으로 한 번 더
        head = {"Authorization": f"Bearer {os.environ[KEY]}", "Accept": "text/event-stream"}
        for wait in [*WAITS, 0]:
            check()
            res = self.session.post(self.base_url, headers=head, json=body, stream=True,
                                    timeout=(10, self.timeout))
            if res.status_code == 400 and body.get("response_format", {}).get("type") == "json_schema":
                res.close()
                body = {**body, "response_format": {"type": "json_object"}}
                continue
            if res.status_code not in (429, 500, 502, 503) or wait == 0:
                break
            res.close()
            time.sleep(wait)
        if not res.ok:                          # 실패 이유 (키는 안 찍힘)
            text = res.text[:300]
            res.close()
            raise RuntimeError(f"Gemini 응답 오류 ({res.status_code}): {text}")
        return res

    def generate(self, messages, *, max_new_tokens, sample, thinking=False,
                 temperature=.7, top_p=.8, top_k=20, on_text=None, check_cancel=None,
                 response_format=None):
        """도착한 본문을 누적 전달하고 실제 토큰 수를 반환합니다 (OllamaBackend.generate와 같은 반환 모양)."""
        started = time.perf_counter()
        check = check_cancel or (lambda: None)
        check()
        login()
        body = {"model": self.model, "messages": messages, "stream": True,
                "stream_options": {"include_usage": True},
                "max_tokens": int(max_new_tokens) + ROOM,
                "temperature": float(temperature) if sample else 0,
                "reasoning_effort": self.think}
        if sample:
            body["top_p"] = float(top_p)
        if response_format is not None:
            body["response_format"] = shape(response_format)
        current_stage("generating", model=self.model, messages=messages,
                      wire_options={key: body[key] for key in body if key not in ("messages", "model")})
        res = self.post(body, check)
        text, usage, reason = "", {}, None
        try:
            for line in res.iter_lines(decode_unicode=False):
                check()
                if time.perf_counter() - started >= self.timeout:
                    raise TimeoutError("Gemini 응답 시간이 제한을 넘었습니다.")
                if not line.startswith(b"data:"):
                    continue
                data = line[5:].strip()
                if data == b"[DONE]":
                    break
                frame = json.loads(data)
                usage = frame.get("usage") or usage
                for choice in frame.get("choices") or []:
                    piece = (choice.get("delta") or {}).get("content") or ""
                    reason = choice.get("finish_reason") or reason
                    if piece:
                        text += piece
                        if on_text is not None:
                            on_text(text)
        finally:
            res.close()
        check()
        inp = usage.get("prompt_tokens")
        out = usage.get("completion_tokens")       # 답 토큰만 (생각 토큰 제외): 출력 코드가 상한과 비교함
        if not isinstance(inp, int) or not isinstance(out, int):
            raise RuntimeError("Gemini 완료 응답에 실제 토큰 사용량이 없습니다.")
        if reason == "length" or out >= int(max_new_tokens):
            reason = "length"
        seconds = round(time.perf_counter() - started, 3)
        return {"text": text.strip(), "input_tokens": inp, "output_tokens": out,
                "generation_limit": int(max_new_tokens), "seconds": seconds,
                "done_reason": reason or "stop", "model": self.model, "model_digest": None,
                "load_seconds": 0, "prompt_seconds": 0, "decode_seconds": seconds}
