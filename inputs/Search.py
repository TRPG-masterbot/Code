from .Hybrid import route_query

## RAG 검색 함수
# [결합] 모듈 import 대신 노트북에 있는 함수 사용 (route_query: I1, retrieve: R6, search: S5)


def initialize_rag(rule_evidence, scenario_search, scenario_cards):
    global evidence, search, card_by_id

    evidence = rule_evidence
    search = scenario_search
    card_by_id = scenario_cards


def search_rag(query, state, k=3):

    # 입력 분류
    route = route_query(query)

    intent = route["intent"]

    # 결과 구조
    result = {
      "player_input": route["player_input"],
      "user_intent": route["user_intent"],
      "intent": intent,
      "rule_results": [],
      "scenario_results": [],
      "translated_queries": []
    }

    # RULE RAG 검색
    if route["use_rule"]:

      e = evidence(route["player_input"])   # 입력 값에 대해 규칙 RAG 검색 함수 호출

      result["translated_queries"] = e.get("queries", [])   # 번역된 검색 질의 저장

      if e["status"] == "ok":   # 검증된 규칙 - 리스트로 저장
        result["rule_results"].append({
          "source": "rule",
          "text": e["text"],
          "score": None,
          "metadata": {
            "title": e["title"],
            "page": e["page"],
            "path": e["path"]
          }
        })
      # 검증 실패 처리
      elif e["status"] == "refuse":
        print("RULE RAG: 검증된 규칙 근거 없음")

    # SCENARIO RAG 검색
    if route["use_scenario"]:

      scenario_hits = search(
        question=route["player_input"],
        state=state,
        k=k,
        use_filter=True
      )

      for card_id, score in scenario_hits:

        result["scenario_results"].append({
          "source": "scenario",
          "text": card_by_id[card_id]["player_text"],   # [결합] sce_rag.card_text 대신
          "score": score,
          "metadata": {
            "card_id": card_id
          }
        })

    return result