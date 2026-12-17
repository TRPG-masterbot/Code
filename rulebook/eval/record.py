# 채점 · 평가 · 기록 (v1.9 Ex03 · Ex04 · Ex18)
import os
import math
import json
import time
import subprocess
from collections import Counter
import pandas as pd
from tqdm import tqdm               # 글자 막대 (VS Code + Colab에서는 위젯 막대가 안 움직임)


from common import data
from common import config as base
from rulebook import config, store
from rulebook import llm          # 호출 수는 llm.CALLS로 모듈째 읽기 (llm.py가 다시 불려도 옛 값에 묶이지 않게)
from rulebook.llm import ask3
from rulebook.titles import norm, hit
from rulebook.graph import app


# ── 채점 ──

def wants(item):                    # 정답을 항상 리스트로: "Prone" → ["Prone"], None → []
    want = item["want"]
    if want is None:
        return []
    if isinstance(want, str):
        return [want]
    return want


def rank(found, item):              # 정답 등수 (없으면 None) + 후보 제목 목록
    titles = [c["meta"]["title"] for c in found]
    for i, title in enumerate(titles):
        if any(hit(title, w) for w in wants(item)):
            return i + 1, titles
    return None, titles


def counts(ranks):                  # 순위 목록 → (1등, 3등 안, 5등 안) 개수
    top1 = sum(1 for r in ranks if r == 1)
    top3 = sum(1 for r in ranks if r is not None and r <= 3)
    top5 = sum(1 for r in ranks if r is not None)
    return (top1, top3, top5)


def report(ranks):                  # 개수 · % · MRR 한 줄 출력
    n = len(ranks)
    top1, top3, top5 = counts(ranks)
    mrr = sum(1 / r for r in ranks if r) / n    # MRR: 정답 순위의 역수 평균 (모두 1등이면 1.0)
    print(f"1등 {top1} ({top1 / n:.1%}) | 3등 안 {top3} ({top3 / n:.1%}) | "
          f"5등 안 {top5} ({top5 / n:.1%}) | MRR {mrr:.3f} | {n}문항")


def judge(e, item):                 # evidence 결과 판정 → 정답 근거 / 다른 근거 / 거절 / 거절(맞음) / 통과(틀림)
    if item["want"] is None:        # 답이 없는 질문
        return "거절(맞음)" if e["status"] == "refuse" else "통과(틀림)"
    if e["status"] == "refuse":
        return "거절"
    if any(hit(e["title"], w) for w in wants(item)):
        return "정답 근거"
    return "다른 근거"


def scores(normal, refusal):
    right = normal["정답 근거"]
    given = right + normal["다른 근거"] + refusal["통과(틀림)"]     # 근거를 낸 전체 (거절 제외)
    total = sum(normal.values())                                 # 답 있는 질문 수
    p = right / given if given else 0.0
    r = right / total if total else 0.0
    f = 2 * p * r / (p + r) if p + r else 0.0
    return p, r, f


def ndcg(found, item, k=5):             # NDCG@k: 정답을 위에서, 여러 개 찾을수록 높음 (1.0 최고)
    want = wants(item)
    seen = set()                        # 같은 정답이 두 번 나와도 한 번만 점수 (긴 규칙은 청크가 여러 개)
    dcg = 0.0
    for i, c in enumerate(found[:k]):
        for w in want:
            if w not in seen and hit(c["meta"]["title"], w):
                seen.add(w)
                dcg += 1 / math.log2(i + 2)
                break
    best = sum(1 / math.log2(i + 2) for i in range(min(len(want), k)))
    return dcg / best if best else 0.0

# ── 질문 세트 ──

def questions():                    # 개발 질문 세트 읽기 + 정답 제목이 룰북에 있는지 검사
    path = os.path.join(base.LOCAL, config.DEV_NAME)
    if not os.path.exists(path):
        print("질문 세트 없음:", path)
        return []
    devset = json.load(open(path, encoding="utf-8"))
    answerable = [g for g in devset if g["want"] is not None]
    print("devset:", len(devset), "문항 | 답 있음", len(answerable), "| 답 없음", len(devset) - len(answerable))

    # 정답지의 정답 제목이 룰북 청크에 실제로 있는지 검사 (오타가 있으면 영원히 0점)
    known = {norm(c["meta"]["title"]) for c in store.rulechunks}
    miss = []
    for g in devset:
        for w in wants(g):
            if norm(w) not in known:
                miss.append(w)
    print("룰북에 없는 정답 제목:", miss if miss else "없음")
    return devset


def tabletitles():                  # 표가 들어간 규칙 제목 (rules.jsonl의 meta "table"로 자동 판단, 사람이 고르지 않음)
    path = os.path.join(base.LOCAL, config.TABLE_NAME)
    titles = []
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            c = json.loads(line)
            if "table" in c["meta"]:
                titles.append(c["meta"]["title"])
    return titles


