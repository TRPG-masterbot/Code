# TRPG 마스터봇

D&D 룰북 + 시나리오를 근거로 진행하는 TRPG GM 챗봇.
VS Code + Colab 확장(GPU 런타임)으로 `main.ipynb`를 실행해요.

## 파트 · 담당

| 파트 | 폴더 | 담당 |
|---|---|---|
| 공통 | `common/` | 같이 |
| 룰북 RAG | `rulebook/` | 민관기 |
| 시나리오 RAG | `scenario/` | 김재혁 |
| 입력 | `inputs/` | 장우창 |
| 출력 | `outputs/` | 배준호 |

역할이 바뀌면 이 표만 고쳐요. 코드 위치는 그대로.

## 폴더

```
main.ipynb           설치 → 서버·모델 → 파트별 함수 부르기 (짧게 유지)
requirements.txt     팀 공통 패키지 (버전 고정)
common/
  config.py          서버 주소·모델·데이터 저장소 주소
  ollama.py          Ollama 서버 켜기·모델 받기
  data.py            데이터 저장소(TRPG-masterbot/data)에서 파일 받기
rulebook/            룰북 RAG
  config.py          룰북 설정값
  llm.py             LLM·임베딩 호출
  store.py           청크·임베딩·Chroma·BM25 준비 (load)
  titles.py          제목 다듬기·비교
  bm25.py            키워드 검색
  translate.py       한국어 질문 → 영어 검색어
  search.py          최종 검색 (6갈래 RRF)
  choose.py          근거 선택
  verify.py          근거 검증
  retry.py           재시도 검색 (가상 근거 글)
  graph.py           LangGraph 최종 함수 evidence(question)
  eval/              평가 전용 (게임 실행엔 안 씀): record.py 개발셋 평가·기록 · exam.py 테스트 세트
  DECISIONS.md       설정별 채택·기각 이유
  archive/           기각 후 지운 실험 코드·요약 (reranker.md)
  lab.ipynb          룰북 실험 노트북
scenario/            시나리오 RAG
  cards.py           카드 가져오기
  split.py           공개용 / GM 전용 나누기
  rules.py           검색 가능한 카드 거르기
  chunks.py          청크 만들기
  store.py           임베딩·Chroma 저장
  search.py          상태를 반영한 검색
inputs/              입력
  classify.py        입력 의도 분류
  search.py          두 RAG 통합 검색
  packet.py          LLM 전달 JSON
  supervisor.py      입력 → 전달 데이터 실행
outputs/             출력
  config.py          파일·모델 설정
  connect.py         입력 JSON 연결
  memory.py          대화 기억·프롬프트
  answer.py          LLM 호출·답변
  choices.py         다음 선택지
  app.py             출력 준비·게임 세션·웹 실행
  deploy.py          외부 주소 열기 (ngrok)
react/               기본 게임 화면 (src에서 개발하고 out에서 실행)
auth/                로그인 규칙 (비밀번호·토큰·가입·저장 흐름)
database/            SQL (db.py 입력 기록 · accounts.py 계정·토큰·저장)
web/                 게임 서버와 기본 HTML 화면
  server.py          HTTP 경로·화면 파일 전송·서버 실행
  service.py         게임 세션 서비스 (요청 ↔ 게임 진행)
  view.py            화면 표시용 이름표·변환
  auth.py            로그인 HTTP (/api/auth/*)
  index.html         화면 구조·도움말
  app.js             화면 갱신·입력·전투 표시
  style.css          화면 배치·색상
```

## 쓰는 법

- `main.ipynb`에서 공통·룰북·시나리오·입력·출력 준비를 순서대로 실행한 뒤 마지막 웹 실행 셀을 실행해요. 게임 화면은 웹 서버 하나로 열려요.
- 준비된 출력 연결은 `from web import server` → `server.launch(output_context)`로 재사용해요. 준비 없이 실행할 때는 `server.launch()`가 필요한 출력을 먼저 준비해요.
- 로컬에서 외부 공유 주소 없이 실행할 때는 `from outputs import app` → `app.launch(tunnel=False)`로 웹 주소를 열 수 있어요.
- 다른 파트 함수는 `from rulebook.graph import evidence`처럼 불러요.
- 설정은 모듈째 불러서 바꿔요: `from rulebook import config` → `config.MAX_RETRY = 0`
  (`from rulebook.config import *`로 가져오면 바꿔도 다른 파일에 반영 안 됨)
- 파일 이름을 파이썬 기본 모듈과 같게 짓지 않기 (`select.py`, `input.py`, `random.py` …)

## 약속

1. 자기 폴더만 고치기
2. `main.ipynb`, `common/`, `requirements.txt`는 고치기 전에 팀에 먼저 말하기
3. 작업 시작할 때 pull, 올리기 전에 pull
4. 노트북은 출력 지우고 커밋 (VS Code: `Clear All Outputs`)
5. 데이터·임베딩 같은 큰 파일은 data 저장소에 (한 파일 100MB 넘으면 push 막힘)
