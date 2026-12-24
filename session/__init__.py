"""게임 세션 도메인: 브라우저의 게임 한 판을 팀 게임 진행(play/)에 잇는다.

  controller.py  /api/* 게임 경로 (새 게임·선택·자유 입력·저장·복원·개발자)
  service.py     GameService: 요청 → PlaySession 호출 → 화면용 JSON
  developer.py   개발자 패널 기능 (GameService가 물려받음)
  view.py        화면 표시용 한국어 이름표·변환
  provider.py    다른 도메인용 입구 (저장 JSON 꺼내기)
"""