def istable(item, titles):          # 정답 규칙에 표가 들어 있는 질문인지
    for w in wants(item):
        for t in titles:
            if hit(t, w):
                return True
    return False


def gpumemory():                    # 지금 GPU 메모리 사용량 (MB, GPU가 없으면 None)
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True).stdout.strip()
    except FileNotFoundError:       # GPU 없는 런타임에는 nvidia-smi가 없음
        return None
    if not out:
        return None
    return int(out.splitlines()[0])


def settings():                     # 이번 평가의 룰북 설정 전체 (config의 대문자 값, 키 이름만 있는 KEY_NAME 포함) → JSON 글
    values = {}
    for key in dir(config):
        if key.isupper():
            values[key] = getattr(config, key)
    values["EMBED_MODEL"] = base.EMBED_MODEL        # 임베딩 모델은 common/config.py에 있음
    return json.dumps(values, ensure_ascii=False, default=str)


def commit():                       # 지금 코드의 커밋 번호 (+ 커밋 안 한 수정이 있으면 "+수정"), git이 없으면 None
    here = os.path.dirname(os.path.abspath(__file__))
    try:
        out = subprocess.run(["git", "-C", here, "rev-parse", "--short", "HEAD"],
                             capture_output=True, text=True).stdout.strip()
        dirty = subprocess.run(["git", "-C", here, "status", "--porcelain", "--", ".."],
                               capture_output=True, text=True).stdout.strip()
    except FileNotFoundError:
        return None
    if not out:
        return None
    if dirty:
        return out + "+수정"
    return out


def gpuname():                      # GPU 종류 (T4·L4 시간이 섞이지 않게, GPU가 없으면 None)
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
                             capture_output=True, text=True).stdout.strip()
    except FileNotFoundError:       # GPU 없는 런타임에는 nvidia-smi가 없음
        return None
    if not out:
        return None
    return out.splitlines()[0]


# ── 평가 · 기록 ──

def tokens(n):                      # 단계별 질문당 호출·입력 토큰·출력 토큰·프롬프트 글자 수 출력 (상용 모델 비용 어림용)
    print("[토큰] 질문당 | 단계: 호출 · 입력 토큰 · 출력 토큰 · 프롬프트 글자")
    stages = []
    for k in llm.TOKENS:
        stage = k.rsplit(" ", 1)[0]
        if stage not in stages:
            stages.append(stage)
    total = [0, 0, 0, 0]
    for stage in stages:
        row = [llm.TOKENS[f"{stage} {x}"] / n for x in ["호출", "입력", "출력", "글자"]]
        total = [a + b for a, b in zip(total, row)]
        print(f"  {stage:6}: {row[0]:.2f}번 · {row[1]:6.0f} · {row[2]:4.0f} · {row[3]:6.0f}")
    print(f"  {'합계':6}: {total[0]:.2f}번 · {total[1]:6.0f} · {total[2]:4.0f} · {total[3]:6.0f}")


