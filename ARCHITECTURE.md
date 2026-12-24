# 프로젝트 전체 구조

「잠긴 종」 TRPG 마스터봇이 어떻게 짜여 있고, 플레이어의 한 턴이 어떤 길로 처리되는지 정리한 문서예요.
파트 담당·팀 약속은 [README.md](README.md), 파트별 자세한 설명은 각 폴더 문서(`rulebook/README.md`, `intent/README.md`, `react/README.md`)를 봐요.

---

## 1. 한눈에 보기

폴더 하나가 기능(도메인) 하나예요. HTTP 서버(`server/`)는 요청을 각 도메인의 controller에 넘기기만 해요.

```mermaid
flowchart LR
    UI["화면 (React)<br/>react/out"] -->|fetch /api/*| SV["HTTP 서버<br/>server/"]
    SV --> AC["계정<br/>account/"]
    SV --> SE["게임 세션<br/>session/"]
    AC -->|provider.export| SE
    SE -->|provider.record| IL["입력 기록<br/>inputlog/"]
    SE --> PL["게임 진행·규칙 엔진·대사 생성<br/>play/"]
    PL --> IT["입력 분류·통합 검색<br/>intent/"]
    IT --> RB["룰북 RAG<br/>rulebook/"]
    IT --> SC["시나리오 RAG<br/>scenario/"]
    PL --> LLM["생성 모델<br/>qwen3.5:9b (Ollama) 또는 Gemini"]
    RB --> LLM
    AC --> DB[("Postgres<br/>common/db.py")]
    IL --> DB
```

| 도메인 | 폴더 | 원래 담당 |
|---|---|---|
| 화면 | `react/` | 김재혁 |
| 게임 세션 (화면 요청 ↔ 게임 진행) | `session/` | 김재혁 |
| 게임 진행·규칙 엔진·대사 생성 | `play/` | 배준호 |
| 입력 분류·통합 검색 | `intent/` | 장우창 |
| 룰북 RAG | `rulebook/` | 민관기 |
| 시나리오 RAG | `scenario/` | 김재혁 |
| 입력 기록 | `inputlog/` | 팀원 |
| 계정 (로그인·서버 저장) | `account/` | 민관기 |
| HTTP 서버·앱 조립 | `server/` | 김재혁 · 민관기 |
| 배포 | `docker/` | 민관기 |

---

## 2. 플레이어 한 턴이 처리되는 길

### 2-1. 선택지를 누를 때 (`/api/choose`)

1. 화면이 선택지 id를 보냄 → `server/handler.py`가 Request로 바꿈 → `session/controller.py` → `GameService.choose()` → `PlaySession`
2. **규칙 엔진**(`play/_runtime/game/engine.py`)이 판정·이동·전투·구매를 계산 (주사위 포함)
3. 결과에 따라
   - 이동·상점·전투 기록·확정 결과 → **모델 호출 없이** 바로 응답 (즉시)
   - NPC 대화가 필요하면 → 출력 생성(아래 2-3)으로 (수 초)
4. `session/view.py`·`GameService.snapshot()`이 화면용 JSON(`events`, `state`, `choices`)을 만들어 응답

### 2-2. 직접 입력할 때 (`/api/free`)

1. 입력 문장 기록: `inputlog.provider.record()` (`DATABASE_URL`이 있을 때만, 실패해도 게임은 진행)
2. **입력 분류** (`intent/`): 정규식(`patterns`) + 가중치 키워드(`keywords`) + 의도 벡터(`vector`, e5) + 목적 분석(`purpose`) → `hybrid`가 의도와 검색 경로 결정
3. **통합 검색** (`intent/search.py`)
   - 룰북 RAG `evidence(질문)`: 번역 ①② → 6갈래 검색(RRF) → 후보 3개 → 선택 → 검증 → 근거 1개 또는 거절 (LLM 4회 안팎)
   - 시나리오 RAG `search(질문, 상태)`: 지금 방·공개 조건을 통과한 카드만 검색
