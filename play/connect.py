# 입력·검색 자료 연결
# 입력·룰북·시나리오 검색 함수를 출력에 연결합니다.
# 출력 — 배준호 · 마지막 수정: 2026-12-14 14:23 (한국시간)
from pathlib import Path
from threading import RLock

_prepare_lock = RLock()


def _matrix_ready(value, rows):
    shape = getattr(value, 'shape', ())
    return len(shape) == 2 and shape[0] == rows and shape[1] > 0


def _collection_ready(collection, rows):
    return collection is not None and rows > 0 and collection.count() == rows


def _rulebook_ready(store):
    chunks = getattr(store, 'rulechunks', ())
    heads = getattr(store, 'heads', ())
    bm25 = getattr(store, 'bm25', None)
    parts = getattr(store, 'parts', None)
    if (not chunks or not heads or not _matrix_ready(getattr(store, 'emb', None), len(chunks))
            or not _matrix_ready(getattr(store, 'headvec', None), len(heads))
            or not callable(getattr(bm25, 'scores', None))
            or len(getattr(bm25, 'tf', ())) != len(chunks) or not isinstance(parts, dict)):
        return False
    for chunk in chunks:
        meta = chunk['meta']
        if ('part' in meta
                and parts.get((meta['title'], meta['page']), {}).get(meta['part']) != chunk):
            return False
    return _collection_ready(getattr(store, 'rulebase', None), len(chunks))


def _scenario_ready(store):
    chunks = getattr(store, 'chunks', ())
    return (getattr(store, 'model', None) is not None
            and getattr(store, 'client', None) is not None
            and bool(getattr(store, 'card_by_id', None))
            and _collection_ready(getattr(store, 'collection', None), len(chunks)))


def _intent_ready(vector, model):
    docs = getattr(vector, 'intent_docs_v2', ())
    return (getattr(vector, 'intent_model', None) is model and bool(docs)
            and len(getattr(vector, 'intent_ids_v2', ())) == len(docs)
            and len(getattr(vector, 'intent_metas_v2', ())) == len(docs)
            and _matrix_ready(getattr(vector, 'INTENT_MATRIX_V2', None), len(docs))
            and _collection_ready(getattr(vector, 'intent_collection_v2', None), len(docs)))


def _prepare_rulebook(store):
    try:
        # 팀의 공개 준비 함수가 현재 설정의 변경 여부를 먼저 판단합니다.
        # 인덱스 크기만 같아도 모델·청크 설정은 달라질 수 있습니다.
        store.ready()
        if not _rulebook_ready(store):
            # 중간 실패가 남긴 불완전한 인덱스만 팀 준비 잠금 안에서 다시 구성합니다.
            with store.LOADLOCK:
                if not _rulebook_ready(store):
                    store.load()
        if not _rulebook_ready(store):
            raise RuntimeError('룰북의 벡터·키워드·제목·분할 청크 인덱스가 완성되지 않았습니다.')
    except Exception as error:
        raise RuntimeError('룰북 검색 자료 준비에 실패했습니다. 원인을 해결한 뒤 같은 준비 셀을 다시 실행하세요.') from error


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
        from intent import vector, search as intent_search, packet

        if prepare_rulebook:
            _prepare_rulebook(rule_store)
        try:
            if not _scenario_ready(scenario_store):
                scenario_store.ready()
                if not _scenario_ready(scenario_store):
                    raise RuntimeError('시나리오 검색 청크 수와 컬렉션의 자료 수가 다릅니다. 새 런타임에서 준비하세요.')
        except Exception as error:
            raise RuntimeError('시나리오 검색 자료 준비에 실패했습니다. 원인을 해결한 뒤 같은 준비 셀을 다시 실행하세요.') from error
        try:
            if not _intent_ready(vector, scenario_store.model):
                vector.initialize_intent_index(scenario_store.model, scenario_store.client)
                if not _intent_ready(vector, scenario_store.model):
                    raise RuntimeError('행동 의도 문장·행렬·컬렉션의 자료 수가 다릅니다. 새 런타임에서 준비하세요.')
        except Exception as error:
            raise RuntimeError('행동 의도 인덱스 준비에 실패했습니다. 원인을 해결한 뒤 같은 준비 셀을 다시 실행하세요.') from error
        intent_search.initialize_rag(graph.evidence, scenario_search.search, scenario_store.card_by_id)
        context = get_context(config_overrides)
        context.bind(intent_search.search_rag, packet.build_llm_handoff,
                     scenario_store.card_by_id, rules.can_search)
        context.team_bindings = {
            'rule_evidence': graph.evidence,
            'scenario_search': scenario_search.search,
            'search_rag': intent_search.search_rag,
            'handoff_builder': packet.build_llm_handoff,
            'can_search': rules.can_search,
            'scenario_cards': scenario_store.card_by_id,
            'input_examples': len(vector.intent_docs_v2),
        }
        return context


def get_handoff(player_input, state, npc_name='', history=None):
    """현재 질문·상태·대화 상대를 출력용 자료에 연결합니다."""
    from ._context import get_context
    return get_context().namespace['get_handoff'](player_input, state, npc_name, history)
