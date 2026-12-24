"""계정 도메인: 가입·로그인·로그인 유지(토큰)·서버 저장.

  controller.py  /api/auth/* HTTP (쿠키·상태 코드)
  dto.py         화면과 주고받는 모양 (Credentials 요청, Profile 응답)
  service.py     가입·로그인·토큰 회전·저장 흐름
  password.py    비밀번호 해시·연속 실패 잠금
  tokens.py      액세스 토큰 서명·확인, 리프레시 토큰 해시
  entity.py      DB 행 모양 (User, Token)
  repository.py  SQL
"""
