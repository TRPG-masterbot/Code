"""로그인 HTTP: /api/auth/* 요청을 받아 auth.account를 부르고, 토큰을 쿠키로 주고받는다.

  - 기존 server.py는 고치지 않는다. make_handler가 만든 Handler를 wrap()으로 감싸 /api/auth/* 만 앞에서 받는다.
  - DATABASE_URL이 없으면 로그인 기능만 꺼진다.
  - 쿠키는 둘 다 HttpOnly · SameSite=Lax. 리프레시 쿠키는 /api/auth/ 요청에만 실려 간다.
"""
import json
from http.cookies import SimpleCookie
from urllib.parse import urlparse

from auth import account
from auth.tokens import ACCESS, LONG, REFRESH, SHORT, Expired, Retry, verify
from database import db

BODY = 8192                    # 로그인 요청 본문 최대 크기


def wrap(base, web):
    """기존 Handler를 감싸 /api/auth/* 요청만 여기서 처리합니다."""

    class Handler(base):
        def _cookie(self, name):
            """요청 쿠키 하나 꺼내기."""
            jar = SimpleCookie(self.headers.get("Cookie") or "")
            return jar[name].value if name in jar else None

        def _cookies(self, pair):
            """토큰 한 쌍 → Set-Cookie 두 줄. pair가 None이면 둘 다 지우기."""
            secure = "; Secure" if self.headers.get("X-Forwarded-Proto") == "https" else ""
            access, refresh = pair or ("", "")
            return [f"{ACCESS}={access}; Max-Age={SHORT if pair else 0}; Path=/; HttpOnly; SameSite=Lax{secure}",
                    f"{REFRESH}={refresh}; Max-Age={LONG if pair else 0}; Path=/api/auth/; HttpOnly; SameSite=Lax{secure}"]

        def _answer(self, code, body, pair=False):
            """JSON 응답. pair를 주면 토큰 쿠키도 같이 보냅니다 (None이면 쿠키 삭제)."""
            data = json.dumps(body, ensure_ascii=False, default=str).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            if pair is not False:
                for line in self._cookies(pair):
                    self.send_header("Set-Cookie", line)
            self.end_headers()
            self.wfile.write(data)

        def _uid(self):
            """액세스 토큰의 계정 id (없거나 만료면 401)."""
            uid = verify(self._cookie(ACCESS))
            if not uid:
                raise Expired("로그인이 만료됐어요.")
            return uid

        def _me(self):
            """지금 로그인 상태. 액세스가 만료됐어도 리프레시가 있으면 refresh: true로 갱신을 권한다."""
            if not db.is_configured():
                return {"enabled": False}
            uid = verify(self._cookie(ACCESS))
            if not uid:
                return {"enabled": True, "name": None, "saved_at": None, "refresh": bool(self._cookie(REFRESH))}
            return {"enabled": True, **account.profile(uid)}

        def _route(self, path, body):
            """경로 → (상태 코드, 응답 본문, 쿠키). 쿠키 False는 그대로 두기, None은 지우기."""
            if path == "/api/auth/signup":
                uid, pair = account.signup(body.get("name"), body.get("password"))
                return 200, account.profile(uid), pair
            if path == "/api/auth/login":
                uid, pair = account.login(body.get("name"), body.get("password"))
                return 200, account.profile(uid), pair
            if path == "/api/auth/refresh":
                uid, pair = account.rotate(self._cookie(REFRESH))
                return 200, account.profile(uid), pair
            if path == "/api/auth/logout":
                account.logout(self._cookie(REFRESH))
                return 200, {"name": None}, None
            if path == "/api/auth/save":
                return 200, {"saved_at": account.keep(self._uid(), web.save(body.get("sid") or ""))}, False
            if path == "/api/auth/load":
                return 200, {"data": account.load(self._uid())}, False
            return 404, {"error": "not found"}, False

        def do_GET(self):
            if urlparse(self.path).path == "/api/auth/me":
                try:
                    return self._answer(200, self._me())
                except Expired:
                    return self._answer(200, {"enabled": True, "name": None, "saved_at": None}, None)
                except Exception as err:            # DB 연결 실패 등: 로그인만 꺼진 것처럼 보여 준다
                    print("[로그인] 상태 확인 실패:", type(err).__name__, flush=True)
                    return self._answer(200, {"enabled": False})
            return super().do_GET()

        def do_POST(self):
            path = urlparse(self.path).path
            if not path.startswith("/api/auth/"):
                return super().do_POST()
            try:
                if not db.is_configured():
                    raise ValueError("로그인 기능이 꺼져 있어요 (DB 주소 없음).")
                length = int(self.headers.get("Content-Length") or 0)
                if not 0 <= length <= BODY:
                    raise ValueError("요청이 너무 큽니다.")
                body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
                return self._answer(*self._route(path, body))
            except Retry as err:
                return self._answer(409, {"error": str(err), "retry": True})
            except Expired as err:
                # 리프레시가 실패하면 남은 쿠키도 지운다 (액세스만 만료면 쿠키는 두고 화면이 갱신을 시도)
                return self._answer(401, {"error": str(err), "expired": True}, None if path == "/api/auth/refresh" else False)
            except KeyError as err:
                return self._answer(404, {"error": str(err)})
            except (ValueError, TypeError) as err:
                return self._answer(400, {"error": str(err)})
            except Exception as err:                # DB 오류: 내용(주소 등)은 화면에 내보내지 않는다
                print("[로그인] 처리 실패:", type(err).__name__, flush=True)
                return self._answer(500, {"error": "로그인 서버에 문제가 생겼어요. 잠시 뒤 다시 시도해 주세요."})

    return Handler