def record(name, note=""):          # 개발셋 평가 → 출력 + 기록 파일에 한 줄 → (기록 한 줄, 직접 볼 문항)
    store.ready()                                      # 룰북 준비 (안 됐으면)
    names = []                                         # 평가용 파일 중 아직 안 받은 것만
    for file in [config.DEV_NAME, config.TABLE_NAME]:
        if not os.path.exists(os.path.join(base.LOCAL, file)):
            names.append(file)
    data.fetch(config.FOLDER, names)
    devset = questions()
    titles = tabletitles()
    print("표가 들어간 규칙 제목:", len(titles))

    ask3("안녕")                                       # 워밍업: 모델을 먼저 올려 둠 (시간에서 빠지게)
    llm.CALLS.clear()                                  # 호출 수는 평가 동안만 셈
    llm.TOKENS.clear()                                 # 단계별 토큰도

    normal = Counter()          # 답 있는 질문: 정답 근거 / 다른 근거 / 거절
    refusal = Counter()         # 답 없는 질문: 거절(맞음) / 통과(틀림)
    tables = Counter()          # 표 질문 판정
    ranks = []                  # 검색 순위 (답 있는 질문만)
    gains = []                  # NDCG@5 (답 있는 질문만)
    tableranks = []             # 표 질문 검색 순위
    problems = []               # 직접 볼 문항
    bytype = {}                 # 질문 종류별 판정
    retried = 0                 # 재시도까지 간 질문 수
    rescued = 0                 # 재시도로 통과한 질문 수

    start = time.time()
    for g in tqdm(devset):
        state = app.invoke({"question": g["q"]})       # 검색 후보까지 받으려고 상태 전체
        e = state["result"]
        result = judge(e, g)

        if g["want"] is None:                          # 답 없는 질문은 검색 채점에서 뺌
            refusal[result] += 1
        else:
            normal[result] += 1
            r, _ = rank(state["first"], g)             # 검색 순위는 첫 검색 후보로 (재시도 후보 X)
            ranks.append(r)
            gains.append(ndcg(state["first"], g))
            if istable(g, titles):
                tables[result] += 1
                tableranks.append(r)

        kind = g.get("type", "기존")
        if kind not in bytype:
            bytype[kind] = Counter()
        bytype[kind][result] += 1

        if e.get("tries"):
            retried += 1
            if e["status"] == "ok":
                rescued += 1

        if result not in ("정답 근거", "거절(맞음)"):
            problems.append((result, g["q"], g["want"], e.get("title") or e.get("candidates")))
    sec = (time.time() - start) / len(devset)

    top1, top3, top5 = counts(ranks)
    mrr = sum(1 / r for r in ranks if r) / len(ranks)
    p, r, f = scores(normal, refusal)
    row = {
        "날짜": time.strftime("%Y-%m-%d %H:%M"),
        "이름": name,
        "메모": note,
        "질문 세트": config.DEV_NAME,                 # 개발셋·테스트 세트 기록이 섞이지 않게
        "청크": config.CHUNK_NAME,
        "모델": config.GEMINI_MODEL if config.LLM == "gemini" else base.GEN_MODEL,
        "GPU": gpuname(),
        "1등": top1, "3등 안": top3, "5등 안": top5, "MRR": round(mrr, 3),
        "정답 근거": normal["정답 근거"], "다른 근거": normal["다른 근거"], "거절": normal["거절"],
        "거절(맞음)": refusal["거절(맞음)"], "통과(틀림)": refusal["통과(틀림)"],
        "precision": round(p, 3), "recall": round(r, 3), "F1": round(f, 3),
        "NDCG@5": round(sum(gains) / len(gains), 3),
        "표 질문": len(tableranks),
        "표 1등": counts(tableranks)[0],
        "표 정답 근거": tables["정답 근거"],
        "재시도 상한": config.MAX_RETRY,
        "재시도": retried,
        "재시도 통과": rescued,
        "질문당 초": round(sec, 2),
        "번역 호출": llm.CALLS["번역"],
        "재시도 호출": llm.CALLS["재시도"],                  # HyDE 가상 근거 (12-11 전 기록은 번역 호출에 섞여 있음)
        "선택·검증 호출": llm.CALLS["선택·검증"],
        "임베딩 호출": llm.CALLS["임베딩"],
        "질문당 입력 토큰": round(sum(v for k, v in llm.TOKENS.items() if k.endswith(" 입력")) / len(devset)),
        "질문당 출력 토큰": round(sum(v for k, v in llm.TOKENS.items() if k.endswith(" 출력")) / len(devset)),
        "GPU MB": gpumemory(),
        "커밋": commit(),                                  # 이 점수를 낸 코드
        "설정": settings(),                                # 이 점수를 낸 설정 전체 (JSON)
    }

    # 출력 (예전 실험1과 같은 모양)
    print("[검색]")
    report(ranks)
    n = sum(normal.values())
    print(f"[답 있는 질문] 정답 근거 {normal['정답 근거']} ({normal['정답 근거'] / n:.1%}) / "
          f"다른 근거 {normal['다른 근거']} / 거절 {normal['거절']}")
    print(f"[답 없는 질문] 거절(맞음) {refusal['거절(맞음)']} / 통과(틀림) {refusal['통과(틀림)']}")
    print(f"[근거] precision {p:.1%} / recall {r:.1%} / F1 {f:.1%} | NDCG@5 {row['NDCG@5']:.3f}")
    print(f"[표 질문 {len(tableranks)}개] 1등 {row['표 1등']} / 정답 근거 {row['표 정답 근거']}")
    print(f"[재시도] {retried}개 질문 → {rescued}개 통과 (상한 {config.MAX_RETRY}번)")
    print(f"질문당 {sec:.2f}초 | 호출 번역 {llm.CALLS['번역']} · 재시도 {llm.CALLS['재시도']} · 선택·검증 {llm.CALLS['선택·검증']} · 임베딩 {llm.CALLS['임베딩']} | GPU {row['GPU MB']} MB")

    tokens(len(devset))
    print("[종류별]")
    for kind, c in bytype.items():
        print(" ", kind, dict(c))

    # 기록 파일에 한 줄 추가
    path = os.path.join(base.LOCAL, config.LOG_NAME)
    if os.path.exists(path):
        log = pd.read_csv(path)
    else:
        log = pd.DataFrame()
    log = pd.concat([log, pd.DataFrame([row])], ignore_index=True)
    log.to_csv(path, index=False, encoding="utf-8-sig")   # utf-8-sig: 엑셀에서 한글이 안 깨짐
    print("기록 저장:", path, f"({len(log)}줄)")

    return row, problems
