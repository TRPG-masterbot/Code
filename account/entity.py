"""DB 행 모양. 비밀번호 해시 같은 내부 값이 들어 있어 화면에 그대로 내보내지 않는다 (응답은 dto.Profile)."""
from dataclasses import dataclass


@dataclass(frozen=True)
class User:
    id: int
    name: str
    salt: bytes
    hash: bytes


@dataclass(frozen=True)
class Token:
    """리프레시 토큰 한 줄 (원본 대신 해시로 찾는다)."""
    user: int                   # 계정 id
    family: str                 # 같은 로그인에서 회전으로 이어진 토큰 묶음
    alive: bool                 # 만료 전인지
    used: bool                  # 이미 회전에 쓰였는지
    recent: bool                # 쓰인 지 GRACE초 안인지 (탭 두 개 동시 갱신)
