"""출력 — 배준호: 모델 준비·본문 생성·검사 결과를 연결합니다.

마지막 수정: 2026-12-09 11:20 (한국시간)
실제 본문 생성과 검사 구현은 _core/generation.py와 _runtime/output_helpers에
있습니다. 이 모듈을 import하는 것만으로 모델이나 서버를 실행하지 않습니다.
"""
from ._context import get_context


def load_output_model():
    """이미 설치된 팀 모델을 연결하고 실제 GPU 상태를 확인합니다."""
    return get_context().prepare_model()


def generate_from_handoff(value, history=None, npc_name=None, engine_result=None):
    """입력 파트의 JSON과 최근 대화를 바탕으로 답변을 생성합니다."""
    ctx = get_context()
    ctx.prepare_model()
    return ctx.namespace["generate_from_handoff"](
        value, history=history, npc_name=npc_name, engine_result=engine_result)


def generate_action_result(payload, *, handoff=None, engine_result=None):
    """게임이 확정한 행동 결과를 표현합니다. 새로운 행동 결과를 만들지 않습니다."""
    ctx = get_context()
    ctx.prepare_model()
    return ctx.namespace["generate_action_result"](payload, handoff=handoff, engine_result=engine_result)


def generate_answer(messages, **options):
    """분류·추천 등 기존 출력 내부의 짧은 모델 요청을 실행합니다."""
    ctx = get_context()
    ctx.prepare_model()
    return ctx.namespace["generate_answer"](messages, **options)


def diagnostics_metadata():
    """실제로 연결된 모델·출력 버전·GPU의 진단 정보를 가져옵니다."""
    return get_context().namespace["diagnostics_metadata"]()
