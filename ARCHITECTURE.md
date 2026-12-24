# 프로젝트 전체 구조

「잠긴 종」 TRPG 마스터봇이 어떻게 짜여 있고, 플레이어의 한 턴이 어떤 길로 처리되는지 정리한 문서예요.
파트 담당·팀 약속은 [README.md](README.md), 파트별 자세한 설명은 각 폴더 문서(`rulebook/README.md`, `inputs/ReadME.md`, `react/README.md`)를 봐요.

---

## 1. 한눈에 보기

```mermaid
flowchart LR
    UI["화면 (React)<br/>react/src → react/out"] -->|fetch /api/*| SV["HTTP<br/>web/server.py"]
    SV --> AC["로그인 HTTP<br/>web/auth.py (Docker만)"]
    AC --> AU["로그인 규칙<br/>auth/"]
    SV --> WS["게임 세션 서비스<br/>web/service.py"]
    WS --> PS["게임 진행<br/>outputs/_runtime/gameplay.py"]
    PS --> EN["규칙 엔진<br/>outputs/_runtime/game/"]
    PS --> IN["입력 분류·통합 검색<br/>inputs/"]
    IN --> RB["룰북 RAG<br/>rulebook/"]
    IN --> SC["시나리오 RAG<br/>scenario/"]
    PS --> OUT["대사·서술 생성·검사<br/>outputs/_core/"]
    OUT --> LLM["생성 모델<br/>qwen3.5:9b (Ollama) 또는 Gemini"]
    RB --> LLM
    AU --> DA["SQL<br/>database/"]
    WS -->|자유 입력 기록| DA
    DA --> DB[("Postgres<br/>계정·저장·입력 기록")]
```

| 층 | 무엇 | 담당 |
|---|---|---|
| 화면 | React (Vite 빌드) | 김재혁 |
| 게임 서버 (HTTP·세션 서비스·화면 표시) | 파이썬 표준 라이브러리 `http.server` | 김재혁 |
| 게임 진행·규칙 엔진·출력 생성 | `outputs/` | 배준호 |
| 입력 분류 | `inputs/` | 장우창 |
| 룰북 RAG | `rulebook/` | 민관기 |
| 시나리오 RAG | `scenario/` | 김재혁 |
| 입력 기록 DB | `database/` | 팀원 |
| 배포 (Docker)·로그인 | `docker/`, `auth/`, `web/auth.py`, `database/accounts.py` | 민관기 |

---

## 2. 플레이어 한 턴이 처리되는 길

### 2-1. 선택지를 누를 때 (`/api/choose`)

1. 화면이 선택지 id를 보냄 → `server.py`(HTTP) → `service.py`의 `BaeWeb.choose()` → `PlaySession`
2. **규칙 엔진**(`game/engine.py`)이 판정·이동·전투·구매를 계산 (주사위 포함)
3. 결과에 따라
   - 이동·상점·전투 기록·확정 결과 → **모델 호출 없이** 바로 응답 (즉시)
   - NPC 대화가 필요하면 → 출력 생성(아래 2-3)으로 (수 초)
4. 응답 JSON(`events`, `state`, `choices`)을 화면이 그림

### 2-2. 직접 입력할 때 (`/api/free`)

1. 입력 문장을 DB에 기록 (`database/db.py`, `DATABASE_URL`이 있을 때만)
2. **입력 분류** (`inputs/`): 정규식 + 가중치 키워드 + 의도 벡터(e5) + 목적 분석 → 하이브리드 점수로 의도와 검색 경로 결정
3. **통합 검색** (`inputs/Search.py`)
   - 룰북 RAG `evidence(질문)`: 번역 ①② → 6갈래 검색(RRF) → 후보 3개 → 선택 → 검증 → 근거 1개 또는 거절 (LLM 4회 안팎)
   - 시나리오 RAG `search(질문, 상태)`: 지금 방·공개 조건을 통과한 카드만 검색
