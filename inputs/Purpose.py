## 사용자 입력 목적 분석

# 질문 표현 정의
QUESTION_MARKERS = [
  "어떻게",
  "왜",
  "무엇",
  "뭐야",
  "뭐지",
  "누구",
  "어디",
  "얼마나",
  "알려줘",
  "궁금해",
  "있나요",
  "있어?",
  "되나요",
  "돼?",
  "가능해",
  "?"
]

# 행동 표현 정의
ACTION_MARKERS = [
  "할래",
  "하겠다",
  "할게",
  "해볼래",
  "해본다",
  "시도한다",
  "실행한다",
  "해보자"
]

# 사용자 입력 목적 분석 함수
def analyze_input_purpose(query):

  # 사용자 입력에 포함된 질문 표현만 리스트에 저장
  question_hits = [
    word
    for word in QUESTION_MARKERS
    if word in query
  ]
  # 사용자 입력에 포함된 행동 표현만 리스트에 저장
  action_hits = [
    word
    for word in ACTION_MARKERS
    if word in query
  ]

  if question_hits and action_hits:
    purpose = "ambiguous"   # 모두 포함
  elif question_hits:
    purpose = "information"   # 질문 표현만
  elif action_hits:
    purpose = "action"    # 행동 표현만
  else:
    purpose = "unknown"   # 모두 없음

  return {
    "purpose": purpose,
    "question_hits": question_hits,
    "action_hits": action_hits
  }