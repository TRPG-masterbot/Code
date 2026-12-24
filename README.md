# TRPG 마스터봇

D&D 룰북 + 시나리오를 근거로 진행하는 TRPG GM 챗봇.
VS Code + Colab 확장(GPU 런타임)으로 `main.ipynb`를 실행해요.

## 파트 · 담당

| 파트 | 폴더 | 담당 |
|---|---|---|
| 공통 | `common/` | 같이 |
| 룰북 RAG | `rulebook/` | 민관기 |
| 시나리오 RAG | `scenario/` | 김재혁 |
| 입력 | `intent/` | 장우창 |
| 출력 | `play/` | 배준호 |

역할이 바뀌면 이 표만 고쳐요. 코드 위치는 그대로.

## 폴더

```
main.ipynb           설치 → 서버·모델 → 파트별 함수 부르기 (짧게 유지)
requirements.txt     팀 공통 패키지 (버전 고정)
common/              공통: config.py 실행 환경 설정 한곳(모델·LLM·주소·DB) · ollama.py · data.py 데이터 받기 · db.py Postgres 연결
rulebook/            룰북 RAG (graph.evidence가 입구, 평가는 eval/, 결정 기록 DECISIONS.md)
scenario/            시나리오 RAG (카드 → 공개/GM 분리 → 청크 → 임베딩 → 상태 반영 검색)
intent/              입력 의도 분류·두 RAG 통합 검색·출력 전달 JSON (patterns·keywords·vector·hybrid·search·packet)
play/                게임 진행·규칙 엔진·대사 생성 (app.py 준비 입구, _runtime 엔진, _core 생성 소스)
session/             게임 세션 도메인
  controller.py      /api/* 게임 경로
  service.py         GameService: 요청 → 게임 진행 → 화면용 JSON
  developer.py       개발자 패널 기능
  view.py            화면 표시용 이름표·변환
  provider.py        다른 도메인용 입구 (저장 JSON)
account/             계정 도메인 (로그인·서버 저장)
  controller.py      /api/auth/* (쿠키·상태 코드)
  dto.py             요청·응답 모양 (Credentials, Profile)
  service.py         가입·로그인·토큰 회전·저장 흐름
  password.py        scrypt 해시·연속 실패 잠금
  tokens.py          액세스 토큰 서명, 리프레시 토큰 해시
  entity.py          DB 행 모양 (User, Token)
  repository.py      SQL
inputlog/            자유 입력 기록 도메인 (repository.py SQL · provider.py 기록 입구)
server/              HTTP 서버
  message.py         Request·Response (controller가 주고받는 모양)
  handler.py         controller에 차례로 묻기·오류 → 상태 코드·화면 파일 전송
  launch.py          도메인 조립(의존성 주입)·실행 run()
react/               기본 게임 화면 (src에서 개발하고 out에서 실행)
docker/              배포 (Dockerfile · compose.yml · run.py)
```

## 구조 정리 (refactor/domain 브랜치)

main-test와 동작은 같고, 코드 위치와 나누는 방식만 바꿨어요. 자세한 그림은 `ARCHITECTURE.md`.

| 바뀐 것 | 예전 | 지금 |
|---|---|---|
| 폴더 이름 | `inputs/` · `outputs/` | `intent/` · `play/` (파일 이름도 소문자 한 단어: `Regex.py` → `patterns.py` 등) |
| 웹 서버 | `web/server.py` 한 파일 | `server/`(HTTP) · `session/`(게임 세션) · `account/`(로그인) · `inputlog/`(입력 기록) |
| 옛 화면 | `web/` (index.html·app.js·style.css) | 삭제. 화면은 `react/`만 |
| 도메인 안 | 한 파일에 HTTP·규칙·SQL | controller(HTTP) → service(규칙) → repository(SQL), dto(요청 검사·응답 모양)·entity(DB 행)·provider(다른 도메인 입구) |
| DB 연결 | `database/` | `common/db.py`(연결만), 테이블·쿼리는 각 도메인 `repository.py` |
| 설정 | LLM을 `rulebook/config`·`play` 설정에 따로 | `common/config.py` 한곳 (환경 변수로 덮어씀). 튜닝 값은 각 도메인 config에 그대로 |
| 긴 파일 | `gameplay.py` 5367줄 등 500줄 넘는 파일 12개 | 역할별로 나눠 모두 500줄 이내. 원래 파일이 나눈 파일을 다시 내보내 예전 import 그대로 |
| React | `App.jsx` 667줄 · `style.css` 하나 | `App.jsx` + `turns.jsx`(턴 결과) + `saves.js`(저장·계정), `Dice.jsx` 분리, css 4개 (base → screens → game → theme) |

- 노트북에서 `rb.LLM = "gemini"` 대신 `from common import config` → `config.LLM = "gemini"`
- `play/` 안을 나눈 뒤에도 실행 파일 무결성 목록(`runtime-manifest.json`·`source-manifest.json`)과 해시를 새로 맞췄어요

## 쓰는 법

- `main.ipynb`에서 공통·룰북·시나리오·입력·출력 준비를 순서대로 실행한 뒤 마지막 웹 실행 셀을 실행해요. 게임 화면은 웹 서버 하나로 열려요.
- 준비된 출력 연결은 `from server import launch` → `launch.run(output_context)`로 재사용해요. 준비 없이 실행할 때는 `launch.run()`이 필요한 출력을 먼저 준비해요.
- 로컬에서 외부 공유 주소 없이 실행할 때는 `from play import app` → `app.launch(tunnel=False)`로 웹 주소를 열 수 있어요.
- 다른 파트 함수는 `from rulebook.graph import evidence`처럼 불러요.
- 실행 환경 설정(모델·`LLM`·주소)은 `common/config.py` 한곳: `from common import config` → `config.LLM = "gemini"` (룰북·출력이 같이 따름)
- 도메인 튜닝 값은 각 도메인 config: `from rulebook import config` → `config.MAX_RETRY = 0`
  (`from rulebook.config import *`로 가져오면 바꿔도 다른 파일에 반영 안 됨)
- 파일 이름을 파이썬 기본 모듈과 같게 짓지 않기 (`select.py`, `input.py`, `random.py` …)

## 약속

1. 자기 폴더만 고치기
2. `main.ipynb`, `common/`, `requirements.txt`는 고치기 전에 팀에 먼저 말하기
3. 작업 시작할 때 pull, 올리기 전에 pull
4. 노트북은 출력 지우고 커밋 (VS Code: `Clear All Outputs`)
5. 데이터·임베딩 같은 큰 파일은 data 저장소에 (한 파일 100MB 넘으면 push 막힘)
