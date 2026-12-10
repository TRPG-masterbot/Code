
from validation.validation_schema import (
    ValidationInput,
    ValidationResult,
)

# 검증 함수
def validate_rule(data: ValidationInput) -> ValidationResult:

    # 검증 오류 저장
    errors = []

    # 1. Rule RAG 검색 결과 확인
    if not data.rule_evidence:
        errors.append("Rule RAG 검색 결과가 존재하지 않습니다.")

    # 2. 검색된 규칙 데이터 확인
    for index, rule in enumerate(data.rule_evidence):

        # 데이터 형식 확인
        if not isinstance(rule, dict):
            errors.append(
                f"규칙 {index + 1}: 데이터 형식이 올바르지 않습니다."
            )
            continue

        # 규칙 본문 확인
        text = rule.get("text", "")

        if not isinstance(text, str) or not text.strip():
            errors.append(
                f"규칙 {index + 1}: 규칙 본문이 존재하지 않습니다."
            )

    # 3. 검증 실패
    if errors:
        return ValidationResult(
            is_valid=False,
            reason="Rule RAG 근거 검증 실패",
            errors=errors,
            feedback="Rule RAG 검색 결과를 다시 확인하세요."
        )

    # 4. 검증 성공
    return ValidationResult(
        is_valid=True,
        reason="Rule RAG 근거 검증 성공",
        errors=[],
        feedback=""
    )
