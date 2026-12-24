"""다른 도메인이 부르는 입구. 게임 세션 내부(PlaySession·엔진)는 내보내지 않고 필요한 값만 준다."""


class Provider:
    def __init__(self, service):
        """service: session.service.GameService."""
        self._service = service

    def export(self, sid):
        """게임 한 판의 저장 JSON (파일 저장과 같은 모양). 없는 세션이면 KeyError."""
        return self._service.save(sid)
