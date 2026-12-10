
from dataclasses import dataclass, field
from typing import Any


@dataclass      # 검증 데이터를 관리하는 클래스 생성
class ValidationInput:
    # 플레이어 입력
    query: str

    # 출력 LLM이 생성한 답변
    answer: str

    # Rule RAG 검색 결과
    rule_evidence: list[dict[str, Any]] = field(default_factory=list)

    # Scenario RAG 검색 결과
    scenario_evidence: list[dict[str, Any]] = field(default_factory=list)

    # 현재 게임 상태
    game_state: dict[str, Any] = field(default_factory=dict)


@dataclass
class ValidationResult:
    # 검증 통과 여부
    is_valid: bool

    # 검증 결과 설명
    reason: str

    # 발견한 문제 목록
    errors: list[str] = field(default_factory=list)

    # 수정이 필요한 경우 사용할 피드백
    feedback: str = ""
