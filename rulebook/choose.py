# 근거 선택 (v1.9 Ex12)
# 파일 이름을 select.py로 하면 파이썬 기본 모듈 select와 겹쳐서 choose.py
import re

from rulebook import config
from rulebook.llm import ask3

SELECT_TEMPLATE = """다음은 D&D 규칙 질문과 후보 근거입니다. 질문에 직접 답하는 근거의 번호 하나만 고르세요.
- 질문이 묻는 규칙 자체를 설명하는 근거를 고르세요. 이름만 비슷하거나 예시로 지나가듯 언급되는 근거는 고르지 마세요.
- 여러 규칙을 묶어 소개하는 상위 항목보다, 질문이 가리키는 구체적인 규칙 하나를 설명하는 근거를 고르세요.
- 숫자 하나만 출력하세요.

### 질문
{question}
{hint}
### 후보 근거
{cands}

### 번호"""


def select(question, found, texts):     # 후보 중 질문에 맞는 근거 번호 (1부터): LLM 답 "3번입니다" → 3
    lines = []                          # 후보마다 "[번호] 제목 (장): 본문 앞 300자" 한 줄씩
    for n, c in enumerate(found, 1):
        preview = c["text"][:config.SELECT_CHARS].replace("\n", " ")
        title = c["meta"]["title"]
        if config.SELECT_CHAPTER:       # 장 이름: 상태(Rules Glossary)·주문(Spells)·물건(Magic Items) 구분용
            title = f"{title} ({c['meta']['h1']})"
        lines.append(f"[{n}] {title}: {preview}")
    cands = "\n".join(lines)

    hint = ""
    if config.SELECT_HINT:              # 번역②: 후보를 보기 전에 질문만 보고 추정한 룰북 항목
        hint = f"(질문만 보고 추정한 룰북 항목: {texts[2]})\n"

    out = ask3(SELECT_TEMPLATE.format(question=question, hint=hint, cands=cands))
    m = re.search(r"\d+", out)
    n = int(m.group()) if m else 1      # 숫자가 없으면 검색 1등

    if 1 <= n <= len(found):
        return n
    return 1
