# Input Pipeline

## 파일 구조

```text
inputs/
├── Regex.py       # 정규 표현식
├── Keyword.py     # 가중치 키워드 검색
├── Example.py     # 의도별 예시 문장
├── Vector.py      # 의도별 벡터 검색
├── Purpose.py     # 사용자 입력 목적 분석
├── Hybrid.py      # 하이브리드 점수 결합 및 RAG 경로 결정
├── Search.py      # 두 RAG 통합 검색
├── Packet.py      # LLM 전달 데이터 생성
├── Pipeline.py    # 전체 입력 파이프라인 실행
└── ReadME.md      # 입력 모듈 설명
```

---

## 실행 흐름

```mermaid
flowchart TD
    A["main.ipynb"] --> B["모델 및 RAG 초기화"]
    B --> C["사용자 입력"]

    C --> D["I1. 정규 표현식"]
    C --> E["I2. 가중치 키워드 검색"]
    C --> F["I3. 의도별 벡터 검색"]
    C --> G["사용자 입력 목적 분석"]

    D --> H["I4. 하이브리드 점수 결합"]
    E --> H
    F --> H
    G --> H

    H --> I["RAG 검색 경로 결정"]

    I --> J["Rule RAG"]
    I --> K["Scenario RAG"]

    J --> L["I5. 두 RAG 통합 검색"]
    K --> L

    L --> M["I6. LLM 전달 데이터"]
    M --> N["I7. 전달 데이터 확인"]
    N --> O["출력 모듈"]

    style A fill:#263D59,color:#fff
    style H fill:#DCE8F8,color:#172B4D
    style J fill:#DCEFE3,color:#234D36
    style K fill:#FBEBD5,color:#805521
    style M fill:#DCE8F8,color:#172B4D
    style O fill:#263D59,color:#fff
```

---

## 하이브리드 가중치

| 분석 방식 | 가중치 |
| --- | :---: |
| 정규 표현식 | 0.15 |
| 가중치 키워드 검색 | 0.30 |
| 의도별 벡터 검색 | 0.40 |
| 사용자 입력 목적 분석 | 0.15 |
| **합계** | **1.00** |

- 임베딩 모델: `intfloat/multilingual-e5-small`
- 벡터 데이터베이스: ChromaDB
- 유사도 계산: Cosine Similarity
- 벡터 유사도 임계값: `0.75`
- 의도별 예시 문장: 총 72개

## 실행 예시

**사용자 입력**

> 고블린에게 검으로 공격하겠다.

**의도 분류 결과 예시**

```json
{
    "player_input": "고블린에게 검으로 공격하겠다.",
    "user_intent": "combat_action",
    "intent": "both",
    "use_rule": true,
    "use_scenario": true
}
```

## 개발 환경

| 항목 | 사용 기술 |
| --- | --- |
| Language | Python |
| IDE | Visual Studio Code |
| Runtime | Google Colab |
| Embedding | Sentence Transformers |
| Vector Database | ChromaDB |
| Vector Calculation | NumPy |
| Version Control | GitHub |

## 업데이트 과정

2026_12_09 : VS Code 통합용 코드 변환