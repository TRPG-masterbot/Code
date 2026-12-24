# 실행 가능한 행동 추천
# 현재 가능한 행동을 기준으로 다음 선택지를 추천합니다.
# 출력 — 배준호 · 마지막 수정: 2026-12-09 11:59 (한국시간)
from ._context import get_context


def generate_followup_question(payload, reply, history=None, cancel_event=None):
    """현재 가능한 행동과 최근 대화에서 후속 선택지를 만듭니다."""
    ctx = get_context()
    ctx.prepare_model()
    return ctx.namespace["generate_followup_question"](
        payload, reply, history=history, cancel_event=cancel_event)
