# 테스트 세트 평가 (golden_test.json: 개발셋과 겹치지 않는 합성 질문 120개, 12-14에 60개 추가)
# 최종 구성을 한 번만 재는 용도. 이 결과를 보고 설정을 고치면 테스트 세트도 개발셋이 돼 버림
from rulebook import config
from rulebook.eval import record


def exam(name, note=""):            # 테스트 세트로 평가 → (기록 한 줄, 직접 볼 문항). 끝나면 개발셋으로 되돌림
    before = config.DEV_NAME
    config.DEV_NAME = config.TEST_NAME
    try:
        return record.record(name, note)
    finally:
        config.DEV_NAME = before    # 중간에 멈춰도 다른 실험이 모르고 테스트 세트를 쓰지 않게
