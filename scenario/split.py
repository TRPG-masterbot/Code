# 공개용 / GM 전용 나누기 (v5 ##2)
from collections import Counter


def split(cards):                   # player_text가 있는 카드만 검색 대상. GM 전용 카드(빈 카드)는 제외해 비밀이 섞이지 않게 함
    search_cards = [c for c in cards if c["player_text"]]

    kinds = Counter(c["kind"] for c in search_cards)
    for banned in ["secret", "check", "monster"]:      # 비밀 종류 카드가 섞였는지 확인
        assert banned not in kinds, banned
    return search_cards
