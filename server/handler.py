"""HTTP 처리기: 요청을 Request로 바꿔 controller들에 차례로 묻고, 아무도 안 받으면 화면 파일을 보낸다.

  - controller는 handle(req) → Response 또는 None(내 경로 아님)만 구현하면 된다.
  - 도메인 오류 → 상태 코드 변환은 여기 한 곳에서 한다 (KeyError 404, ValueError 등 400, 그 밖 500).
"""
import json
import traceback
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from server.message import Request

LIMIT = 10_000_000 + 4096      # 요청 본문 최대 크기 (저장 파일 복원 10MB + 여유)
MIME = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
        ".svg": "image/svg+xml", ".png": "image/png", ".json": "application/json; charset=utf-8", ".ico": "image/x-icon",
        ".webp": "image/webp", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".mp4": "video/mp4", ".webm": "video/webm",
        ".mp3": "audio/mpeg", ".ogg": "audio/ogg", ".wav": "audio/wav"}
# 저장해 둬도 되는 파일(그림·영상·소리). 코드(html/js/css)는 포함하지 않는다.
MEDIA_SUFFIXES = {".svg", ".png", ".webp", ".jpg", ".jpeg", ".mp4", ".webm", ".mp3", ".ogg", ".wav", ".ico"}


def build(controllers, screen):
    """controller 목록과 화면 폴더로 Handler 클래스를 만든다."""
    root = Path(screen).resolve()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype="application/json; charset=utf-8", cookies=()):
            """응답 하나 보내기. body가 bytes가 아니면 JSON으로."""
            data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False, separators=(",", ":"), default=str).encode("utf-8")
            try:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                for line in cookies:
                    self.send_header("Set-Cookie", line)
                self.end_headers()
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                print("[연결 끊김] 응답을 보내기 전에 브라우저가 연결을 닫았습니다.", flush=True)

        def _request(self, method, url):
            """HTTP 요청 → Request. POST 본문은 JSON 객체여야 한다."""
            body, size = {}, 0
            if method == "POST":
                size = int(self.headers.get("Content-Length") or 0)
                if not 0 <= size <= LIMIT:
                    raise ValueError("요청이 너무 큽니다. 저장 파일은 최대 10 MB까지 지원합니다.")
                body = json.loads(self.rfile.read(size).decode("utf-8-sig") or "{}")
                if not isinstance(body, dict):
                    raise ValueError("요청 내용을 확인하세요.")
            return Request(method, url.path, parse_qs(url.query), self.headers, body, size)

        def _dispatch(self, method):
            """controller에 차례로 묻고, 아무도 안 받으면 화면 파일(GET) 또는 404."""
            url = urlparse(self.path)
            try:
                req = self._request(method, url)
                for controller in controllers:
                    res = controller.handle(req)
                    if res is not None:
                        return self._send(res.code, res.body, cookies=res.cookies)
            except KeyError as err:
                return self._send(404, {"error": str(err)})
            except (ValueError, RuntimeError, TypeError) as err:
                return self._send(400, {"error": str(err)})
            except RecursionError:
                return self._send(400, {"error": "저장 파일의 중첩 구조가 너무 깊습니다."})
            except Exception:
                traceback.print_exc()
                return self._send(500, {"error": "서버에서 문제가 생겼어요. 잠시 뒤 다시 시도해 주세요."})
            if method != "GET":
                return self._send(404, {"error": "not found"})
            path = (root / url.path.lstrip("/")).resolve() if url.path != "/" else root / "index.html"
            if not path.is_relative_to(root) or not path.is_file():
                return self._send(404, {"error": "not found"})
            return self._send_file(path)

        def do_GET(self):
            self._dispatch("GET")

        def do_POST(self):
            self._dispatch("POST")

        def _send_file(self, path):
            """화면 파일 전송. 영상·그림·소리는 브라우저가 저장해 두고 구간 요청(Range)도 받는다.
            (전부 no-store에 통째로만 보내면 메인 영상이 반복될 때마다 다시 받느라 터널 위에서 멈춘다.)
            html·js·css는 고친 내용이 바로 보이도록 예전처럼 저장하지 않는다."""
            data = path.read_bytes()
            total = len(data)
            ctype = MIME.get(path.suffix, "application/octet-stream")
            media = path.suffix.lower() in MEDIA_SUFFIXES
            code, start, end = 200, 0, total - 1
            rng = self.headers.get("Range", "")
            if media and rng.startswith("bytes=") and "," not in rng:
                a, _, b = rng[6:].partition("-")
                try:
                    if a == "":                                   # bytes=-N : 끝에서 N바이트
                        start, end = max(total - int(b), 0), total - 1
                    else:
                        start, end = int(a), (int(b) if b else total - 1)
                    end = min(end, total - 1)
                    if start > end or start >= total:
                        raise ValueError
                    code = 206
                except ValueError:
                    try:
                        self.send_response(416)
                        self.send_header("Content-Range", f"bytes */{total}")
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                    except (BrokenPipeError, ConnectionResetError):
                        pass
                    return
            body = data[start:end + 1]
            try:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "public, max-age=3600" if media else "no-store")
                if media:
                    self.send_header("Accept-Ranges", "bytes")
                if code == 206:
                    self.send_header("Content-Range", f"bytes {start}-{end}/{total}")
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass                                              # 영상 재생 중 브라우저가 구간 요청을 끊는 건 흔한 일이다

    return Handler