4. **전달 데이터** (`inputs/Packet.py`): 검색 결과 + 게임 상태를 출력용 JSON으로
5. 출력 생성(아래 2-3) → 응답

직접 입력이 10초를 넘기 쉬운 이유: 룰북 RAG의 LLM 호출 + 생성 + (필요하면) 재작성이 차례로 이어지기 때문.

### 2-3. 대사·서술 생성 (`outputs/_core/generation.py` 등)

- 인물 카드·공개 사실·최근 대화·검색 근거로 프롬프트를 만들어 생성 모델에 보냄
- 결과 검사: JSON 형식, 공개되지 않은 사실, 같은 화자의 반복(85% 이상 비슷하면 다시 쓰게 함) 등
- 검사에 걸리면 이유를 붙여 다시 쓰게 함. 다시 써도 같은 말을 반복하면 그 대사 묶음만 버림 (`_reject_repeat` → `_drop_repeat`)
- NPC를 여러 번 공격하는 등 엔진 밖 행동은 GM 서술로 처리 (예: NPC가 플레이어를 내쫓는 서술)

---

## 3. 폴더별 구성

```
Code/
├─ main.ipynb          코랩 실행 순서 (설치 → Ollama → 룰북 → 시나리오 → 입력 → 출력 → 웹)
├─ requirements.txt    팀 공통 패키지
├─ common/             공통 설정(config.py: 모델·Ollama 주소·데이터 저장소), Ollama 켜기, 데이터 받기
├─ rulebook/           룰북 RAG (LangGraph). graph.evidence()가 입구. 평가는 eval/, 결정 기록은 DECISIONS.md
├─ scenario/           시나리오 RAG. 카드(outputs/_runtime/game/data/cards.json) → 공개/GM 분리 → 청크 → e5 임베딩 → Chroma
├─ inputs/             입력 의도 분류와 두 RAG 통합 검색, 출력 전달 JSON
├─ outputs/            게임 진행·규칙 엔진·출력 생성
│  ├─ app.py           prepare() → create_sessions() → launch(): 준비 순서의 입구
│  ├─ connect.py       팀 모듈(룰북·시나리오·입력)을 한 번 준비하고 출력에 연결
│  ├─ _core/           생성·대화·추천의 핵심 소스 (실행 공간에 불러서 씀)
│  ├─ _runtime/        게임 진행(gameplay.py)·캠페인·근거 정리·Ollama/Gemini 전송
│  │  ├─ game/         규칙 엔진: 주사위·판정·전투·캐릭터·게임 자료
│  │  └─ campaign_data/ 장면별 JSON (scene3~6)
│  └─ *-manifest.json  실행 파일 무결성 목록 (아래 6장)
├─ web/               HTTP 층 (요청을 받아 아래 도메인을 부르고 JSON으로 돌려줌)
│  ├─ server.py        HTTP: /api/* 경로 나누기, 화면 파일 전송, 실행(launch)
│  ├─ service.py       게임 세션 서비스 BaeWeb: 요청 ↔ 팀 게임 진행(PlaySession), 화면용 JSON 만들기
│  ├─ view.py          화면 표시용 한국어 이름표·작은 변환 함수
│  └─ auth.py          로그인 HTTP: /api/auth/*, 토큰 쿠키 (Docker 실행에서만 붙음)
├─ auth/              로그인 규칙 (HTTP·SQL 모름)
│  ├─ password.py      형식 검사·scrypt 해시·연속 실패 잠금
│  ├─ tokens.py        액세스 토큰 서명·확인, 리프레시 토큰 원본·해시
│  └─ account.py       가입·로그인·토큰 회전·로그아웃·서버 저장 흐름
├─ react/              게임 화면. src에서 고치고 npm run build → out (서버는 out을 보여 줌)
├─ database/          SQL만 (Postgres, DATABASE_URL)
│  ├─ db.py            연결·자유 입력 기록
│  └─ accounts.py      계정·리프레시 토큰·서버 저장 테이블
└─ docker/             배포: Dockerfile, compose.yml(+compose.gpu.yml), run.py, env.example
```

