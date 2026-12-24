## JSON 형식의 파일 작성
def build_llm_handoff(search_result, game_state):

    # 게임 상태를 JSON에 저장 가능한 형태로 변환
    clean_state = {
        "scene": game_state["scene"],
        "cls": game_state["cls"],
        "flags": sorted(game_state["flags"]),
        "visited": sorted(game_state["visited"])
    }

    # RULE 검색 결과 정리
    rule_context = []

    for hit in search_result["rule_results"]:

        meta = hit.get("metadata", {})

        rule_context.append({
            "source": "rule",
            "title": meta.get("title"),
            "page": meta.get("page"),
            "text": hit["text"]
        })

    # SCENARIO 검색 결과 정리
    scenario_context = []

    for hit in search_result["scenario_results"]:

        scenario_context.append({
            "source": "scenario",
            "card_id": hit["metadata"]["card_id"],
            "score": hit["score"],
            "text": hit["text"]
        })

    # LLM 전달 데이터 생성
    payload = {
        "player_input": search_result["player_input"],
        "user_intent": search_result.get("user_intent"),
        "intent": search_result["intent"],
        "game_state": clean_state,
        "retrieved_context": {
            "rules": rule_context,
            "scenarios": scenario_context
        },
        "instructions": [
            "플레이어의 입력과 현재 게임 상태를 고려한다.",
            "규칙과 관련된 설명은 RULE 검색 결과를 근거로 한다.",
            "시나리오의 사건과 인물 정보는 SCENARIO 검색 결과를 근거로 한다.",
            "검색 결과에 없는 사실을 확정적으로 만들어내지 않는다.",
            "검색 결과가 부족하면 임의로 규칙이나 사건을 확정하지 않는다.",
            "플레이어에게 공개 가능한 정보만 응답에 사용한다."
        ]
    }

    return payload