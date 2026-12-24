"""화면과 주고받는 모양. 요청은 여기서 형식을 검사하고, 응답에는 보낼 값만 담는다."""
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class Credentials:
    """가입·로그인 요청. 비밀번호 확인(오타 방지)은 화면에서만 한다."""
    name: str
    password: str

    @classmethod
    def parse(cls, body):
        """요청 JSON → Credentials. 아이디 2~20자, 비밀번호는 비어 있지만 않으면 된다."""
        name = str(body.get("name") or "").strip()
        password = body.get("password")
        if not 2 <= len(name) <= 20:
            raise ValueError("아이디는 2~20자로 정해 주세요.")
        if not isinstance(password, str) or not password or len(password) > 128:
            raise ValueError("비밀번호를 입력해 주세요.")
        return cls(name, password)


@dataclass(frozen=True)
class Profile:
    """화면에 보내는 계정 정보: 아이디와 마지막 서버 저장 시각뿐."""
    name: str
    saved: datetime | None

    def dump(self):
        """응답 JSON."""
        return {"name": self.name, "saved_at": self.saved.isoformat() if self.saved else None}
