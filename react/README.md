# react/ — 게임 화면 (React 버전)

기존 `web/`(index.html + app.js + map.js) 화면을 **모양·동작 그대로** React로 옮긴 폴더입니다.
서버(`server/`, 게임 경로는 `session/controller.py`)와 API(`/api/...`)는 그대로이고, 화면 코드만 바뀌었습니다.

## 실행 (Colab·로컬 공통)

`main.ipynb`에서 `from server import launch` → `launch.run(...)`을 실행하면 서버가 `react/out`을 보여 줍니다.

- `react/out/index.html`이 없으면 화면은 안 뜨고 API만 동작합니다 (서버가 `npm run build`를 먼저 하라고 알려 줌).
- 다른 빌드 폴더를 쓰려면 `launch.run(..., folder="경로")`처럼 넘깁니다.

`out/`(빌드 결과)은 git에 올라가 있어서 **Colab에서는 node·npm이 필요 없습니다.**

## 모델 없이 내 PC에서 돌려 보기

게임 엔진은 옆의 `Code` 폴더 것을 쓰고, 글 쓰는 모델만 가짜(늘 같은 한 줄)로 바꿉니다. GPU 필요 없음.

```powershell
cd react
python fake_server.py          # → http://127.0.0.1:8000 (out/ 빌드 화면)
```

- `Code` 폴더가 다른 곳에 있으면 `python fake_server.py --repo 경로`
- 게임 규칙은 `Code` 폴더가 지금 체크아웃한 브랜치 것을 씁니다.
- 고치면서 바로 보기: 위 서버를 켜 둔 채 다른 창에서 `npm run dev` → http://localhost:5173
  (저장하면 화면이 바로 바뀜, `/api`는 8000번 서버로 넘어감)
- 끄기: 각 창에서 Ctrl+C

## 화면을 고쳤을 때 (PC에서)

```bash
cd react
npm install        # 처음 한 번
npm run build      # src/ → out/ 다시 만들기. 끝나면 out/까지 같이 커밋
```

- `out/`을 다시 만들지 않고 커밋하면 Colab에는 **예전 화면**이 나옵니다. 꼭 같이 커밋하세요.
- 고치면서 바로 보려면: 로컬에서 게임 서버(8000번)를 켠 뒤 `npm run dev`
  (`/api` 요청은 8000번으로 넘어갑니다).

## 파일

| 파일 | 하는 일 | 기존 web/에서 |
|---|---|---|
| `index.html` | 머리말(글꼴·아이콘·css 4개)과 React가 그릴 자리 `#root` | index.html의 head |
| `public/base.css` · `screens.css` · `game.css` · `theme.css` | 화면 모양: 공통 → 시작 화면들 → 게임 화면 배치 → 재질 덮어쓰기. 이 순서로 불러옴 | style.css를 4개로 나눔 |
| `public/assets/` | 그림·영상·아이콘 | assets/ 그대로 복사 |
| `src/main.jsx` | 시작점: 소리(audio.js)를 켜고 App을 그린다 | — |
| `src/App.jsx` | 화면 상태·흐름: 서버 호출, 선택지, 단축키, 화면 조립 | app.js의 흐름 부분 |
| `src/turns.jsx` | 턴 결과 그리기: 기록창·대화 창·상태창·추천·결과 창 | app.js render·afterTurn |
| `src/saves.js` | 저장 파일·내 계정 저장·이어하기·로그아웃·게임 중 메뉴 | — |
| `src/components/Screens.jsx` | 메인 메뉴(영상 배경), 캐릭터 선택, 전투 시험장 | index.html 화면 3개 |
| `src/components/Game.jsx` | 게임 화면: 위 막대, 장소 그림, 전투, 기록창, 선택지, 상태창 | index.html #screen-game + app.js 그리기 |
| `src/components/MiniMap.jsx` | 지도 탭 | map.js |
| `src/components/Dice.jsx` | 던지는 3D 주사위 | 새로 만듦 |
| `src/components/Effects.jsx` | 챕터 화면, 엔딩 연출 | app.js showChapter·showEnding |
| `src/components/dice.css` | 던지는 주사위 모양 | — |
| `src/components/choices.css` | 선택지 추가 모양 (이동 선택지 앞 줄바꿈) | — |
| `src/components/Overlays.jsx` | 결과 창(모달), 게임 도움말 | index.html modal·help |
| `src/lib.js` | 그림 경로, 서버 호출, 선택지 설명 같은 작은 도우미 | app.js 도우미 함수 |
| `src/ending.js` | 결말별 엔딩 문장·그림 순서 | app.js endingSequence |
| `src/audio.js` | 소리 | **audio.js 그대로 복사** |
| `vite.config.js` | 빌드 설정 (결과는 `out/`, JS는 `out/js/`) | — |

