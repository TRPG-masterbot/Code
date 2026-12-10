
from validation.validation_schema import ValidationInput
from validation.rule_validator import validate_rule
from validation.scenario_validator import validate_scenario
from validation.state_validator import validate_state
from validation.agent import validate_with_ai

from validation.supervisor import (
    supervise,
    validate_and_regenerate
)

# 테스트 1. 정상적인 검색 결과
normal_data = ValidationInput(
    query="고블린에게 검을 휘두른다",
    answer="공격 명중 판정을 진행합니다.",
    rule_evidence=[
        {
            "title": "Attack Rolls",
            "text": "공격은 명중 여부를 판정해야 한다."
        }
    ]
)


# 테스트 2. 검색 결과 누락
empty_data = ValidationInput(
    query="고블린에게 검을 휘두른다",
    answer="고블린에게 공격했습니다.",
    rule_evidence=[]
)


# 테스트 3. 규칙 본문 누락
invalid_data = ValidationInput(
    query="고블린에게 검을 휘두른다",
    answer="고블린에게 공격했습니다.",
    rule_evidence=[
        {
            "title": "Attack Rolls",
            "text": ""
        }
    ]
)


# 테스트 실행
test_cases = [
    ("정상 검색 결과", normal_data, True),
    ("검색 결과 누락", empty_data, False),
    ("규칙 본문 누락", invalid_data, False)
]


for name, data, expected in test_cases:

    result = validate_rule(data)

    print("=" * 50)
    print("테스트:", name)
    print("검증 통과:", result.is_valid)
    print("검증 이유:", result.reason)
    print("오류 목록:", result.errors)
    print("수정 요청:", result.feedback)

    assert result.is_valid == expected


print("\n모든 테스트 완료")


print("\n[V3. Scenario RAG 검증 테스트]")


# 테스트 1. 정상 검색 결과
normal_scenario = ValidationInput(
    query="동굴 내부를 살펴본다",
    answer="동굴 안에 고블린 경비병이 있습니다.",
    scenario_evidence=[
        {
            "title": "버려진 동굴",
            "text": "동굴 내부에는 고블린 경비병이 존재한다.",
            "is_revealed": True
        }
    ]
)


# 테스트 2. 검색 결과 누락
empty_scenario = ValidationInput(
    query="동굴 내부를 살펴본다",
    answer="동굴을 살펴봅니다.",
    scenario_evidence=[]
)


# 테스트 3. 시나리오 본문 누락
invalid_scenario = ValidationInput(
    query="동굴 내부를 살펴본다",
    answer="동굴을 살펴봅니다.",
    scenario_evidence=[
        {
            "title": "버려진 동굴",
            "text": ""
        }
    ]
)


# 테스트 4. 미공개 정보 포함
hidden_scenario = ValidationInput(
    query="동굴 내부를 살펴본다",
    answer="벽 뒤에 숨겨진 보물상자가 있습니다.",
    scenario_evidence=[
        {
            "title": "숨겨진 보물상자",
            "text": "동굴 벽 뒤에 보물상자가 존재한다.",
            "is_revealed": False
        }
    ]
)


# 테스트 목록
scenario_test_cases = [
    ("정상 검색 결과", normal_scenario, True),
    ("검색 결과 누락", empty_scenario, False),
    ("시나리오 본문 누락", invalid_scenario, False),
    ("미공개 정보 포함", hidden_scenario, False)
]


# 테스트 실행
for name, data, expected in scenario_test_cases:

    result = validate_scenario(data)

    print("=" * 50)
    print("테스트:", name)
    print("검증 통과:", result.is_valid)
    print("검증 이유:", result.reason)
    print("오류 목록:", result.errors)
    print("수정 요청:", result.feedback)

    assert result.is_valid == expected


print("\nV3. Scenario RAG 모든 테스트 완료")


print("\n[V4. 게임 상태 검증 테스트]")


