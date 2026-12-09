# 검색 가능한 카드 거르기 (v5 ##3)


def can_search(card, state):        # "지금 이 플레이어에게 보여도 되는 카드인가?" (장면, 플래그, 가 본 방, 직업)
    if state["scene"] < card["reveal_after"]:
        return False                # 아직 공개 장면이 아님
    if card["req_flag"] and card["req_flag"] not in state["flags"]:
        return False                # 필요한 플래그가 없음 (req_flag가 빈 글자면 이 검사는 건너뜀)
    if card["room"] and card["room"] not in state["visited"]:
        return False                # 아직 가 보지 않은 방
    if card["owner"] != "all" and card["owner"] != state["cls"]:
        return False                # 다른 직업 전용 카드
    return True
