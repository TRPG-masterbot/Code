# 모델 없이 화면 돌려 보기: 게임 엔진은 진짜(Code 폴더), 글 쓰는 모델만 가짜로 바꿔 server/launch.py의 서버를 켠다.
# 실행:  python fake_server.py                 → http://127.0.0.1:8000 (react/out 빌드 화면)
#        python fake_server.py --repo ..\Code  (Code 폴더 위치가 다를 때)
# 고치면서 보기: 이 서버를 켜 둔 채 다른 창에서 npm run dev → http://localhost:5173 (/api는 8000번으로 넘어감)
import argparse
import sys
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEXT = "(가짜 모델 서술 — 모델 없이 화면만 확인하는 중)"


# 모델이 하던 일을 흉내 내는 가짜 함수 묶음 (서술은 늘 같은 한 줄)
def fake():
    blocks = [{"kind": "narration", "speaker_id": None, "speaker": "", "text": TEXT}]
    return {
        "MODEL_NAME": "fake",
        "generate_answer": lambda messages, **k: "{}",
        "create_memory_session": lambda: "m",
        "close_memory_session": lambda session: None,      # 다시 시작할 때 이전 게임을 닫는다
        "generate_action_result": lambda prompt: {"text": TEXT, "blocks": blocks, "stage_metrics": []},
        "get_handoff": lambda *a, **k: {},
    }


# Code 폴더 찾기: 저장소 안의 react/이면 바로 위 폴더, 바탕화면에 따로 둔 react/이면 옆의 Code 폴더
def home():
    if (HERE.parent / "server" / "launch.py").is_file():
        return HERE.parent
    return HERE.parent / "Code"


# Code 폴더의 게임 엔진·서버를 불러와 서버를 켠다
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", default=str(home()), help="팀 저장소(Code) 폴더")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    if not (repo / "server" / "launch.py").is_file():
        sys.exit(f"Code 폴더를 찾지 못했어요: {repo}  (--repo로 위치를 알려 주세요)")
    sys.path.insert(0, str(repo))
    sys.path.insert(0, str(repo / "play" / "_runtime"))
    sys.modules.setdefault("play", types.ModuleType("play"))   # 진짜 출력 준비(모델 불러오기)는 건너뛴다

    from http.server import ThreadingHTTPServer

    from gameplay import PlaySessions
    from server import launch

    screen = HERE / "out"
    if not (screen / "index.html").is_file():
        sys.exit("react/out이 없어요. 먼저 npm run build를 실행하세요.")
    httpd = ThreadingHTTPServer(("127.0.0.1", args.port), launch.handler(PlaySessions(fake()), screen))
    print(f"가짜 모델 서버: http://127.0.0.1:{args.port}  (게임 엔진: {repo})  — 끄려면 Ctrl+C", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("서버를 껐어요.")


if __name__ == "__main__":
    main()
