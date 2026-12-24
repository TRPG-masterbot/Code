"""계정 HTTP: /api/auth/* 요청을 service로 넘기고, 토큰을 쿠키로 주고받는다.

  - DATABASE_URL이 없으면 로그인 기능만 꺼진다 (me가 enabled: false).
  - 쿠키는 둘 다 HttpOnly · SameSite=Lax. 리프레시 쿠키는 /api/auth/ 요청에만 실려 간다.
  - 서버 저장은 session 도메인의 provider(export)로만 게임 저장 JSON을 받는다.
"""
from account import service
from account.dto import Credentials
from account.tokens import ACCESS, LONG, REFRESH, SHORT, Expired, Retry, verify
from common import db
from server.message import Response

PREFIX = "/api/auth/"
BODY = 8192                    # 로그인 요청 본문 최대 크기


def cookies(pair, secure):
    """토큰 한 쌍 → Set-Cookie 두 줄. pair가 None이면 둘 다 지우기."""
    flag = "; Secure" if secure else ""
    access, refresh = pair or ("", "")
    return [f"{ACCESS}={access}; Max-Age={SHORT if pair else 0}; Path=/; HttpOnly; SameSite=Lax{flag}",
            f"{REFRESH}={refresh}; Max-Age={LONG if pair else 0}; Path=/api/auth/; HttpOnly; SameSite=Lax{flag}"]


class Controller:
    def __init__(self, sessions):
        """sessions: session.provider.Provider (게임 저장 JSON을 꺼내는 입구)."""
        self.sessions = sessions

    def handle(self, req):
        """/api/auth/* 이면 Response, 아니면 None (다른 controller 차례)."""
        if not req.path.startswith(PREFIX):
            return None
        if req.method == "GET":
            return self.me(req) if req.path == PREFIX + "me" else None
        try:
            if not db.ready():
                raise ValueError("로그인 기능이 꺼져 있어요 (DB 주소 없음).")
            if req.size > BODY:
                raise ValueError("요청이 너무 큽니다.")
            return self.post(req)
        except Retry as err:
            return Response(409, {"error": str(err), "retry": True})
        except Expired as err:
            # 리프레시가 실패하면 남은 쿠키도 지운다 (액세스만 만료면 쿠키는 두고 화면이 갱신을 시도)
            clear = cookies(None, req.secure) if req.path == PREFIX + "refresh" else []
            return Response(401, {"error": str(err), "expired": True}, clear)
        except (KeyError, ValueError, TypeError):
            raise                                   # 404·400은 서버 공통 처리
        except Exception as err:                    # DB 오류: 내용(주소 등)은 화면에 내보내지 않는다
            print("[로그인] 처리 실패:", type(err).__name__, flush=True)
            return Response(500, {"error": "로그인 서버에 문제가 생겼어요. 잠시 뒤 다시 시도해 주세요."})

    def post(self, req):
        """POST 경로별 처리."""
        name = req.path[len(PREFIX):]
        if name in ("signup", "login"):
            act = service.signup if name == "signup" else service.login
            uid, pair = act(Credentials.parse(req.body))
            return Response(200, service.profile(uid).dump(), cookies(pair, req.secure))
        if name == "refresh":
            uid, pair = service.rotate(req.cookie(REFRESH))
            return Response(200, service.profile(uid).dump(), cookies(pair, req.secure))
        if name == "logout":
            service.logout(req.cookie(REFRESH))
            return Response(200, {"name": None}, cookies(None, req.secure))
        if name == "save":
            saved = service.keep(self.uid(req), self.sessions.export(req.body.get("sid") or ""))
            return Response(200, {"saved_at": saved.isoformat()})
        if name == "load":
            return Response(200, {"data": service.load(self.uid(req))})
        return Response(404, {"error": "not found"})

    def uid(self, req):
        """액세스 토큰의 계정 id (없거나 만료면 401)."""
        uid = verify(req.cookie(ACCESS))
        if not uid:
            raise Expired("로그인이 만료됐어요.")
        return uid

    def me(self, req):
        """지금 로그인 상태. 액세스가 만료됐어도 리프레시가 있으면 refresh: true로 갱신을 권한다."""
        if not db.ready():
            return Response(200, {"enabled": False})
        try:
            uid = verify(req.cookie(ACCESS))
            if not uid:
                return Response(200, {"enabled": True, "name": None, "saved_at": None, "refresh": bool(req.cookie(REFRESH))})
            return Response(200, {"enabled": True, **service.profile(uid).dump()})
        except Expired:
            return Response(200, {"enabled": True, "name": None, "saved_at": None}, cookies(None, req.secure))
        except Exception as err:                    # DB 연결 실패 등: 로그인만 꺼진 것처럼 보여 준다
            print("[로그인] 상태 확인 실패:", type(err).__name__, flush=True)
            return Response(200, {"enabled": False})
