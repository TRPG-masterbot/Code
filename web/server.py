"""웹 화면(web/)을 팀 게임 진행(gameplay.PlaySessions)에 붙이는 서버. 표준 라이브러리만 쓴다.

  - 판정·이동·대화·추천은 모두 팀 gameplay.PlaySession이 한다. 여기서는 부르고 결과를 JSON으로 바꿀 뿐이다.
  - 화면 파일(index.html, app.js …)은 이 파일과 같은 web/ 폴더에 있다.

main.ipynb에서 쓰는 법:
    from web import server
    server.launch()                 # 팀 출력 준비(app.prepare)를 이미 했으면 server.launch(output_context)
"""

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer  # noqa: F401  (노트북 셀이 같이 쓴다)
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from database import db
from web.service import MAX_SAVE_BYTES, BaeWeb  # noqa: F401  (docker/run.py·노트북이 server.BaeWeb으로 부른다)

WEB = Path(__file__).resolve().parent          # 화면 파일이 든 폴더 (이 파일과 같은 web/)
REACT = WEB.parent / "react" / "out"            # React로 옮긴 화면의 빌드 결과 (있으면 이쪽을 보여 준다)
MIME = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
        ".svg": "image/svg+xml", ".png": "image/png", ".json": "application/json; charset=utf-8", ".ico": "image/x-icon",
        ".webp": "image/webp", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".mp4": "video/mp4", ".webm": "video/webm",
        ".mp3": "audio/mpeg", ".ogg": "audio/ogg", ".wav": "audio/wav"}
# 저장해 둬도 되는 파일(그림·영상·소리). 코드(html/js/css)는 포함하지 않는다.
MEDIA_SUFFIXES = {".svg", ".png", ".webp", ".jpg", ".jpeg", ".mp4", ".webm", ".mp3", ".ogg", ".wav", ".ico"}


def make_handler(web, web_dir=None):
    root = Path(web_dir or WEB).resolve()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype="application/json; charset=utf-8"):
            data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            try:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                print("[연결 끊김] 응답을 보내기 전에 브라우저가 연결을 닫았습니다.", flush=True)

        def do_GET(self):
            url = urlparse(self.path)
            try:
                if url.path == "/api/meta":
                    return self._send(200, web.meta())
                if url.path == "/api/state":
                    return self._send(200, web.state(parse_qs(url.query).get("sid", [""])[0]))
                if url.path == "/api/diagnostics":
                    return self._send(200, web.diagnostics(parse_qs(url.query).get("sid", [""])[0]))
                if url.path == "/api/transcript":
                    return self._send(200, web.transcript(parse_qs(url.query).get("sid", [""])[0]))
                if url.path == "/api/save":
                    return self._send(200, web.save(parse_qs(url.query).get("sid", [""])[0]))
            except KeyError as err:
                return self._send(404, {"error": str(err)})
            except (ValueError, RuntimeError, TypeError) as err:
                return self._send(400, {"error": str(err)})
            except RecursionError:
                return self._send(400, {"error": "저장 파일의 중첩 구조가 너무 깊습니다."})
            path = (root / url.path.lstrip("/")).resolve() if url.path != "/" else root / "index.html"
            if not str(path).startswith(str(root)) or not path.is_file():
                return self._send(404, {"error": "not found"})
            return self._send_file(path)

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

        def do_POST(self):
            url = urlparse(self.path)
            try:
                length = int(self.headers.get("Content-Length") or 0)
                if length < 0 or (url.path == "/api/restore" and length > MAX_SAVE_BYTES + 4096):
                    raise ValueError("저장 파일이 너무 큽니다. 지원하는 최대 크기는 10 MB입니다.")
                body = json.loads(self.rfile.read(length).decode("utf-8-sig") or "{}")
                if not isinstance(body, dict):
                    raise ValueError("요청 내용을 확인하세요.")
                route = {"/api/new": web.new, "/api/choose": web.choose, "/api/restart": web.restart,
                         "/api/free": web.free, "/api/suggest": web.suggest, "/api/talk": web.talk,
                         "/api/developer": web.developer, "/api/retry": web.retry,
                         "/api/restore": web.restore,
                         "/api/dev/info": web.dev_info, "/api/dev/save": web.dev_save,
                         "/api/dev/restore": web.dev_restore, "/api/dev/talk": web.dev_talk,
                         "/api/dev/battle": web.dev_battle, "/api/dev/engine": web.dev_engine,
                         "/api/dev/endings": web.dev_endings, "/api/dev/grant": web.dev_grant, "/api/dev/go": web.dev_go,
                         "/api/dev/chapter": web.dev_chapter}.get(url.path)
                if not route:
                    return self._send(404, {"error": "not found"})
                return self._send(200, route(body))
            except KeyError as err:
                return self._send(404, {"error": str(err)})
            except (ValueError, RuntimeError, TypeError) as err:
                return self._send(400, {"error": str(err)})
            except RecursionError:
                return self._send(400, {"error": "저장 파일의 중첩 구조가 너무 깊습니다."})

    return Handler


# ---------------------------------------------------------------- 실행 (main.ipynb에서 부르는 함수)
_server = None


def _open_tunnel(port):
    """Colab에서 밖에서도 열리는 주소를 만든다 (cloudflared, 가입·토큰 필요 없음)."""
    import os, re, subprocess, time
    if not os.path.exists("/content/cloudflared"):
        subprocess.run("wget -q https://github.com/cloudflare/cloudflared/releases/latest/download/"
                       "cloudflared-linux-amd64 -O /content/cloudflared && chmod +x /content/cloudflared",
                       shell=True, check=True)
    subprocess.run("pkill -f 'cloudflared tunnel' || true", shell=True)      # 이전 터널이 있으면 끈다
    time.sleep(1)
    subprocess.Popen(f"/content/cloudflared tunnel --url http://localhost:{port} > /content/tunnel.log 2>&1", shell=True)
    for _ in range(40):
        time.sleep(2)
        found = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", open("/content/tunnel.log").read())
        if found:
            return found.group(0)
    return None


def _screen():
    """보여 줄 화면 폴더: React 빌드(react/out/index.html)가 있으면 그것, 없으면 기존 web/."""
    return REACT if (REACT / "index.html").is_file() else WEB


def launch(context=None, port=8000, tunnel=True, web_dir=None):
    """팀 출력 준비 → 게임 진행 객체 → 웹 서버 켜기. 주소를 돌려준다.
    web_dir: 보여 줄 화면 폴더. 비우면 react/out(빌드돼 있을 때), 없으면 기존 web/."""

    if db.is_configured():
        db.init_db()        # 입력 문장 저장 DB 초기화
        print("[DB] Neon 데이터베이스 초기화 완료")
    else:
        print("[DB] 연결 주소 없음 - DB 저장 기능 비활성화")

    global _server
    from outputs import app
    sessions = (app.create_sessions(context=context, load_model=False) if context is not None
                else app.create_sessions())
    web = BaeWeb(sessions)
    if _server is not None:                                 # 이전에 켠 서버가 있으면 끈다
        _server.shutdown()
        _server.server_close()
    ThreadingHTTPServer.allow_reuse_address = True
    _server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(web, web_dir or _screen()))
    threading.Thread(target=_server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{port}"
    if tunnel and "google.colab" in sys.modules:
        url = _open_tunnel(port) or url
        print("※ 주소를 아는 사람은 누구나 이 Colab의 모델을 씁니다. 팀 안에서만 공유하세요.")
    print("게임 주소:", url)
    return url
