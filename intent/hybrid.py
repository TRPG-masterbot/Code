## 최종 입력 의도 결정

from .patterns import classify_intent

from .keywords import (
  INTENT_KEYWORDS,
  weighted_keyword_search
)

from .vector import intent_vector_search_v2

from .purpose import analyze_input_purpose


# 분석 방식별 가중치
INTENT_WEIGHTS_V2 = {
  "regex": 0.15,    # 정규표현식
  "keyword": 0.30,    # 키워드 검색
  "vector": 0.40,   # 벡터 검색
  "purpose": 0.15   # 입력 목적
}

def hybrid_classify_intent_v2(
  query,    # 사용자 입력
  weights = None,   # 분석 방식 별 가중치
  threshold = 0.75,   # 벡터 유사도 최소 기준
  return_details = False    # 상세 정보 반환 여부
):
  # 기본 가중치 설정
  if weights is None:
    weights = INTENT_WEIGHTS_V2
  # 의도 별 점수 초기화
  scores = {
    intent: 0.0
    for intent in INTENT_KEYWORDS
  }


  # 정규표현식
  regex_intent = classify_intent(query)   # 함수 호출
  if regex_intent != "scenario_question":   # 기본 반환 값 '시나리오 질문'이 나오지 않았을 때, 해당 의도에 0.15 점 추가
    scores[regex_intent] += weights["regex"]


  # 가중치 기반 키워드 검색
  keyword_results = weighted_keyword_search(query)    # 함수 호출
  if keyword_results:
    max_score = keyword_results[0]["score"]   # 최고 점수
    for hit in keyword_results:

      # 0 ~ 1 사이의 정규화
      normalized_score = (
        hit["score"] / max_score
      )

      # 정규화된 값 x 키워드 가중치
      scores[hit["intent"]] += (
        normalized_score
        * weights["keyword"]
      )


  # 의도별 벡터 검색
  vector_results = intent_vector_search_v2(query)   # 함수 호출
  for hit in vector_results:
    # Clamping : 유사도 값을 0 ~ 1 사이로 제한
    similarity = max(
      0.0,
      min(1.0, hit["score"])
    )

    # 유사도가 기준 값 이상인지 확인
    if similarity >= threshold:
      scores[hit["intent"]] += (    # 유사도 x 벡터 가중치
        similarity
        * weights["vector"]
      )


  # 사용자 입력 목적 분석
  purpose_result = analyze_input_purpose(query)   # 함수 호출
  purpose = purpose_result["purpose"]   # 목적만 가져오기

  # 정보 요청 목적일 경우
  if purpose == "information":
    for intent in [
      "rule_question",
      "scenario_question"
    ]:
      scores[intent] += weights["purpose"]    # 가중치 더하기

  # 행동 수행 목적일 경우
  elif purpose == "action":
    for intent in [
      "combat_action",
      "world_action",
      "mixed_action"
    ]:
      scores[intent] += weights["purpose"]    # 가중치 더하기


  # 최종 의도 분류
  if max(scores.values()) == 0:   # 모든 의도 점수가 0 이라면, 시나리오로 지정
    final_intent = "scenario_question"
  else:
    final_intent = max(   # 딕셔너리의 Value가 가장 높은 Key 가져오기
        scores,
        key=scores.get
    )


  # 상세 결과 반환
  if return_details:
    return {
      "intent": final_intent,
      "scores": scores,
      "purpose": purpose_result,
      "regex": regex_intent,
      "keyword": keyword_results,
      "vector": vector_results
    }

  return final_intent

# 입력 의도와 RAG 매핑
INTENT_TO_RAG = {
  "rule_question": "rule",
  "scenario_question": "scenario",
  "combat_action": "both",
  "world_action": "scenario",
  "mixed_action": "both"
}


# 실제 검색할 RAG 결정 함수
def route_query(query):

  if not isinstance(query, str):
    raise TypeError("입력은 문자열이어야 합니다.")

  query = query.strip()

  if not query:
    raise ValueError("입력이 비어 있습니다.")

  # 사용자 의도 분석
  user_intent = hybrid_classify_intent_v2(query)

  # RAG 경로 선택
  rag_intent = INTENT_TO_RAG[user_intent]

  # 결과 (딕셔너리) 생성
  return {
    "player_input": query,
    "user_intent": user_intent,
    "intent": rag_intent,
    "use_rule": rag_intent in ("rule", "both"),
    "use_scenario": rag_intent in ("scenario", "both")
  }