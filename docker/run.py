# Docker 안에서 게임 서버 실행
# 환경변수로 Ollama 주소·저장 폴더를 받고, 모델을 받은 뒤 모든 주소(0.0.0.0)에서 웹 게임을 엽니다.
import os
import time
from http.server import ThreadingHTTPServer

import requests

from common import config

config.OLLAMA_URL = os.environ.get("OLLAMA_URL", config.OLLAMA_URL)   # compose에서는 http://ollama:11434
config.LOCAL = os.environ.get("LOCAL", "/data")                       # 받은 파일·임베딩을 둘 볼륨
PORT = int(os.environ.get("PORT", "8000"))
LLM = os.environ.get("LLM", "gemini")    # 생성 모델: "gemini"(GPU 없이, GEMINI_API_KEY 필요) 또는 "ollama"(GPU 서버의 qwen)


def wait(seconds=300):
    """Ollama 컨테이너가 켜질 때까지 기다립니다."""
    for _ in range(seconds):
        try:
            if requests.get(config.OLLAMA_URL, timeout=2).status_code == 200:
                print("Ollama 준비 완료:", config.OLLAMA_URL)
                return
        except requests.RequestException:
            pass
        time.sleep(1)
    raise RuntimeError("Ollama가 켜지지 않았습니다: " + config.OLLAMA_URL)


def pull(model):
    """볼륨에 없는 모델만 받습니다. 처음 한 번만 오래 걸립니다."""
    tags = requests.get(f"{config.OLLAMA_URL}/api/tags", timeout=10).json().get("models", [])
    names = [t["name"] for t in tags]
    if model in names or f"{model}:latest" in names:
        return
    print("모델 받는 중:", model)
    res = requests.post(f"{config.OLLAMA_URL}/api/pull", json={"model": model, "stream": False}, timeout=3600)
    res.raise_for_status()


def main():
    """모델 준비 → 팀 자료 준비 → 웹 서버를 앞에서 계속 실행합니다."""
    if LLM not in ("gemini", "ollama"):
        raise RuntimeError('LLM은 "gemini" 또는 "ollama"여야 합니다: ' + LLM)
    if LLM == "gemini" and not os.environ.get("GEMINI_API_KEY"):
        raise RuntimeError(".env에 GEMINI_API_KEY를 넣어 주세요 (컨테이너에서는 키를 물어볼 수 없음)")
    os.makedirs(config.LOCAL, exist_ok=True)
    wait()
    pull(config.EMBED_MODEL)                            # 룰북 임베딩은 어느 쪽이든 Ollama (CPU로 충분)
    if LLM == "ollama":
        pull(config.GEN_MODEL)                          # qwen은 GPU 서버에서만

    from database import db
    from outputs import app
    from rulebook import config as rb
    from web import server
    rb.LLM = LLM                                        # 룰북 번역·선택·검증 모델
    from web import accounts
    if db.is_configured():                              # 입력 기록·계정·저장 테이블 (server.launch를 안 거치므로 직접)
        db.init_db()
        accounts.tables()
    else:
        print("[DB] DATABASE_URL 없음 - 입력 기록·로그인 꺼짐")
    context = app.prepare(config_overrides={"LLM": LLM})   # 출력(NPC 대사) 모델
    sessions = app.create_sessions(context=context, load_model=False)
    web = server.BaeWeb(sessions)
    handler = accounts.wrap(server.make_handler(web, server.REACT), web)   # /api/auth/* 로그인·서버 저장
    httpd = ThreadingHTTPServer(("0.0.0.0", PORT), handler)
    print(f"게임 주소: http://localhost:{PORT}")
    httpd.serve_forever()


if __name__ == "__main__":
    main()
