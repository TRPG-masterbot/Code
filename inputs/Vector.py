## 벡터 기반 의도 검색

import numpy as np

# 예시 문장 import
from .Example import (
  INTENT_EXAMPLES,
  EXTRA_INTENT_EXAMPLES
)


def initialize_intent_index(model, client):

  global INTENT_EXAMPLES_V2
  global intent_docs_v2, intent_metas_v2, intent_ids_v2
  global intent_model, intent_vectors_v2
  global intent_collection_v2, INTENT_MATRIX_V2

  ## 임베딩 및 벡터 데이터베이스 생성

  # 예시 문장 전체 가져오기
  INTENT_EXAMPLES_V2 = {
    intent: list(dict.fromkeys(   # 각 문장을 딕셔너리의 Key로 변환 / 중복 문장 제거
      examples    # 전체 예시 문장
      + EXTRA_INTENT_EXAMPLES.get(intent, [])
    ))
    for intent, examples in INTENT_EXAMPLES.items()
  }

  # 저장할 리스트 초기화
  intent_docs_v2 = []
  intent_metas_v2 = []
  intent_ids_v2 = []

  # 의도 별 예시 문장 하나씩 가져오기
  for intent, examples in INTENT_EXAMPLES_V2.items():
    for idx, example in enumerate(examples):
      intent_docs_v2.append(example)    # 문장 및 메타 데이터 저장
      intent_metas_v2.append({
        "intent": intent
      })
      # 고유 ID 생성
      intent_ids_v2.append(
        f"{intent}_{idx}"
      )

  intent_model = model    # 임베딩 모델 연결
  intent_vectors_v2 = intent_model.encode(    # 예시 문장 임베딩
    [
      "passage: " + doc   # 비교 대상 문장 접두사 추가
      for doc in intent_docs_v2
    ],
    normalize_embeddings = True,    # 문장을 임베딩 벡터로 변환
    show_progress_bar = True    # 벡터의 L2 크기를 1로 정규화
  )

  # ChromaDB 컬렉션 생성
  intent_collection_v2 = client.get_or_create_collection(
    name = "intent_examples_v2",
    metadata = {
      "hnsw:space": "cosine"    # 코사인 거리 기반 검색 설정
    }
  )

  # 벡터 데이터 저장
  intent_collection_v2.upsert(    # 새로운 ID 삽입 / 기존 ID 갱신
    ids = intent_ids_v2,    # 문장 별 고유 ID
    documents = intent_docs_v2,   # 문장 원본
    embeddings = intent_vectors_v2.tolist(),    # 임베딩 벡터
    metadatas = intent_metas_v2   # 의도 정보
  )

  # 임베딩 행렬 생성
  INTENT_MATRIX_V2 = np.asarray(    # 입력 데이터를 NumPy 배열로 변환
    intent_vectors_v2,
    dtype = np.float32
  )


## 벡터 기반 검색 함수
def intent_vector_search_v2(query):
  query_vector = intent_model.encode(
    "query: " + query,    # 사용자 입력 접두사 추가
    normalize_embeddings=True
  )
  query_vector = np.asarray(    # 사용자 입력 벡터를 NumPy 배열로 변환
    query_vector,
    dtype=np.float32
  )

  # 유사도 계산
  similarities = (
    INTENT_MATRIX_V2 @ query_vector   # 벡터의 내적
  )
  best_results = {}

  for idx, similarity in enumerate(similarities):
    intent = intent_metas_v2[idx]["intent"]   # 해당 문장의 입력 의도 확인
    score = float(similarity)   # 유사도 : NumPy 숫자 자료형 -> Python 기본 실수형 변환

    # 최고 유사도 비교
    if (
      intent not in best_results    # 해당 의도가 아직 딕셔너리에 존재 X
      or score > best_results[intent]["score"]    # 새로 계산한 유사도가 기존 최고 유사도보다 높음
    ):
      # 결과 갱신
      best_results[intent] = {
        "intent": intent,
        "matched_text": intent_docs_v2[idx],
        "score": score
      }

  return sorted(
    best_results.values(),
    key=lambda x: x["score"],
    reverse=True
  )