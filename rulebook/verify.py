# 근거 검증 (v1.9 Ex14)
import re

from rulebook import config
from rulebook.llm import ask3, pool
from rulebook.store import expand, place
from rulebook.titles import norm

VERIFY_TEMPLATE = """다음 D&D 규칙 질문과 근거입니다. 이 근거를 읽고 질문에 답할 수 있으면 '예', 다른 규칙을 설명하고 있어서 답할 수 없으면 '아니오'라고만 답하세요.
질문은 한국어, 근거는 영어예요. 질문에 쓴 말과 근거의 이름이 달라도 같은 규칙이면 '예'예요.
근거가 다른 규칙을 설명하면서 질문의 규칙을 지나가듯 언급만 하면 '아니오'예요.

### 질문
{question}
(영어 검색어: {translation})

### 근거
{title}: {text}

### 답 (예/아니오)"""

# 선택 단계가 고른 후보 검증용: '아니오' 조건을 뺀 판 (12-14 실험33·34: 정답 근거 114 → 119, 다른 근거 11 → 10)
# 고르지 않은 나머지 후보는 위의 엄격한 판 그대로 (둘 다 이 판으로 하면 다른 근거 +1)
PICK_TEMPLATE = """다음 D&D 규칙 질문과 근거입니다. 이 근거를 읽고 질문에 답할 수 있으면 '예', 아니면 '아니오'라고만 답하세요.
질문은 한국어, 근거는 영어예요. 질문에 쓴 말과 근거의 이름이 달라도 같은 대상이면 '예'예요.

### 질문
{question}
(영어 검색어: {translation})

### 근거
{title}: {text}

### 답 (예/아니오)"""


def verify(question, chunk, translation, template=None):   # LLM 검증: 근거가 질문에 맞으면 True ("**예**" → True)
    if template is None:
        template = VERIFY_TEMPLATE      # 기본은 엄격한 판 (노트북에서 바꾼 값도 반영)
    prompt = template.format(question=question, translation=translation,
                             title=chunk["meta"]["title"],
                             text=chunk["text"][:config.RULE_CHARS])
    out = ask3(prompt)
    out = re.sub(r"[\s\*'\"]", "", out)               # 공백·별표·따옴표 지우기
    return out.startswith(("예", "네", "yes", "Yes"))


def match(texts, chunk):            # 근거 제목이 번역① 안에 있는지 (단어 끝 변화 허용): "Surprise" in "Surprised creature" → True
    t = norm(chunk["meta"]["title"])
    end = r"(s|es|d|ed|ing)?" if config.MATCH_ENDING else ""      # 끄면 기본 프로젝트처럼 제목 그대로만
    if re.search(r"\b" + re.escape(t) + end + r"\b", texts[1].lower()):
        return True
    return False


def verify2(question, chunk, texts):    # 고른 근거 통과 여부: 제목이 번역①에 있으면 바로 통과, 아니면 LLM 검증 (고른 후보용 판)
    return match(texts, chunk) or verify(question, chunk, texts[1], PICK_TEMPLATE)


def pick(question, found, texts, n):    # 고른 근거부터 검증 → 처음 통과한 번호 (모두 실패면 None)
    seen = set()                        # 이미 검증한 규칙
    # 1단계: 고른 근거(원본 전체)부터 검증
    if n is not None and 1 <= n <= len(found):
        seen.add(place(found[n - 1]))
        if verify2(question, expand(found[n - 1]), texts):
            return n

    # 2단계: 아직 안 본 규칙만 모아서 동시에 검증, 검색 순위가 높은 것부터 확인
    # 여기서는 제목 바로 통과를 안 씀 (LLM 검증만): 고르지 않은 후보가 제목만 같아서 통과하던 것 막기 (#19, 다른 근거 21 → 13)
    others = []
    for i in range(1, len(found) + 1):
        p = place(found[i - 1])
        if p in seen:
            continue
        seen.add(p)
        others.append(i)

    jobs = []
    for i in others:
        jobs.append(pool.submit(verify, question, expand(found[i - 1]), texts[1]))

    for i, job in zip(others, jobs):
        if job.result():
            return i
    return None
