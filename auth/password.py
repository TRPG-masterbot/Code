"""비밀번호: 형식 검사 · scrypt 해시 · 연속 실패 잠금."""
import hashlib
import hmac
import secrets
import threading
import time

LIMIT = 5                      # 이만큼 연속으로 틀리면
PAUSE = 600                    # 이 시간(초) 동안 그 아이디 로그인 잠금
FAILS = {}                     # 아이디 → [틀린 횟수, 잠금 끝 시각]
LOCK = threading.Lock()


def check(name, password):
    """아이디·비밀번호 형식 검사 → 앞뒤 공백을 뺀 아이디. 비밀번호는 비어 있지만 않으면 된다."""
    name = (name or "").strip()
    if not 2 <= len(name) <= 20:
        raise ValueError("아이디는 2~20자로 정해 주세요.")
    if not password or len(password) > 128:
        raise ValueError("비밀번호를 입력해 주세요.")
    return name


def salt():
    """새 소금값 (계정마다 다름)."""
    return secrets.token_bytes(16)


def digest(password, salt):
    """비밀번호 → scrypt 해시 (한 번에 수십 ms, 메모리 16MB)."""
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)


def same(password, salt, hashed):
    """비밀번호가 저장된 해시와 같은지. 계정이 없어도(hashed=None) 같은 시간이 걸리게 계산은 한다."""
    value = digest(password, salt)
    return hashed is not None and hmac.compare_digest(value, hashed)


def locked(name):
    """잠긴 아이디면 몇 분 뒤에 풀리는지 알려 주며 막습니다."""
    with LOCK:
        count, until = FAILS.get(name, (0, 0))
    if until > time.time():
        raise ValueError(f"너무 많이 틀렸어요. {int(until - time.time()) // 60 + 1}분 뒤에 다시 시도해 주세요.")


def fail(name):
    """틀린 횟수를 하나 올리고, LIMIT번째면 PAUSE초 동안 잠급니다."""
    with LOCK:
        count = FAILS.get(name, (0, 0))[0] + 1
        FAILS[name] = [count, time.time() + PAUSE if count >= LIMIT else 0]


def clear(name):
    """로그인에 성공하면 틀린 기록을 지웁니다."""
    with LOCK:
        FAILS.pop(name, None)
