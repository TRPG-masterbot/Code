# 번역 (한국어 질문 → 영어 검색어) (v1.9 Ex07)
# 번역①: 일반 번역 (예시 3개) / 번역②: 답이 될 룰북 항목 이름 최대 3개
import re

from rulebook.llm import ask


def clean(text):                    # 번역 결과 다듬기: '"Query: Poison中毒效果"\n설명...' → "Poison"
    text = text.strip().split("\n")[0]                        # 첫 줄만
    text = re.sub(r"^\s*query\s*:\s*", "", text, flags=re.I)  # 앞의 "Query:" 지우기
    text = re.sub(r"[぀-ヿ㐀-鿿가-힯]+", " ", text)   # 한자·일본어·한글 → 공백
    text = re.sub(r"\s+", " ", text)                          # 공백 여러 개 → 하나
    return text.strip().strip("\"'").strip()                 # 양 끝 따옴표 지우기


# ── 번역① : 일반 번역 (예시 3개) ──
REWRITE_TEMPLATE = """Convert the user's question about D&D 5.2 rules into a short English search query.
Use the official rule terms that the rulebook would use.
Keep every key part of the question: who or what it is about, and what the user wants to do or know.
Output only the query, nothing else.

Question: 숙련 보너스는 레벨마다 얼마야?
Query: Proficiency Bonus by character level

Question: 강을 헤엄쳐서 건너도 돼?
Query: Swimming rules

Question: 회피의 반지가 뭐야?
Query: Ring of Evasion

Question: {question}
Query:"""


def translate1(question):           # 번역① 일반 번역: "넘어지면 어떻게 돼?" → "Prone condition effects"
    prompt = REWRITE_TEMPLATE.format(question=question)
    return clean(ask(prompt))


# ── 번역② : 답이 될 룰북 항목 이름 최대 3개 ──
REWRITE2 = """Name the D&D 5.2 rulebook entries that could answer the user's question:
the rule, action, condition, spell, class feature, item, or creature, written as its heading in the rulebook.
Give up to 3 names on one line, separated by commas, most likely first. Output only the names, nothing else.

Question: {q}
Names:"""


def translate2(question):           # 번역② 룰북 항목 이름: "넘어지면 어떻게 돼?" → "Prone, Knocked Prone, Stand Up"
    prompt = REWRITE2.format(q=question)
    return clean(ask(prompt))