4. **전달 데이터** (`intent/packet.py`): 검색 결과 + 게임 상태를 출력용 JSON으로
5. 출력 생성(아래 2-3) → 응답

직접 입력이 10초를 넘기 쉬운 이유: 룰북 RAG의 LLM 호출 + 생성 + (필요하면) 재작성이 차례로 이어지기 때문.

### 2-3. 대사·서술 생성 (`play/_core/generation.py` 등)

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
├─ common/             공통: config.py(실행 환경 설정 한곳: 모델·LLM 선택·주소·키 이름·DB·서명 키, 환경 변수로 덮어씀) · ollama.py · data.py · db.py(Postgres 연결)
├─ rulebook/           룰북 RAG (LangGraph). graph.evidence()가 입구. 평가는 eval/, 결정 기록은 DECISIONS.md
├─ scenario/           시나리오 RAG. 카드(play/_runtime/game/data/cards.json) → 공개/GM 분리 → 청크 → e5 임베딩 → Chroma
├─ intent/             입력 의도 분류(patterns·keywords·example·vector·purpose·hybrid) · 통합 검색(search) · 전달 JSON(packet)
├─ play/               게임 진행·규칙 엔진·출력 생성
│  ├─ app.py           prepare() → create_sessions() → launch(): 준비 순서의 입구
│  ├─ connect.py       팀 모듈(룰북·시나리오·입력)을 한 번 준비하고 출력에 연결
│  ├─ _core/           생성·대화·추천 소스. 한 실행 공간에 _context._ROLES 순서대로 불러 씀
│  │                   (대화 맥락: disclosure·framing·messages·npcmessages → 응답: responses·answers·results·information·bridge)
│  ├─ _runtime/        게임 진행·캠페인·근거 정리·Ollama/Gemini 전송
│  │  ├─ gameplay.py   PlaySession(게임 한 판): playsession/의 역할별 믹스인 16개를 물려받음
│  │  ├─ playsession/  진단·추천·의뢰·개발자·이야기·대화 맥락·발견·기록·표현·선택지·판정·이동·입력 해석·입력 처리·대사·저장
│  │  ├─ campaign.py   장면 3~6 진행 → campaignparts/ (stages·install: 상수·설치, rules·flow: 규칙 덮어쓰기·진행)
│  │  ├─ evidence.py   근거 정리 → evidenceparts/ (observations·projection·claims·answers)
│  │  ├─ actions.py · diagnostic_export.py → actionsparts/ · exportparts/
│  │  ├─ game/         규칙 엔진: engine.py → engineparts/(views·choices·life·world), combat.py → combatparts/(turns·attacks)
│  │  └─ campaign_data/ 장면별 JSON (scene3~6)
│  └─ *-manifest.json  실행 파일 무결성 목록 (아래 7장)
├─ session/            게임 세션 도메인
│  ├─ controller.py    /api/* 게임 경로 → GameService
│  ├─ service.py       GameService: 요청 → PlaySession 호출 → 화면용 JSON
│  ├─ developer.py     개발자 패널 기능 (GameService가 물려받음)
│  ├─ view.py          화면 표시용 한국어 이름표·변환
│  └─ provider.py      다른 도메인용 입구: export(sid) → 저장 JSON
├─ account/            계정 도메인
│  ├─ controller.py    /api/auth/*: 쿠키·상태 코드
│  ├─ dto.py           요청·응답 모양: Credentials(형식 검사), Profile(보낼 값만)
│  ├─ service.py       가입·로그인·토큰 회전·로그아웃·서버 저장 흐름
│  ├─ password.py      scrypt 해시·연속 실패 잠금
│  ├─ tokens.py        액세스 토큰 서명·확인, 리프레시 토큰 원본·해시
│  ├─ entity.py        DB 행 모양: User, Token (내부 값 포함, 화면에 안 나감)
│  └─ repository.py    SQL: users · refresh_tokens · saves
├─ inputlog/           입력 기록 도메인: repository.py(SQL) · provider.py(record 입구)
├─ server/             HTTP 서버
│  ├─ message.py       Request · Response (controller가 주고받는 모양)
│  ├─ handler.py       controller에 차례로 묻기, 오류 → 상태 코드, 화면 파일 전송(영상 구간 요청 포함)
│  └─ launch.py        도메인 조립(의존성 주입) · prepare(테이블) · run(코랩 실행)
├─ react/              게임 화면. src에서 고치고 npm run build → out
│  ├─ src/App.jsx      화면 상태·흐름 (턴 결과 그리기는 turns.jsx, 저장·계정은 saves.js)
│  └─ public/*.css     화면 모양 4개: base → screens → game → theme (뒤가 앞을 덮어씀)
└─ docker/             배포: Dockerfile, compose.yml(+compose.gpu.yml), run.py, env.example
```

### 도메인 안의 층

```
controller (HTTP) → service (규칙·흐름) → repository (SQL)
                      ↑ dto: 요청 검사·응답 모양     entity: DB 행 모양
다른 도메인 → provider (필요한 값만)
```

- **controller**는 Request를 받아 Response를 돌려줄 뿐, 쿠키·상태 코드 말고는 모름. `BaseHTTPRequestHandler`도 모름
- **service**는 HTTP를 모름. **repository**는 판단(잠금·토큰 회전)을 모름
- **dto**: 요청은 여기서 형식을 검사(`Credentials.parse`), 응답은 보낼 값만 담음(`Profile.dump` → 아이디·저장 시각). entity(비밀번호 해시 포함)가 응답에 섞일 길이 없음
- **provider**: 다른 도메인은 이것만 부름. 계정 → 세션은 `export(sid)`로 저장 JSON만, 세션 → 입력 기록은 `record(sid, text)`만. 서로의 service·repository·엔진 객체를 직접 만지지 않음
- 조립은 `server/launch.py` 한 곳: `GameService` → `session.Provider` → `account.Controller`에 넣는 식으로 의존성을 주입
- 필요 없는 층은 만들지 않음: 계정은 다른 도메인이 부르지 않아 provider가 없고, 입력 기록은 HTTP 경로가 없어 controller·service가 없음. 게임 세션 요청은 모양이 20가지라 dto 대신 `body` dict를 그대로 씀
- **한 파일 500줄 이내**: 긴 클래스는 역할별 믹스인 파일로 나누고(`PlaySession`, `Engine`, `CombatMixin`, 캠페인 진행), 함수 모음은 서로 부르는 함수끼리 묶어 앞 파일 → 뒤 파일 방향으로만 가져다 쓰게 나눔. 원래 파일(`gameplay.py`, `evidence.py` …)은 나눈 파일을 전부 다시 내보내서 예전 `import`가 그대로 됨
- `play/_core`는 한 실행 공간에 순서대로 실행되므로 원래 순서 그대로 잘라 `_ROLES`에 이어 붙임. 나눈 파일도 전부 실행 파일 목록(7장)에 들어 있음

---

## 4. 모델과 데이터

| 용도 | 모델 | 어디서 |
|---|---|---|
| 생성 (룰북 번역·선택·검증, NPC 대사) | `qwen3.5:9b` (기본) / `gemini-3.1-flash-lite` (Docker 기본, 실험) | Ollama / Gemini API |
| 룰북 임베딩 | `embeddinggemma` | Ollama |
| 시나리오·입력 의도 임베딩 | `intfloat/multilingual-e5-small` | sentence-transformers (CPU로 충분) |

- 생성 모델은 `common/config.LLM` 하나로 고름 (`"ollama"` / `"gemini"`). 룰북과 출력이 같이 따름. 노트북은 `config.LLM = "gemini"`, Docker는 환경 변수 `LLM`(기본 gemini, `.env`로 바꿈)
- 설정 나누는 기준: 실행 환경마다 달라지는 값(주소·모델·키 이름·저장 경로·DB·서명 키)은 `common/config.py`, 실험으로 고른 튜닝 값(룰북 검색 비중·출력 길이 등)은 각 도메인의 `config.py`
- 룰북 청크·임베딩은 데이터 저장소 [TRPG-masterbot/data](https://github.com/TRPG-masterbot/data)의 `Min/`에서 받음
  - 임베딩 파일 이름: `rules_{청크 지문 8자}_{모델}_emb.npy` — 청크나 모델이 바뀌면 이름이 바뀌어 옛 벡터가 섞이지 않음
  - 저장소에 없으면 새로 계산 (CPU로 약 6분 반, GPU는 금방) → 올려 두면 다음부터 받아 씀
- 룰북·시나리오 벡터 검색(Chroma)은 메모리에만 있어서 켤 때마다 다시 만듦 (제목 1968개 임베딩 포함)

---

## 5. 실행 방법

### 5-1. 코랩 (`main.ipynb`)

- GPU 런타임에서 위에서부터 차례로 실행 → 마지막 셀 `from server import launch` → `launch.run()`이 웹 게임을 열고 cloudflared 임시 주소를 만듦
- `DATABASE_URL`이 없으면 로그인은 꺼짐 (화면에서 자동으로 숨겨짐). 저장은 JSON 파일 내려받기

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
- `run.py`는 `launch.prepare()`(테이블) → `play.app.prepare()` → `launch.handler()`로 조립한 처리기를 `0.0.0.0`에 염

---

## 6. 저장·로그인·DB

### 게임 저장

| 방식 | 어디에 | 언제 |
|---|---|---|
| 파일 저장 | 플레이어 PC (`잠긴종_저장.json`) | 어디서나 (`/api/save`, `/api/restore`) |
| 서버 저장 | Postgres `saves` (계정마다 하나) | 로그인했을 때 |

서버 저장도 파일 저장과 같은 JSON을 그대로 씀(`session.provider.export`). 이어하기는 기존 `/api/restore`로 적용.

### 로그인 (`account/`)

- 비밀번호: 표준 라이브러리 `scrypt` 해시. 5번 틀리면 그 아이디 10분 잠금. 없는 아이디도 같은 시간이 걸리게 계산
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
| `input_logs` | 자유 입력 문장 (세션 id는 해시) | `inputlog/repository.py` |
| `users` | 아이디·salt·비밀번호 해시 | `account/repository.py` |
| `refresh_tokens` | 리프레시 토큰 해시·묶음(family)·만료·사용 시각 | `account/repository.py` |
| `saves` | 계정별 저장 JSON (`jsonb`) | `account/repository.py` |

---

## 7. 출력 무결성 검사 (꼭 알아 두기)

- `play/_runtime/runtime-manifest.json`, `play/_core/source-manifest.json`에 실행 파일의 크기·SHA256이 적혀 있고, 준비할 때 하나라도 다르면 실행을 멈춤
- `play/`는 `.gitattributes`로 줄바꿈 변환을 끔(`-text`). 그래도 로컬에서 파일이 CRLF로 바뀌면 검사에 걸림 → 그 파일을 지우고 `git checkout -- 파일`로 저장소 원본을 다시 받으면 됨
- `play/_runtime`·`play/_core` 파일을 고쳤으면 매니페스트 해시와 `play/config.py`의 `RUNTIME_MANIFEST_SHA256`을 다시 계산해야 함 (폴더 이름만 바꾼 건 상관없음: 경로는 폴더 기준 상대 경로)
- Docker 이미지는 로컬 파일을 복사하므로, 빌드 전에 위 검사를 통과하는지 확인

---

## 8. 응답 속도 요약

| 행동 | 모델 호출 | 체감 |
|---|---|---|
| 이동·상점·전투 기록·확정 결과·첫 인사 | 0회 | 즉시 |
| NPC 대화 선택지 | 생성 1회 (+재작성) | 수 초 |
| 직접 입력 | 룰북 RAG 4회 안팎 + 생성 (+재작성) | 10초 이상도 |
| 로그인 확인·서버 저장 | 없음 (DB 몇 ms) | 체감 없음 |
