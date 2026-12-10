
from typing import Callable
from dataclasses import replace

from validation.validation_schema import (
    ValidationInput,
    ValidationResult,
)

from validation.rule_validator import validate_rule
from validation.scenario_validator import validate_scenario
from validation.state_validator import validate_state
from validation.agent import validate_with_ai


# 1. 기본 데이터 검증
def validate_basic(
    data: ValidationInput
) -> ValidationResult:

    errors = []
    feedback_list = []

    # 검증 함수 목록
    validators = [
        ("Rule RAG", validate_rule),
        ("Scenario RAG", validate_scenario),
        ("Game State", validate_state)
    ]

    # 각 검증 함수 실행
    for name, validator in validators:

        result = validator(data)

        if not result.is_valid:

            for error in result.errors:
                errors.append(f"[{name}] {error}")

            if result.feedback:
                feedback_list.append(result.feedback)

    # 기본 검증 실패
    if errors:
        return ValidationResult(
            is_valid=False,
            reason="기본 데이터 검증 실패",
            errors=errors,
            feedback="\n".join(feedback_list)
        )

    # 기본 검증 성공
    return ValidationResult(
        is_valid=True,
        reason="기본 데이터 검증 성공",
        errors=[],
        feedback=""
    )


# 2. 슈퍼바이저 통합 검증
def supervise(
    data: ValidationInput,
    llm_function: Callable[[str], str]
) -> ValidationResult:

    # 1차 검증: 기본 데이터 확인
    basic_result = validate_basic(data)

    # 기본 검증 실패 시 AI 호출 생략
    if not basic_result.is_valid:
        return basic_result

    # 2차 검증: AI 의미 분석
    ai_result = validate_with_ai(
        data=data,
        llm_function=llm_function
    )

    # AI 검증 실패
    if not ai_result.is_valid:
        return ai_result

    # 전체 검증 성공
    return ValidationResult(
        is_valid=True,
        reason="슈퍼바이저 전체 검증 성공",
        errors=[],
        feedback=""
    )


# 3. 답변 검증 및 자동 재생성
def validate_and_regenerate(
    data: ValidationInput,
    llm_function: Callable[[str], str],
    regenerate_function: Callable[
        [ValidationInput, str], str
    ],
    max_retries: int = 2
) -> dict:

    if type(max_retries) is not int or max_retries < 0:
        raise ValueError("max_retries는 0 이상의 정수여야 합니다.")

    current_data = data
    history = []

    # 최초 답변 검증 + 최대 재시도 횟수
    for attempt in range(max_retries + 1):

        result = supervise(
            data=current_data,
            llm_function=llm_function
        )

        # 검증 기록 저장
        history.append({
            "attempt": attempt + 1,
            "is_valid": result.is_valid,
            "reason": result.reason,
            "errors": result.errors,
            "feedback": result.feedback
        })

        # 검증 성공
        if result.is_valid:
            return {
                "is_valid": True,
                "answer": current_data.answer,
                "retry_count": attempt,
                "history": history,
                "result": result
            }

        # 기본 데이터 오류는 답변 재생성으로 해결 불가
        if result.reason == "기본 데이터 검증 실패":
            break

        # AI 응답 형식 또는 연결 오류도 재생성 중단
        if result.reason in (
            "AI 검증 응답 분석 실패",
            "AI 검증 에이전트 실행 실패"
        ):
            break

        # 최대 재시도 횟수 도달
        if attempt >= max_retries:
            break

        # 검증 피드백을 이용하여 답변 재생성
        try:
            new_answer = regenerate_function(
                current_data,
                result.feedback
            )

            if not isinstance(new_answer, str):
                raise ValueError("재생성 답변 형식 오류")

            if not new_answer.strip():
                raise ValueError("재생성 답변 내용 누락")

        except Exception as error:

            result = ValidationResult(
                is_valid=False,
                reason="답변 재생성 실패",
                errors=[type(error).__name__],
                feedback="답변 생성 모델을 확인하세요."
            )

            break

        # 기존 데이터를 유지하면서 답변만 변경
        current_data = replace(
            current_data,
            answer=new_answer
        )

    # 최종 검증 실패
    return {
        "is_valid": False,
        "answer": None,
        "retry_count": attempt,
        "history": history,
        "result": result
    }
