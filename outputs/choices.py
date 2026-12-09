"""출력 — 배준호: 현재 대화에 이어질 질문·행동을 추천합니다.

마지막 수정: 2026-12-09 11:20 (한국시간)
_core/recommendations.py는 제공된 행동 ID로 추천을 검사합니다.
클릭·직접 입력의 실행 직전 검사는 _runtime/gameplay.py가 다시 담당합니다.
"""
from ._context import get_context


def generate_followup_question(payload, reply, history=None, cancel_event=None):
    """현재 가능한 행동과 최근 대화에서 후속 선택지를 만듭니다."""
    ctx = get_context()
    ctx.prepare_model()
    return ctx.namespace["generate_followup_question"](
        payload, reply, history=history, cancel_event=cancel_event)