## 눈여겨볼 점

- **id·클래스 이름은 기존과 같습니다.** 예전 `style.css`를 내용 그대로 4개로 나눠 같은 순서로 불러옵니다.
  화면 모양을 바꾸려면 `public/`의 해당 css를 고치면 됩니다.
- 챕터·엔딩·맞았을 때 흔들림 같은 **연출 타이밍은 기존 코드를 그대로** 옮겼습니다.
- **주사위만 새 연출**입니다: 화면 밖에서 던져져 가운데쯤 흩어져 떨어지고, 튕기며 구르다 멈추면 결과 숫자가 나옵니다 (1.5초).
  굴러가는 중 화면을 누르면 바로 멈추고, 멈춘 뒤 한 번 더 누르면(0.3초 뒤부터, 더블클릭 방지) 잔상이 바로 사라집니다.
  이점·불리점이면 주사위 2개, 안 쓰인 쪽은 흐리게.
  전투 중에는 턴마다 굴리니 작게, 화면을 어둡게 하지 않고, 바로 위에서 떨어져 짧게 구르고 빨리 사라집니다.
  결과 숫자는 서버(엔진)가 정한 값 그대로입니다. 기록창 결과 글·HP·선택지·맞았을 때 흔들림은 주사위가 멈춘 뒤에 나옵니다
  (구르는 동안은 플레이어 행동 한 줄만 보이고, 다음 입력은 막힙니다).
  컴퓨터의 "애니메이션 줄이기" 설정이 켜져 있으면 날아오지 않고 제자리에서 0.6초 숫자만 돌다 멈춥니다.
- 선택지 아래 추천 줄은 한 장소에서 3번 넘게 행동한 뒤부터 보입니다 (`lib.js` SUGGEST_AFTER). 막 도착했을 때는 선택지만 보여 공간을 아낍니다.
- 단서 탭에서 결말 조건에 쓰이는 단서(예: 교대표)는 '결말 단서' 표와 금색 테두리로 보입니다. 서버가 결말 행동(출처에 결말 카드가 있는 행동)의 조건 flag로 정합니다 (손으로 고른 목록 없음).
- 판정으로 장면이 바뀌거나 게임이 끝나면, 주사위 결과가 사라진 뒤(또는 한 번 더 누른 뒤)에 챕터·결말 화면이 나옵니다.
- 개발자 보기를 켜면 화면 가장자리에 붉은 테두리와 맨 위 띠가 보입니다. 이때 HP가 줄지 않고, 판정·구원·공격이 운으로 실패하지 않습니다 (엔딩 시험용).
- 선택지 키는 1~9 다음 a~z입니다 (판매 목록처럼 9개가 넘어도 키가 붙고 키보드로 고를 수 있음). 전투 밖에서는 이동 선택지를 한 줄 아래로 나눕니다. 구입 선택지는 맨 아래 따로 된 '판매 목록' 칸에 모이고, 머리를 눌러 접고 펼 수 있습니다.
- 빌드 폴더가 `dist/`가 아니라 `out/`인 이유: 저장소 `.gitignore`(파이썬 기본 틀)가 `dist/`·`build/`를 무시해서 git에 안 올라갑니다.
- 예전 `web/` 화면(index.html, app.js, map.js, style.css, audio.js, assets/)은 React로 다 옮겨서 지웠습니다. 화면 수정은 `react/`에서만 합니다.

## 확인한 것

가짜 모델로 로컬 서버를 두 개 띄워 기존 화면과 React 화면을 같은 조작으로 나란히 비교했습니다.

- 메뉴 → 캐릭터 선택 → 게임 14단계: 화면 요소(태그·id·클래스·글)가 단계마다 같음
- 장면 이동(챕터 화면), 전투(몬스터 HP 막대·순서), 주사위 창, 엔딩 연출·닫기: 같음
- 요소 위치·크기(px): 데스크톱(1280×800)·휴대폰(390×844) 모두 같음 (움직이는 장식 층 제외)
- 남는 차이: 숨겨진(`display:none`) 결과 창·전투 패널 안의 지난 글이 기존엔 남아 있고 React는 비움 → 화면에 보이지 않음
- 실제 모델(Colab)로는 아직 안 돌려 봤습니다.
