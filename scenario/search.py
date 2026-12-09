# 상태를 반영한 검색 (v5 ##6)
from scenario import config, store
from scenario.rules import can_search


def search(question, state, k=3, use_filter=True):
    # 질문과 비슷한 카드를 찾되, ① 지금 볼 수 있는 카드만(can_search) ② 지금 서 있는 방의 카드만 남긴다
    if store.collection is None:
        store.ready()

    q_vec = store.embed([question], "query")[0]
    res = store.collection.query(query_embeddings=[q_vec], n_results=len(store.chunks))
        # 질문을 벡터로 바꿔 카드 전체를 유사한 순서로 가져옴

    room_now = state.get("room")                  # 지금 서 있는 방 (없으면 None → 방 제한을 걸지 않음)
    hits = []
    for cid, dist in zip(res["ids"][0], res["distances"][0]):
        card = store.card_by_id[cid]
        if use_filter and not can_search(card, state):
            continue                              # 지금 볼 수 없는 카드는 건너뜀
        if use_filter and config.ROOM_ONLY and room_now and card["room"] and card["room"] != room_now:
            continue                              # 다른 방의 카드는 건너뜀 (방이 없는 엔딩 카드는 통과)
        hits.append((cid, round(1 - dist, 3)))    # (카드 id, 유사도)
    return hits[:k]