# 정상 게임 상태 정의
base_state = {
    "hp": 8,
    "max_hp": 12,
    "inventory": {
        "sword": 1,
        "healing_potion": 0
    },
    "attack_roll_completed": True,
    "attack_roll": 15,
    "damage_roll_completed": True,
    "damage_roll": 6
}


# 테스트 목록
state_test_cases = [

    # 테스트 1. 정상 상태
    (
        "정상 게임 상태",
        base_state,
        True
    ),

    # 테스트 2. 최대 HP 초과
    (
        "최대 HP 초과",
        {**base_state, "hp": 15},
        False
    ),

    # 테스트 3. 음수 HP
    (
        "음수 HP",
        {**base_state, "hp": -3},
        False
    ),

    # 테스트 4. 아이템 수량 오류
    (
        "아이템 수량 오류",
        {
            **base_state,
            "inventory": {"healing_potion": -1}
        },
        False
    ),

    # 테스트 5. 주사위 범위 오류
    (
        "주사위 범위 오류",
        {**base_state, "attack_roll": 25},
        False
    ),

    # 테스트 6. 명중 판정 상태 오류
    (
        "명중 판정 상태 오류",
        {
            **base_state,
            "attack_roll_completed": False,
            "attack_roll": 15
        },
        False
    ),

    # 테스트 7. 피해량 오류
    (
        "피해량 오류",
        {**base_state, "damage_roll": -5},
        False
    ),

    # 테스트 8. 게임 상태 누락
    (
        "게임 상태 누락",
        {},
        False
    )
]


# 테스트 실행
for name, state, expected in state_test_cases:

    data = ValidationInput(
        query="고블린에게 검을 휘두른다",
        answer="고블린에게 공격을 시도합니다.",
        game_state=state
    )

    result = validate_state(data)

    print("=" * 50)
    print("테스트:", name)
    print("검증 통과:", result.is_valid)
    print("검증 이유:", result.reason)
    print("오류 목록:", result.errors)
    print("수정 요청:", result.feedback)

    assert result.is_valid == expected


print("\nV4. 게임 상태 모든 테스트 완료")


print("\n[V5. AI 검증 에이전트 테스트]")


# 1. 공통 검증 데이터
ai_test_data = ValidationInput(
    query="고블린에게 검을 휘두른다",

    answer="고블린에게 15의 피해를 입혔습니다.",

    rule_evidence=[
        {
            "title": "Attack Rolls",
            "text": "공격은 명중 여부를 판정해야 한다."
        }
    ],

    scenario_evidence=[
        {
            "title": "동굴",
            "text": "동굴 안에는 고블린이 존재한다.",
            "is_revealed": True
        }
    ],

    game_state={
        "hp": 8,
        "max_hp": 12,
        "attack_roll_completed": False,
        "damage_roll_completed": False
    }
)


# 2. 가상 AI 응답 - 검증 성공
def mock_valid_llm(prompt):

    return """
    {
        "is_valid": true,
        "reason": "규칙 및 게임 상태와 일치합니다.",
        "errors": [],
        "feedback": ""
    }
    """


# 3. 가상 AI 응답 - 검증 실패
def mock_invalid_llm(prompt):

    return """
    {
        "is_valid": false,
        "reason": "완료되지 않은 전투 결과를 확정했습니다.",
        "errors": [
            "명중 판정이 완료되지 않았습니다.",
            "피해량 계산 근거가 없습니다."
        ],
        "feedback": "명중 및 피해량 판정 이후 결과를 설명하세요."
    }
    """


# 4. 가상 AI 응답 - 잘못된 JSON
def mock_json_error(prompt):

    return "검증 결과에 문제가 없습니다."


# 5. 가상 AI 응답 - 필수 데이터 누락
def mock_missing_key(prompt):

    return """
    {
        "is_valid": true,
        "reason": "검증 성공"
    }
    """


