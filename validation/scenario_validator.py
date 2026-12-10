
from validation.validation_schema import (
    ValidationInput,
    ValidationResult,
)


def validate_scenario(data: ValidationInput) -> ValidationResult:

    # 검증 오류 저장
    errors = []

    # 1. Scenario RAG 검색 결과 확인
    if not data.scenario_evidence:
        errors.append(
            "Scenario RAG 검색 결과가 존재하지 않습니다."
        )

    # 2. 시나리오 데이터 확인
    for index, scenario in enumerate(data.scenario_evidence):

        # 데이터 형식 확인
        if not isinstance(scenario, dict):
            errors.append(
                f"시나리오 {index + 1}: 데이터 형식이 올바르지 않습니다."
            )
            continue

        # 시나리오 본문 확인
        text = scenario.get("text", "")

        if not isinstance(text, str) or not text.strip():
            errors.append(
                f"시나리오 {index + 1}: 본문이 존재하지 않습니다."
            )

        # 정보 공개 여부 확인
        if scenario.get("is_revealed") is False:
            errors.append(
                f"시나리오 {index + 1}: 미공개 정보가 포함되어 있습니다."
            )

    # 3. 검증 실패
    if errors:
        return ValidationResult(
            is_valid=False,
            reason="Scenario RAG 근거 검증 실패",
            errors=errors,
            feedback="시나리오 검색 결과와 정보 공개 조건을 확인하세요."
        )

    # 4. 검증 성공
    return ValidationResult(
        is_valid=True,
        reason="Scenario RAG 근거 검증 성공",
        errors=[],
        feedback=""
    )
