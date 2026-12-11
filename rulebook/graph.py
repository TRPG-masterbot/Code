# 최종 함수 (LangGraph) (v1.9 Ex16 · Ex17)
# 질문 → 검색 → 근거 선택 → 검증 → 근거 or (재시도 → 근거 선택 → 검증) or 거절
# 다른 파트는 evidence(question) 하나만 부르면 됨
from typing import TypedDict
from langgraph.graph import StateGraph, START, END

from rulebook import config, store      
from rulebook.search import retrieve
from rulebook.choose import select
from rulebook.verify import pick
from rulebook.retry import hyde, research
from rulebook.store import expand, heading, content, place

class State(TypedDict, total=False):    # 노드끼리 주고받는 값
    question: str                       # 질문
    found: list                         # 검색 후보 5개
    texts: list                         # [원문, 번역①, 번역②]
    n: int                              # 고른 번호 → 검증 후 통과한 번호 (모두 실패면 None)
    result: dict                        # 최종 결과
    first: list                         # 첫 검색 후보 (거절할 때 보여 줌)
    tries: int                          # 재시도한 횟수
    tried: list                         # 이미 검증한 규칙 (제목, 쪽)
    passage: str                        # 재시도에 쓴 가상 근거 글


def rulesearch(state):      # 노드: 룰북 검색 (번역 2종 + 6갈래 검색 → 후보 5개)
    store.ready()           # 첫 질문이면 룰북 준비부터
    found, texts = retrieve(state["question"])
    return {"found": found, "texts": texts, "first": found}


def choose(state):          # 노드: 후보 중 근거 번호 고르기
    if not state["found"]:  # 재시도에서 새 후보가 없으면 고를 것도 없음
        return {"n": None}
    n = select(state["question"], state["found"], state["texts"])
    return {"n": n}


def check(state):           # 노드: 고른 근거부터 검증 (실패하면 나머지 동시 검증)
    n = pick(state["question"], state["found"], state["texts"], state["n"])
    return {"n": n}


def route(state):           # 검증 결과 → 통과 / 재시도 / 거절
    if state["n"] is not None:
        return "accept"
    if state.get("tries", 0) < config.MAX_RETRY:       # 재시도 횟수 상한
        return "retry"
    return "refuse"


def retry(state):           # 노드: 다른 방식(가상 근거 글)으로 다시 검색 → 아직 안 본 규칙만 새 후보로
    tried = list(state.get("tried", []))
    for c in state["found"]:
        tried.append(place(c))
    passage = state.get("passage") or hyde(state["question"])    # 가상 근거 글은 한 번만 만듦
    found = research(passage, set(tried))
    return {"found": found, "tried": tried, "passage": passage, "tries": state.get("tries", 0) + 1}


def accept(state):          # 노드: 검증된 근거를 GM에게 넘길 모양으로
    c = expand(state["found"][state["n"] - 1])     # 나뉜 청크면 원본 전체
    result = {
        "status": "ok",
        "title": c["meta"]["title"],
        "page": c["meta"]["page"],
        "path": heading(c),                        # 장 > 절 > 제목
        "text": content(c),                        # 영어 본문 (GM 프롬프트에 넣을 근거)
        "picked": state["n"],                      # 후보 중 몇 번째였는지
        "queries": state["texts"][1:],             # [번역①, 번역②]
        "tries": state.get("tries", 0),            # 재시도 횟수 (0이면 첫 검색에서 통과)
    }
    return {"result": result}


def refuse(state):          # 노드: 거절 (검색 후보 3개와 번역만 남김)
    candidates = []
    for x in state["first"]:                      # 첫 검색 후보에서 서로 다른 규칙 3개 (긴 규칙의 조각이 겹치지 않게)
        p = place(x)
        if p not in candidates:
            candidates.append(p)
        if len(candidates) == 3:
            break
    result = {
        "status": "refuse",
        "candidates": candidates,
        "queries": state["texts"][1:],
        "tries": state.get("tries", 0),
    }
    return {"result": result}


# 노드 등록 → 연결 → 컴파일
graph = StateGraph(State)
graph.add_node("search", rulesearch)
graph.add_node("choose", choose)
graph.add_node("check", check)
graph.add_node("accept", accept)
graph.add_node("refuse", refuse)
graph.add_node("retry", retry)

graph.add_edge(START, "search")
graph.add_edge("search", "choose")
graph.add_edge("choose", "check")
graph.add_conditional_edges("check", route, ["accept", "retry", "refuse"])
graph.add_edge("retry", "choose")                 # 재시도 → 다시 고르고 검증
graph.add_edge("accept", END)
graph.add_edge("refuse", END)

app = graph.compile()


def evidence(question):     # 질문 → 룰북 근거 (GM이 부르는 함수): {"status": "ok", "title": ..., "text": ...} 또는 {"status": "refuse", ...}
    try:
        state = app.invoke({"question": question})
    except Exception as err:                       # Ollama 끊김·타임아웃 등: 챗봇이 죽지 않게 거절로 돌려줌
        print("룰북 검색 오류:", repr(err))
        return {"status": "refuse", "candidates": [], "queries": [], "tries": 0, "error": repr(err)}
    return state["result"]


def show(question):         # 근거를 화면에 출력 (개발 확인용)
    e = evidence(question)

    if e["status"] == "refuse":
        print("답을 못 찾았어요.")
        print(" 후보:", e["candidates"], "   번역:", e["queries"])
        return e

    print(f"출처: {e['title']} p.{e['page']} ({e['path']})")
    print("근거:", e["text"][:600])
    return e
