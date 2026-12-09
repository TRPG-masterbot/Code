## 가중치 키워드 검색

# 기본 키워드 딕셔너리
INTENT_KEYWORDS = {

  "rule_question": [
    "규칙", "판정 방법", "명중 판정",
    "피해 계산", "성공 기준", "주사위",
    "난이도", "공격 방법", "룰"
  ],

  "combat_action": [
    "공격", "때리", "휘두르", "휘두를",
    "베겠다", "벨래", "찌르", "사격",
    "화살을 쏘", "시전", "타격",
    "회피", "방어", "반격"
  ],

  "world_action": [
    "대화", "말을 걸", "물어보",
    "질문", "설득", "협상",
    "거래", "구매", "판매", "교환",
    "인사", "부탁"
  ],

  "mixed_action": [
    "은신", "몰래", "잠입", "자물쇠",
    "함정 해제", "숨는다", "수색",
    "추적", "등반", "기만", "위협",
    "치료", "응급처치"
  ],

  "scenario_question": [
    "현재 위치", "주변 상황", "어디",
    "누구", "실종자", "퀘스트",
    "임무", "목적지", "정체",
    "과거", "사건", "둘러보"
  ]
}

# 규칙 키워드의 가중치
RULE_KEYWORD_WEIGHTS = {

  # 직접적인 규칙 관련 표현
  "규칙": 3.0,
  "룰": 2.0,
  "판정 방법": 3.0,
  "성공 기준": 3.0,
  "피해 계산": 3.0,
  "사용 조건": 3.0,
  "발생 조건": 3.0,

  # 전투 관련 규칙
  "방어도": 2.0,
  "명중 보너스": 3.0,
  "치명타": 2.0,
  "우선권": 2.0,
  "기회 공격": 2.0,
  "숙련 보너스": 3.0,
  "불리점": 2.0,
  "유리점": 2.0,

  # 행동 및 마법 규칙
  "주문 슬롯": 3.0,
  "내성 굴림": 3.0,
  "행동 기회": 2.0,
  "보너스 행동": 3.0,
  "주사위": 2.0,
  "난이도": 2.0,

  # 질문 목적
  "어떻게 계산": 3.0,
  "어떻게 판정": 3.0,
  "허용돼": 2.0,
  "행동이 소모": 3.0,
  "몇 번까지": 2.0
}

# 시나리오 키워드의 가중치
SCENARIO_KEYWORD_WEIGHTS = {

  # 장소 및 환경
  "현재 위치": 3.0,
  "주변 상황": 3.0,
  "어디에 있어": 3.0,
  "어디에 있": 2.5,
  "무엇이 보여": 3.0,
  "무엇이 있어": 3.0,
  "어떤 장소": 2.5,
  "주변 환경": 3.0,

  # NPC 정보
  "누구야": 3.0,
  "누구였지": 3.0,
  "이름이 뭐": 3.0,
  "정체": 2.0,
  "어떤 사람": 2.5,

  # 퀘스트 관련
  "임무의 목표": 3.0,
  "퀘스트 목표": 3.0,
  "목적지": 2.0,
  "해야 할 일": 2.0,
  "진행 상황": 2.5,

  # 과거 및 기억
  "무슨 일이": 2.5,
  "어떤 일이": 2.0,
  "기억나": 2.5,
  "전에 발견": 2.5,
  "아까 만났": 2.5,
  "단서": 1.0,
  "사건": 1.0
}

# 전체 키워드 가중치 생성
WEIGHTED_INTENT_KEYWORDS = {

  intent: {
    keyword: 1.0    # 기본 가중치
    for keyword in keywords
  }

  # Dictionary Comprehension
  for intent, keywords in INTENT_KEYWORDS.items()
}

# 개별 가중치 반영
WEIGHTED_INTENT_KEYWORDS[
  "rule_question"
].update(RULE_KEYWORD_WEIGHTS)


WEIGHTED_INTENT_KEYWORDS[
  "scenario_question"
].update(SCENARIO_KEYWORD_WEIGHTS)

# 키워드 검색 함수
def weighted_keyword_search(query):
  text = query.strip().lower()
  results = []

  # 의도 별 일치한 키워드 목록과 점수 초기화
  for intent, keywords in WEIGHTED_INTENT_KEYWORDS.items():
    matched_keywords = []
    score = 0.0

    # 키워드 일치 검사
    for keyword, weight in keywords.items():
      if keyword in text:
        matched_keywords.append(keyword)    # 일치한 키워드 - 리스트 추가
        score += weight   # 기존 점수에 가중치 더하기

    # 결과 저장
    if matched_keywords:
      results.append({
          "intent": intent,
          "keywords": matched_keywords,
          "score": score
      })

  # 결과 정렬
  results.sort(
    key=lambda x: x["score"],   # 각 딕셔너리의 점수 : 정렬 기준
    reverse=True    # 내림차순
  )
  return results