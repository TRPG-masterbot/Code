
from validation.validation_schema import (
    ValidationInput,
    ValidationResult,
)


def validate_state(data: ValidationInput) -> ValidationResult:

    errors = []
    state = data.game_state

    # 1. 게임 상태 존재 여부 및 자료형 검증
    if not isinstance(state, dict) or not state:
        return ValidationResult(
            is_valid=False,
            reason="게임 상태 검증 실패",
            errors=["게임 상태가 없거나 형식이 올바르지 않습니다."],
            feedback="게임 상태 데이터를 확인하세요."
        )

    # 2. HP 검증
    hp = state.get("hp")
    max_hp = state.get("max_hp")

    if type(hp) is not int or type(max_hp) is not int:
        errors.append("HP 데이터 형식이 올바르지 않습니다.")

    else:
        if hp < 0:
            errors.append("현재 HP가 0보다 작습니다.")

        if max_hp <= 0:
            errors.append("최대 HP가 올바르지 않습니다.")

        if hp > max_hp:
            errors.append("현재 HP가 최대 HP를 초과했습니다.")

    # 3. 아이템 검증
    inventory = state.get("inventory", {})

    if not isinstance(inventory, dict):
        errors.append("인벤토리 형식이 올바르지 않습니다.")

    else:
        for item, count in inventory.items():

            if type(count) is not int:
                errors.append(
                    f"{item}: 아이템 수량 형식 오류"
                )

            elif count < 0:
                errors.append(
                    f"{item}: 아이템 수량이 음수입니다."
                )

    # 4. 공격 명중 판정 검증
    attack_completed = state.get(
        "attack_roll_completed", False
    )

    attack_roll = state.get("attack_roll")

    if type(attack_completed) is not bool:
        errors.append("명중 판정 상태 형식 오류")

    elif attack_completed:
        if type(attack_roll) is not int:
            errors.append("명중 판정 결과가 올바르지 않습니다.")

        elif not 1 <= attack_roll <= 20:
            errors.append("D20 주사위 결과 범위 오류")

    elif attack_roll is not None:
        errors.append("명중 판정 전에 결과가 존재합니다.")

    # 5. 피해량 판정 검증
    damage_completed = state.get(
        "damage_roll_completed", False
    )

    damage_roll = state.get("damage_roll")

    if type(damage_completed) is not bool:
        errors.append("피해량 판정 상태 형식 오류")

    elif damage_completed:

        if type(damage_roll) is not int:
            errors.append("피해량 판정 결과가 올바르지 않습니다.")

        elif damage_roll < 0:
            errors.append("피해량이 음수입니다.")

    elif damage_roll is not None:
        errors.append("피해량 판정 전에 결과가 존재합니다.")

    # 6. 검증 실패
    if errors:
        return ValidationResult(
            is_valid=False,
            reason="게임 상태 검증 실패",
            errors=errors,
            feedback="HP, 아이템 및 전투 판정 상태를 확인하세요."
        )

    # 7. 검증 성공
    return ValidationResult(
        is_valid=True,
        reason="게임 상태 검증 성공",
        errors=[],
        feedback=""
    )