# 6. 가상 AI 응답 - 잘못된 자료형
def mock_type_error(prompt):

    return """
    {
        "is_valid": "true",
        "reason": "검증 성공",
        "errors": [],
        "feedback": ""
    }
    """


# 7. 가상 AI 응답 - 모델 연결 실패
def mock_connection_error(prompt):

    raise RuntimeError("LLM 연결 실패")


# 8. 정상 답변 테스트 데이터
from dataclasses import replace

valid_ai_data = replace(
    ai_test_data,
    answer="고블린에게 공격을 시도합니다. 명중 판정을 진행하세요."
)


# 9. 테스트 목록
ai_test_cases = [

    (
        "AI 검증 성공",
        valid_ai_data,
        mock_valid_llm,
        True
    ),

    (
        "AI 검증 실패",
        ai_test_data,
        mock_invalid_llm,
        False
    ),

    (
        "JSON 응답 오류",
        ai_test_data,
        mock_json_error,
        False
    ),

    (
        "필수 키 누락",
        ai_test_data,
        mock_missing_key,
        False
    ),

    (
        "응답 자료형 오류",
        ai_test_data,
        mock_type_error,
        False
    ),

    (
        "AI 모델 연결 실패",
        ai_test_data,
        mock_connection_error,
        False
    )
]


# 10. 테스트 실행
for name, data, llm, expected in ai_test_cases:

    result = validate_with_ai(
        data=data,
        llm_function=llm
    )

    print("=" * 50)
    print("테스트:", name)
    print("검증 통과:", result.is_valid)
    print("검증 이유:", result.reason)
    print("오류 목록:", result.errors)
    print("수정 요청:", result.feedback)

    assert result.is_valid == expected


print("\nV5. AI 검증 에이전트 모든 테스트 완료")


print("\n[V6. 슈퍼바이저 에이전트 테스트]")


# 1. 정상 검증 데이터
supervisor_data = ValidationInput(
    query="고블린에게 검을 휘두른다",

    answer="고블린에게 공격을 시도합니다.",

    rule_evidence=[
        {
            "title": "Attack Rolls",
            "text": "공격은 명중 여부를 판정해야 한다."
        }
    ],

    scenario_evidence=[
        {
            "title": "동굴",
            "text": "동굴 안에는 고블린이 존재한다.",
            "is_revealed": True
        }
    ],

    game_state={
        "hp": 8,
        "max_hp": 12,
        "inventory": {"sword": 1},
        "attack_roll_completed": False,
        "damage_roll_completed": False
    }
)


# 2. AI 호출 횟수 확인
call_count = {"ai": 0}


# 정상 AI 응답
def supervisor_valid_llm(prompt):

    call_count["ai"] += 1

    return """
    {
        "is_valid": true,
        "reason": "정상적인 답변입니다.",
        "errors": [],
        "feedback": ""
    }
    """


# 항상 실패하는 AI 응답
def supervisor_invalid_llm(prompt):

    call_count["ai"] += 1

    return """
    {
        "is_valid": false,
        "reason": "전투 결과를 잘못 확정했습니다.",
        "errors": ["명중 판정 누락"],
        "feedback": "명중 판정을 먼저 진행하세요."
    }
    """


# 3. 첫 번째 검증 실패, 두 번째 검증 성공
def retry_llm(prompt):

    if call_count["ai"] == 0:
        return supervisor_invalid_llm(prompt)

    return supervisor_valid_llm(prompt)


# 4. 가상 답변 재생성 함수
def mock_regenerate(data, feedback):

    print("답변 재생성 요청:", feedback)

    return "고블린에게 공격을 시도합니다. 명중 판정을 진행하세요."


# 테스트 1. 전체 검증 성공
print("=" * 50)
print("테스트: 전체 검증 성공")

call_count["ai"] = 0

result = supervise(
    supervisor_data,
    supervisor_valid_llm
)

