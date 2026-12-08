# 제목 다듬기·비교 (v1.9 Ex02)
import re


def norm(title):                                    # 제목 다듬기 (꼬리표 제거 + 소문자)
    title = re.sub(r"\s*\[[^\]]*\]$", "", title)    # "Prone [Condition]" → "Prone"
    title = re.sub(r"\s*\([^)]*\)$", "", title)     # "Hide (Action)"     → "Hide"
    title = title.replace("’", "'")                 # "Monk’s Focus"      → "Monk's Focus"
    title = re.sub(r"^Level \d+:\s*", "", title)    # "Level 5: Extra Attack" → "Extra Attack"
    return title.strip().lower()


def stem(title):                                    # 단수/복수 차이 없애기: "Opportunity Attacks" → "opportunity attack"
    return re.sub(r"s\b", "", norm(title))


def hit(title, want):                               # 정답인지 (단수/복수 차이 무시)
    return stem(title) == stem(want)
