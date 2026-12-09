"""출력 — 배준호: 팀 입력·룰북·시나리오 모듈을 출력에 연결합니다.

마지막 수정: 2026-12-09 11:30 (한국시간)

팀 함수 본문과 검색 결과는 그대로 사용합니다. 이미 준비된 모델·검색 인덱스는
재사용하고, 검색·모델 설치·Ollama 서버 시작을 import 시 실행하지 않습니다.
"""
from pathlib import Path
from threading import RLock

_prepare_lock = RLock()


def bind_team_backend(search_rag, handoff_builder, scenario_cards, can_search,
                      *, config_overrides=None):
    """이미 준비한 팀 함수를 연결합니다. 이 함수 자체는 모델을 부르지 않습니다."""
    from ._context import get_context
    context = get_context(config_overrides)
    context.bind(search_rag, handoff_builder, scenario_cards, can_search)
    return context


def prepare_team(*, prepare_rulebook=True, config_overrides=None):
    """Code 저장소의 실제 팀 모듈을 한 번 준비하고 연결한 Context를 돌려줍니다.

    common.config의 서버·저장 경로 설정은 이 함수를 부르기 전에 지정합니다.
    기존 main.ipynb의 예제 전역 이름(evidence 등)에 의존하지 않고 모듈의
    공개 함수를 직접 연결하므로, 출력 전용 실행 노트북에서도 사용할 수 있습니다.
    """
    from common import config as common_config
    from ._context import get_context

    settings = config_overrides or {}
    # 로컬 검사와 Colab 모두 같은 서버를 쓰도록 실제 공통 설정과 일치시킵니다.
    for name in ('GEN_MODEL', 'OLLAMA_URL'):
        if name in settings and settings[name] != getattr(common_config, name):
            raise ValueError(f'공통 설정과 출력 설정의 {name}이 다릅니다. common.config에서 먼저 맞춰 주세요.')
    Path(common_config.LOCAL).mkdir(parents=True, exist_ok=True)
    with _prepare_lock:
        from rulebook import graph, store as rule_store
        from scenario import store as scenario_store, search as scenario_search, rules
        from inputs import Vector, Search, Packet

        if prepare_rulebook:
            rule_store.ready()
        if (scenario_store.collection is None or scenario_store.model is None
                or not scenario_store.card_by_id or scenario_store.client is None):
            scenario_store.ready()
        if (getattr(Vector, 'intent_collection_v2', None) is None
                or getattr(Vector, 'INTENT_MATRIX_V2', None) is None
                or getattr(Vector, 'intent_model', None) is not scenario_store.model):
            Vector.initialize_intent_index(scenario_store.model, scenario_store.client)
        Search.initialize_rag(graph.evidence, scenario_search.search, scenario_store.card_by_id)
        context = get_context(config_overrides)
        context.bind(Search.search_rag, Packet.build_llm_handoff,
                     scenario_store.card_by_id, rules.can_search)
        context.team_bindings = {
            'rule_evidence': graph.evidence,
            'scenario_search': scenario_search.search,
            'search_rag': Search.search_rag,
            'handoff_builder': Packet.build_llm_handoff,
            'can_search': rules.can_search,
            'scenario_cards': scenario_store.card_by_id,
            'input_examples': len(Vector.intent_docs_v2),
        }
        return context


def get_handoff(player_input, state, npc_name='', history=None):
    """현재 질문·상태·대화 상대를 출력용 자료에 연결합니다."""
    from ._context import get_context
    return get_context().namespace['get_handoff'](player_input, state, npc_name, history)
