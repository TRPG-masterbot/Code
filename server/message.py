"""controller와 HTTP 서버가 주고받는 요청·응답 모양 (controller는 BaseHTTPRequestHandler를 모른다)."""
from dataclasses import dataclass, field
from http.cookies import SimpleCookie


@dataclass
class Request:
    method: str                 # "GET" | "POST"
    path: str                   # 쿼리를 뺀 경로 (/api/state)
    query: dict                 # parse_qs 결과
    headers: object             # 요청 헤더 (email.message.Message)
    body: dict                  # POST JSON 본문 (GET은 {})
    size: int                   # 본문 바이트 수

    def arg(self, name):
        """쿼리 값 하나 (없으면 "")."""
        return (self.query.get(name) or [""])[0]

    def cookie(self, name):
        """요청 쿠키 하나 (없으면 None)."""
        jar = SimpleCookie(self.headers.get("Cookie") or "")
        return jar[name].value if name in jar else None

    @property
    def secure(self):
        """https 프록시(터널·로드밸런서) 뒤에서 들어온 요청인지."""
        return self.headers.get("X-Forwarded-Proto") == "https"


@dataclass
class Response:
    code: int
    body: object                                  # JSON으로 보낼 값
    cookies: list = field(default_factory=list)   # Set-Cookie 줄들
