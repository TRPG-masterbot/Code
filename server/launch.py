"""앱 조립과 실행: 도메인을 서로 잇고(의존성 주입) HTTP 서버를 켠다.

main.ipynb (코랩):
    from server import launch
    launch.run()                    # 팀 출력 준비(play.app.prepare)를 이미 했으면 launch.run(output_context)
Docker는 docker/run.py가 prepare()·handler()를 직접 쓴다.
"""
import os
import re
import subprocess
import sys
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

from account import repository as accounts
from account.controller import Controller as AccountController
from common import db
from inputlog import repository as inputlogs
from server.handler import build
from session.controller import Controller as SessionController
from session.provider import Provider as SessionProvider
from session.service import GameService

ROOT = Path(__file__).resolve().parents[1]
REACT = ROOT / "react" / "out"                  # 화면: React 빌드 결과 (react/에서 npm run build)
_server = None                                  # 코랩에서 다시 실행하면 이전 서버를 끄기 위해 보관


def prepare():
    """DB 테이블 준비 (DATABASE_URL이 없으면 입력 기록·로그인이 꺼진 채로 실행)."""
    if not db.ready():
        print("[DB] DATABASE_URL 없음 - 입력 기록·로그인 꺼짐")
        return
    inputlogs.tables()
    accounts.tables()
    print("[DB] 입력 기록·계정 테이블 준비 완료")


def screen():
    """보여 줄 화면 폴더 (React 빌드). 빌드가 없으면 API만 동작하니 알려 준다."""
    if not (REACT / "index.html").is_file():
        print("[화면] react/out이 없어요. react/에서 npm run build를 먼저 실행하세요.", flush=True)
    return REACT


def handler(sessions, folder=None):
    """게임 진행 객체(PlaySessions) → 도메인을 이은 HTTP Handler 클래스."""
    service = GameService(sessions)
    controllers = [AccountController(SessionProvider(service)),   # /api/auth/*
                   SessionController(service)]                     # /api/* 게임
    return build(controllers, folder or screen())


def tunnel(port):
    """Colab에서 밖에서도 열리는 주소를 만든다 (cloudflared, 가입·토큰 필요 없음)."""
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


def run(context=None, port=8000, share=True, folder=None):
    """팀 출력 준비 → 게임 진행 객체 → 웹 서버 켜기 (코랩·로컬). 주소를 돌려준다."""
    global _server
    from play import app
    prepare()
    sessions = (app.create_sessions(context=context, load_model=False) if context is not None
                else app.create_sessions())
    if _server is not None:                                 # 이전에 켠 서버가 있으면 끈다
        _server.shutdown()
        _server.server_close()
    ThreadingHTTPServer.allow_reuse_address = True
    _server = ThreadingHTTPServer(("127.0.0.1", port), handler(sessions, folder))
    threading.Thread(target=_server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{port}"
    if share and "google.colab" in sys.modules:
        url = tunnel(port) or url
        print("※ 주소를 아는 사람은 누구나 이 Colab의 모델을 씁니다. 팀 안에서만 공유하세요.")
    print("게임 주소:", url)
    return url