print("검증 통과:", result.is_valid)
print("검증 이유:", result.reason)
print("AI 호출 횟수:", call_count["ai"])

assert result.is_valid is True
assert call_count["ai"] == 1


# 테스트 2. Rule RAG 검색 누락
print("=" * 50)
print("테스트: Rule RAG 검색 누락")

call_count["ai"] = 0

missing_rule_data = replace(
    supervisor_data,
    rule_evidence=[]
)

result = supervise(
    missing_rule_data,
    supervisor_valid_llm
)

print("검증 통과:", result.is_valid)
print("검증 이유:", result.reason)
print("오류 목록:", result.errors)
print("AI 호출 횟수:", call_count["ai"])

assert result.is_valid is False
assert call_count["ai"] == 0


# 테스트 3. 복수 검증 오류
print("=" * 50)
print("테스트: 복수 검증 오류")

call_count["ai"] = 0

multiple_error_data = replace(
    supervisor_data,
    rule_evidence=[],
    scenario_evidence=[],
    game_state={}
)

result = supervise(
    multiple_error_data,
    supervisor_valid_llm
)

print("검증 통과:", result.is_valid)
print("오류 목록:", result.errors)
print("오류 개수:", len(result.errors))
print("AI 호출 횟수:", call_count["ai"])

assert result.is_valid is False
assert len(result.errors) == 3
assert call_count["ai"] == 0


# 테스트 4. AI 검증 실패
print("=" * 50)
print("테스트: AI 검증 실패")

call_count["ai"] = 0

invalid_answer_data = replace(
    supervisor_data,
    answer="고블린에게 15의 피해를 입혔습니다."
)

result = supervise(
    invalid_answer_data,
    supervisor_invalid_llm
)

print("검증 통과:", result.is_valid)
print("검증 이유:", result.reason)
print("수정 요청:", result.feedback)

assert result.is_valid is False


# 테스트 5. 답변 재생성 성공
print("=" * 50)
print("테스트: 답변 재생성 성공")

call_count["ai"] = 0

result = validate_and_regenerate(
    data=invalid_answer_data,
    llm_function=retry_llm,
    regenerate_function=mock_regenerate,
    max_retries=2
)

print("검증 통과:", result["is_valid"])
print("최종 답변:", result["answer"])
print("재생성 횟수:", result["retry_count"])
print("AI 호출 횟수:", call_count["ai"])

assert result["is_valid"] is True
assert result["retry_count"] == 1
assert call_count["ai"] == 2


# 테스트 6. 최대 재시도 횟수 초과
print("=" * 50)
print("테스트: 최대 재시도 횟수 도달")

call_count["ai"] = 0

result = validate_and_regenerate(
    data=invalid_answer_data,
    llm_function=supervisor_invalid_llm,
    regenerate_function=mock_regenerate,
    max_retries=2
)

print("검증 통과:", result["is_valid"])
print("최종 답변:", result["answer"])
print("재생성 횟수:", result["retry_count"])
print("AI 호출 횟수:", call_count["ai"])

assert result["is_valid"] is False
assert result["answer"] is None
assert result["retry_count"] == 2
assert call_count["ai"] == 3


# 테스트 7. 기본 데이터 오류 시 재생성 차단
print("=" * 50)
print("테스트: 기본 데이터 오류 시 재생성 차단")

call_count["ai"] = 0

result = validate_and_regenerate(
    data=missing_rule_data,
    llm_function=supervisor_valid_llm,
    regenerate_function=mock_regenerate,
    max_retries=2
)

print("검증 통과:", result["is_valid"])
print("최종 답변:", result["answer"])
print("재생성 횟수:", result["retry_count"])
print("AI 호출 횟수:", call_count["ai"])

assert result["is_valid"] is False
assert result["answer"] is None
assert result["retry_count"] == 0
assert call_count["ai"] == 0


print("\nV6. 슈퍼바이저 모든 테스트 완료")
