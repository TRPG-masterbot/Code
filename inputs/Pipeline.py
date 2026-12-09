## 모든 파일들을 실행하는 슈퍼바이저 파일 작성
import sys
import json
from pathlib import Path

from .Search import search_rag
from .Packet import build_llm_handoff

# [결합] 경로 설정 · 모듈 import · RAG 초기화(load)는 노트북 위쪽 셀에서 이미 함

# 게임 상태
def create_game_state():

    return {
        "scene": 1,
        "cls": "fighter",
        "flags": set(),
        "visited": {"village_square"}
    }


# 검색 실행
def run_game():


    game_state = create_game_state()

    print("\n===== TRPG Dual RAG 테스트 =====")
    print("종료하려면 exit를 입력하세요.")

    while True:

        query = input("\n플레이어 행동: ").strip()

        if query.lower() == "exit":
            print("테스트 종료")
            break

        if not query:
            print("행동을 입력해주세요.")
            continue

        try:
            result = search_rag(
                query=query,
                state=game_state,
                k=3
            )
            payload = build_llm_handoff(
            search_result=result,
            game_state=game_state
            )

            print("\n===== LLM 전달 데이터 =====")

            print(json.dumps(
                payload,
                ensure_ascii=False,
                indent=2
            ))

        except Exception as e:
            print("검색 중 오류:", e)


# run_game()