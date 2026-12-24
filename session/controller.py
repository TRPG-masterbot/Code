"""게임 세션 HTTP: /api/* 경로를 GameService 함수로 잇는다 (오류 → 상태 코드는 서버 공통 처리)."""
from server.message import Response
from session.service import MAX_SAVE_BYTES


class Controller:
    def __init__(self, service):
        """service: session.service.GameService."""
        self.service = service
        s = service
        self.gets = {"/api/meta": lambda req: s.meta(),
                     "/api/state": lambda req: s.state(req.arg("sid")),
                     "/api/diagnostics": lambda req: s.diagnostics(req.arg("sid")),
                     "/api/transcript": lambda req: s.transcript(req.arg("sid")),
                     "/api/save": lambda req: s.save(req.arg("sid"))}
        self.posts = {"/api/new": s.new, "/api/choose": s.choose, "/api/restart": s.restart,
                      "/api/free": s.free, "/api/suggest": s.suggest, "/api/talk": s.talk,
                      "/api/developer": s.developer, "/api/retry": s.retry, "/api/restore": s.restore,
                      "/api/dev/info": s.dev_info, "/api/dev/save": s.dev_save,
                      "/api/dev/restore": s.dev_restore, "/api/dev/talk": s.dev_talk,
                      "/api/dev/battle": s.dev_battle, "/api/dev/engine": s.dev_engine,
                      "/api/dev/endings": s.dev_endings, "/api/dev/grant": s.dev_grant,
                      "/api/dev/go": s.dev_go, "/api/dev/chapter": s.dev_chapter}

    def handle(self, req):
        """게임 경로면 Response, 아니면 None."""
        if req.method == "GET":
            act = self.gets.get(req.path)
            return Response(200, act(req)) if act else None
        act = self.posts.get(req.path)
        if not act:
            return None
        if req.path == "/api/restore" and req.size > MAX_SAVE_BYTES + 4096:
            raise ValueError("저장 파일이 너무 큽니다. 지원하는 최대 크기는 10 MB입니다.")
        return Response(200, act(req.body))
