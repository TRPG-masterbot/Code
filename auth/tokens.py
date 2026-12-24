"""토큰: 액세스 토큰(서명만 확인) 만들기·확인, 리프레시 토큰 원본·해시.

  액세스 토큰  15분. "계정id.만료시각.서명" (서버 비밀키 HMAC-SHA256), DB 조회 없음
  리프레시 토큰 1일. 무작위 문자열, DB에는 해시만 저장 (account.rotate가 회전)
"""
import hashlib
import hmac
import os
import secrets
import time

ACCESS = "trpg_access"         # 액세스 토큰 쿠키 이름
REFRESH = "trpg_refresh"       # 리프레시 토큰 쿠키 이름
SHORT = 15 * 60                # 액세스 토큰 유효 시간(초)
LONG = 24 * 60 * 60            # 리프레시 토큰 유효 시간(초). 갱신할 때마다 다시 이만큼
GRACE = 10                     # 탭 두 개가 동시에 갱신할 때 봐주는 시간(초)
# 액세스 토큰 서명 키. .env에 AUTH_SECRET이 없으면 켤 때마다 새로 만든다 (재시작하면 리프레시로 다시 받으면 됨)
SECRET = os.environ.get("AUTH_SECRET", "").encode() or secrets.token_bytes(32)


class Expired(Exception):
    """로그인이 없거나 만료됨 → 401 (화면이 리프레시를 시도하거나 로그인 창을 띄움)."""


class Retry(Exception):
    """다른 탭이 방금 갱신함 → 409. 쿠키는 건드리지 않는다 (그 탭이 받은 새 쿠키를 지우면 안 됨)."""


def sign(uid):
    """계정 id → 액세스 토큰."""
    body = f"{uid}.{int(time.time()) + SHORT}"
    return body + "." + hmac.new(SECRET, body.encode(), hashlib.sha256).hexdigest()


def verify(token):
    """액세스 토큰 확인 → 계정 id. 서명이 틀리거나 만료면 None."""
    try:
        uid, until, mark = (token or "").split(".")
        good = hmac.new(SECRET, f"{uid}.{until}".encode(), hashlib.sha256).hexdigest()
        if hmac.compare_digest(mark, good) and int(until) > time.time():
            return int(uid)
    except ValueError:
        pass
    return None


def fresh():
    """새 리프레시 토큰 원본."""
    return secrets.token_urlsafe(32)


def family():
    """새 로그인 묶음 이름 (같은 로그인에서 회전으로 이어진 토큰들이 공유)."""
    return secrets.token_hex(8)


def fingerprint(token):
    """토큰 원본 대신 DB에 넣을 해시."""
    return hashlib.sha256(token.encode()).hexdigest()
