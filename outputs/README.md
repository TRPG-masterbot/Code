# 출력 — 배준호

<small>마지막 수정: 2026-12-09 11:30 (한국시간)</small>

플레이어 입력, 룰북·시나리오 검색 결과, 현재 게임 상태와 최근 대화를 받아
등장인물 대사와 장면 설명을 생성하고 게임 화면에 표시합니다.
수치·이동·거래·판정은 게임 코드가 확정하고, 출력은 그 결과를 표현합니다.

| 파일·폴더 | 역할 |
|---|---|
| `config.py` | common.config의 모델·서버 설정과 출력 한도 연결 |
| `connect.py` | 팀 검색·JSON·공개 조건 함수 연결과 준비 상태 확인 |
| `memory.py` | 접속자·인물별 대화 기억 |
| `answer.py` | 본문 생성·응답 검사·모델 진단 |
| `choices.py` | 후속 대화·현재 가능한 행동 추천 |
| `app.py` | 게임 세션과 Gradio 화면 실행 |
| `deploy.py` | 실행 중인 포트의 ngrok 외부 주소 연결 |
| `_core/` | 설정·연결·대화·생성·추천의 실제 핵심 구현 |
| `_context.py` | 핵심 함수가 모델·잠금·기억을 공유할 실행 공간 |
| `_runtime/` | 게임 진행·준비·거래·저장복원·진단·화면 보조 코드와 작은 자산 |

입력은 `inputs.Search.search_rag`와 `inputs.Packet.build_llm_handoff`,
시나리오는 `scenario.store.card_by_id`와 `scenario.rules.can_search`를 사용합니다.
룰북 검색은 팀의 `rulebook.graph.evidence`에 연결합니다.
팀 함수의 검색 순서나 공개 조건을 출력에서 다시 작성하지 않습니다.

```python
# 팀 공통 라이브러리 설치·Ollama 서버·모델 준비 후 실행
from outputs.app import launch
bae_demo = launch()
```

모듈 import만으로 설치·모델 다운로드·서버 실행은 하지 않습니다.
실행 시 이미 준비된 팀 검색 자료와 모델은 재사용합니다.
핵심 함수는 하나의 컨텍스트를 공유하고 게임별 상태·기억은 분리합니다.
`_core`와 `_runtime`은 파일 지문을 검사하므로 같은 배포 묶음을 사용합니다.

사용 기술: Python, Ollama·Qwen3.5 9B, Gradio, HTML·CSS·JavaScript, JSON.
룰북·시나리오 검색과 임베딩은 팀 모듈을 호출합니다.
