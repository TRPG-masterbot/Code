# 청크 만들기 (v5 ##4)


def make_chunk_text(card, rooms):   # "[종류] 방이름" 머리말 + player_text (GM 문장은 넣지 않음)
    room_name = rooms.get(card["room"], "")   # 엔딩 카드 9장은 room이 비어 있어서 .get 사용
    header = f"[{card['label']}]"
    if room_name:
        header += f" {room_name}"
    return header + "\n" + card["player_text"]


def make(search_cards, rooms):      # 카드 1장 = 청크 1개
    chunks = [{"id": c["id"], "text": make_chunk_text(c, rooms)} for c in search_cards]

    for c, ch in zip(search_cards, chunks):   # GM 문장이 청크에 섞이지 않았는지 확인
        if c["gm_only_text"]:
            assert c["gm_only_text"] not in ch["text"], c["id"]
    return chunks
