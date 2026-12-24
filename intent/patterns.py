import re

## 정규 표현식 - 사용자 입력 의도 분류 함수
def classify_intent(query):
  text = query.strip().lower()    # 공백 제거, 소문자 변환

  # 규칙 설명 요청 표현
  rule_question_patterns = [
    r"규칙",
    r"판정.*어떻게",
    r"주사위.*어떻게",
    r"어떻게.*판정",
    r"공격.*방법",
    r"피해.*계산",
    r"몇.*굴려",
  ]

  # 실제 전투 행동 표현
  combat_patterns = [
    r"공격한다",
    r"공격하겠다",
    r"때린다",
    r"휘두른다",
    r"사격한다",
    r"주문을 시전",
  ]

  # NPC 와의 대화 표현
  dialogue_patterns = [
    r"말을 건다",
    r"물어본다",
    r"묻는다",
    r"대화한다",
    r"설득한다",
  ]

  # 기술 또는 판정이 필요한 행동 표현
  skill_patterns = [
    r"은신",
    r"몰래",
    r"자물쇠.*딴다",
    r"함정.*해제",
  ]

  # 패턴 목록 중 하나라도 입력 문장과 일치하는지 확인하는 함수 (중첩 함수)
  def matches(patterns):
    # any() : 하나라도 일치하면 True
    # re.search(패턴, 검색할 문자열) : 문자열에서 정규표현식 패턴과 일치하는 부분 검색
    return any(re.search(p, text) for p in patterns)

  if matches(dialogue_patterns):
    return "world_action"

  if matches(rule_question_patterns):
    return "rule_question"

  if matches(combat_patterns):
    return "combat_action"

  if matches(skill_patterns):
    return "mixed_action"

  return "scenario_question"