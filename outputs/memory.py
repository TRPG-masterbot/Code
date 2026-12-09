"""출력 — 배준호: 게임별·인물별 최근 대화를 관리합니다.

마지막 수정: 2026-12-09 11:20 (한국시간)
프롬프트와 문맥 구성의 실제 구현은 _core/conversation.py에 있습니다.
모든 함수는 같은 출력 컨텍스트의 기억을 사용하며 게임별 세션 ID로 분리합니다.
"""
from ._context import get_context


def create_memory_session():
    """새 게임의 대화 기록 ID를 만듭니다."""
    return get_context().namespace["create_memory_session"]()


def load_dialogue_history(session_id, npc):
    """해당 게임에서 현재 인물과 주고받은 대화를 가져옵니다."""
    return get_context().namespace["load_dialogue_history"](session_id, npc)


def save_dialogue_history(session_id, npc, history):
    """같은 게임·인물의 최근 대화만 갱신합니다."""
    return get_context().namespace["save_dialogue_history"](session_id, npc, history)


def close_memory_session(session_id):
    """끝난 게임의 기억을 정리합니다."""
    return get_context().namespace["close_memory_session"](session_id)


def build_context(payload):
    """최근 대화·팀 근거·확정 상태를 프롬프트용 문맥으로 모읍니다."""
    return get_context().namespace["build_context"](payload)


def build_messages(payload, history=None, npc_name=None, engine_result=None):
    """모델에 보낼 메시지와 사용한 출처 목록을 만듭니다."""
    return get_context().namespace["build_messages"](payload, history, npc_name, engine_result)
