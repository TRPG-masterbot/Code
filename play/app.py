# 웹 게임 실행 준비
# 팀 자료와 출력 기능을 준비하고 웹 게임 세션을 연결합니다.
# 출력 — 배준호 · 마지막 수정: 2026-12-18 09:58 (한국시간)
def prepare(*, prepare_rulebook=True, config_overrides=None, load_model=True):
    """실제 팀 모듈과 출력 API를 연결합니다. GPU 검사는 모델 준비 때 수행합니다."""
    from .connect import prepare_team
    context = prepare_team(prepare_rulebook=prepare_rulebook,
                           config_overrides=config_overrides)
    context.build_api()
    if load_model:
        context.prepare_model()
    return context


def create_sessions(*, context=None, prepare_rulebook=True, config_overrides=None,
                    load_model=True):
    """같은 출력 API를 사용하는 독립 게임 세션 관리자를 만듭니다."""
    context = context or prepare(prepare_rulebook=prepare_rulebook,
                                 config_overrides=config_overrides, load_model=load_model)
    if context is not None and load_model:
        context.prepare_model()
    api = context.build_api()
    gameplay = context.import_runtime('gameplay')
    return gameplay.PlaySessions(api)


def launch(*, context=None, prepare_rulebook=True, config_overrides=None,
           port=8000, tunnel=True):
    """팀 자료와 모델을 준비한 뒤 웹 게임을 열고 주소를 반환합니다."""
    context = context or prepare(prepare_rulebook=prepare_rulebook,
                                 config_overrides=config_overrides)
    context.prepare_model()
    from server import launch as server
    return server.run(context, port=port, share=tunnel)
