# 재시도 검색 (가상 근거 글) (v1.9 Ex15)
# 검증에서 후보가 모두 떨어지면 처음과 다른 방식으로 한 번 더 검색해요.
# 같은 번역으로 다시 찾으면 같은 후보만 나오니까, 룰북에 있을 법한 짧은 영어 글(가상 근거)을 쓰게 하고
# 그 글과 비슷한 청크를 찾아요 (HyDE). 이미 검증한 규칙은 빼고 새 후보만 넘겨요.
import re

from rulebook import config
from rulebook.llm import ask
from rulebook.search import semantic, keyword, merge
from rulebook.store import place

HYDE_TEMPLATE = """Write a short passage (2-3 sentences) that would appear in the D&D 5.2 rulebook and answer the user's question.
Use the rulebook's official terms for rules, actions, conditions, spells, items, and creatures.
Output only the passage, in English.

Question: {question}
Passage:"""


def hyde(question):                 # 질문 → 룰북에 있을 법한 영어 글 (가상 근거)
    text = ask(HYDE_TEMPLATE.format(question=question), "재시도")
    text = re.sub(r"[぀-ヿ㐀-鿿가-힯]+", " ", text)   # 한자·일본어·한글 → 공백
    return re.sub(r"\s+", " ", text).strip()


def research(passage, tried, k=None):      # 가상 근거 글로 다시 검색 → 아직 검증 안 한 규칙 k개
    if k is None:
        k = config.TOP_K
    lists = [
        semantic(passage, config.RETRY_POOL),       # 임베딩: 가상 근거 글
        keyword(passage, config.RETRY_POOL),        # 키워드: 가상 근거 글
    ]
    merged = merge(lists, config.RETRY_WEIGHTS, config.RETRY_POOL)

    found = []
    for c in merged:
        if place(c) in tried:                # 이미 검증한 규칙은 빼기
            continue
        found.append(c)
        if len(found) == k:
            break
    return found