### 층 나누기 규칙

```
web/ (HTTP)  →  web/service.py · auth/ (도메인 규칙)  →  database/ (SQL)
```

- 화살표 방향으로만 부름. `auth/`는 HTTP(쿠키·상태 코드)를 모르고, `database/`는 규칙(잠금·토큰 회전 판단)을 모름
- 새 API를 붙일 때: 경로는 `web/`, 판단은 도메인 폴더, 쿼리는 `database/`에
- `outputs/`(게임 진행·규칙 엔진·대사 생성)는 이번 나누기에서 제외. 실행 파일 목록(매니페스트)과 한 실행 공간 방식으로 묶여 있어 파일을 옮기면 검사와 불러오기를 같이 고쳐야 함 → 담당자와 따로 진행

---

## 4. 모델과 데이터

| 용도 | 모델 | 어디서 |
|---|---|---|
| 생성 (룰북 번역·선택·검증, NPC 대사) | `qwen3.5:9b` (기본) / `gemini-3.1-flash-lite` (Docker 기본, 실험) | Ollama / Gemini API |
| 룰북 임베딩 | `embeddinggemma` | Ollama |
| 시나리오·입력 의도 임베딩 | `intfloat/multilingual-e5-small` | sentence-transformers (CPU로 충분) |

- 생성 모델은 `rulebook/config.LLM`과 `outputs` 설정의 `LLM`으로 고름 (`"ollama"` / `"gemini"`). Docker는 `.env`의 `LLM` 하나로 둘 다 맞춤
- 룰북 청크·임베딩은 데이터 저장소 [TRPG-masterbot/data](https://github.com/TRPG-masterbot/data)의 `Min/`에서 받음
  - 임베딩 파일 이름: `rules_{청크 지문 8자}_{모델}_emb.npy` — 청크나 모델이 바뀌면 이름이 바뀌어 옛 벡터가 섞이지 않음
  - 저장소에 없으면 새로 계산 (CPU로 약 6분 반, GPU는 금방) → 올려 두면 다음부터 받아 씀
- 룰북·시나리오 벡터 검색(Chroma)은 메모리에만 있어서 켤 때마다 다시 만듦 (제목 1968개 임베딩 포함)

---

## 5. 실행 방법

### 5-1. 코랩 (`main.ipynb`)

- GPU 런타임에서 위에서부터 차례로 실행 → 마지막 셀 `server.launch()`가 웹 게임을 열고 cloudflared 임시 주소를 만듦
- 로그인 기능은 없음 (화면에서 자동으로 숨겨짐). 저장은 JSON 파일 내려받기

### 5-2. Docker (`docker/`)

| 컨테이너 | 하는 일 |
|---|---|
| `ollama` | 룰북 임베딩. GPU 서버에서는 qwen 생성도 |
| `game` | 게임 서버 + RAG + 출력 (`docker/run.py`가 입구) |
| `db` | Postgres: 계정·리프레시 토큰·서버 저장·입력 기록 |

```powershell
# Code 폴더에서. 먼저 docker/env.example을 보고 Code/.env를 만듦 (GEMINI_API_KEY 등)
docker compose -f docker/compose.yml up -d --build                               # GPU 없이 (Gemini)
docker compose -f docker/compose.yml -f docker/compose.gpu.yml up -d --build     # GPU 서버 (.env에 LLM=ollama)
docker compose -f docker/compose.yml logs -f game                                # "게임 주소"가 뜨면 준비 끝
```

- 접속: `http://localhost:8000` (기본은 이 PC에서만 열림)
- 받은 모델·룰북 자료·DB는 볼륨에 남음. 전부 지우려면 `down -v`
- `run.py`는 `server.launch()` 대신 `make_handler()`를 직접 써서 `0.0.0.0`에 열고, `auth.wrap()`(web/auth.py)으로 로그인을 붙임

---

## 6. 저장·로그인·DB

### 게임 저장

| 방식 | 어디에 | 언제 |
|---|---|---|
| 파일 저장 | 플레이어 PC (`잠긴종_저장.json`) | 어디서나 (`/api/save`, `/api/restore`) |
| 서버 저장 | Postgres `saves` (계정마다 하나) | 로그인했을 때 (Docker) |

서버 저장도 파일 저장과 같은 JSON을 그대로 씀. 이어하기는 기존 `/api/restore`로 적용.

### 로그인 (`web/auth.py` → `auth/` → `database/accounts.py`)

- `server.py`는 그대로 두고, `make_handler()`가 만든 처리기를 **상속해서 감싼** 클래스가 `/api/auth/*`만 처리, 나머지는 원래 처리기로 넘김
- 비밀번호: 표준 라이브러리 `scrypt` 해시. 5번 틀리면 그 아이디 10분 잠금
- 토큰 (둘 다 `HttpOnly`·`SameSite=Lax` 쿠키)

| | 액세스 토큰 | 리프레시 토큰 |
|---|---|---|
| 유효 | 15분 | 1일 (갱신할 때마다 다시 1일) |
| 확인 | 서버 비밀키 서명(HMAC)만 확인, DB 조회 없음 | DB에 해시로 저장 |
| 쿠키 경로 | `/` | `/api/auth/` |
| 특징 | 털려도 15분이면 못 씀 | 쓸 때마다 새것으로 회전, 이미 쓴 토큰이 다시 오면 그 로그인 묶음 전부 끊음 |

- 화면은 401(만료)을 받으면 `/api/auth/refresh`로 한 번 갱신하고 다시 보냄. 처음 열 때도 같은 방식으로 조용히 갱신
- 회원가입의 비밀번호 확인은 오타 방지라 화면에서만 검사
- 서명 키는 `.env`의 `AUTH_SECRET`. 없으면 켤 때마다 새로 만들고, 재시작 뒤 첫 요청에서 자동 갱신됨

### DB 테이블 (Postgres)

| 테이블 | 내용 | 만드는 곳 |
|---|---|---|
| `input_logs` | 자유 입력 문장 (세션 id는 해시) | `database/db.py` |
| `users` | 아이디·salt·비밀번호 해시 | `database/accounts.py` |
| `refresh_tokens` | 리프레시 토큰 해시·묶음(family)·만료·사용 시각 | `database/accounts.py` |
| `saves` | 계정별 저장 JSON (`jsonb`) | `database/accounts.py` |

---

## 7. 출력 무결성 검사 (꼭 알아 두기)

- `outputs/_runtime/runtime-manifest.json`, `outputs/_core/source-manifest.json`에 실행 파일의 크기·SHA256이 적혀 있고, 준비할 때 하나라도 다르면 실행을 멈춤
- `outputs/`는 `.gitattributes`로 줄바꿈 변환을 끔(`-text`). 그래도 로컬에서 파일이 CRLF로 바뀌면 검사에 걸림 → 그 파일을 지우고 `git checkout -- 파일`로 저장소 원본을 다시 받으면 됨
- `outputs/` 파일을 고쳤으면 매니페스트 해시와 `outputs/config.py`의 `RUNTIME_MANIFEST_SHA256`을 다시 계산해야 함
- Docker 이미지는 로컬 파일을 복사하므로, 빌드 전에 위 검사를 통과하는지 확인

---

## 8. 응답 속도 요약

| 행동 | 모델 호출 | 체감 |
|---|---|---|
| 이동·상점·전투 기록·확정 결과·첫 인사 | 0회 | 즉시 |
| NPC 대화 선택지 | 생성 1회 (+재작성) | 수 초 |
| 직접 입력 | 룰북 RAG 4회 안팎 + 생성 (+재작성) | 10초 이상도 |
| 로그인 확인·서버 저장 | 없음 (DB 몇 ms) | 체감 없음 |
