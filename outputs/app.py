"""출력 — 배준호: 준비된 팀 자료와 출력 API로 게임 화면을 엽니다.

마지막 수정: 2026-12-09 11:30 (한국시간)

기본 화면은 저장·복원·진단·하강 방법 선택을 포함한 Gradio입니다.
import만으로 화면·모델·외부 터널을 실행하지 않습니다.
"""
import sys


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


def build_demo(*, context=None, prepare_rulebook=True, config_overrides=None,
               load_model=True):
    """Gradio 구성요소만 만듭니다. 실제 HTTP 실행은 launch에서 합니다."""
    context = context or prepare(prepare_rulebook=prepare_rulebook,
                                 config_overrides=config_overrides, load_model=load_model)
    if load_model:
        context.prepare_model()
    demo = context.import_runtime('game_ui').build_game_demo(context.build_api())
    demo.output_context = context
    return demo


def launch(*, context=None, prepare_rulebook=True, config_overrides=None, **options):
    """팀 준비 → 모델 확인 → Gradio 실행. Colab 기본값은 화면 내 표시입니다."""
    demo = build_demo(context=context, prepare_rulebook=prepare_rulebook,
                      config_overrides=config_overrides)
    context = demo.output_context
    settings = {
        'share': 'google.colab' in sys.modules,
        'inline': 'google.colab' in sys.modules,
        'height': 1100,
        'width': '100%',
        'show_error': True,
        'css': getattr(demo, 'trpg_layout_css', None),
        'allowed_paths': [str((context.runtime_path / 'assets').resolve())],
    }
    settings.update(options)
    demo.queue(default_concurrency_limit=1).launch(**settings)
    return demo
