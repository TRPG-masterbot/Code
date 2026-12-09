"""출력 — 배준호: 이미 실행된 게임 포트에 ngrok 주소를 연결합니다.

마지막 수정: 2026-12-09 11:30 (한국시간)

설치·인증·터널 실행은 사용자가 open_ngrok를 호출할 때만 수행합니다.
다른 프로그램의 터널이나 서버는 종료하지 않습니다.
"""
import os


def _token(explicit=None):
    if explicit:
        return explicit
    value = os.environ.get('NGROK_TOKEN') or os.environ.get('NGROK_AUTHTOKEN')
    if value:
        return value
    try:
        from google.colab import userdata
    except ImportError:
        return None
    for name in ('NGROK_TOKEN', 'ngrok_key'):
        try:
            value = userdata.get(name)
        except Exception:
            continue
        if value:
            return value
    return None


def open_ngrok(demo=None, *, port=None, token=None):
    """실행 중인 Gradio나 웹 서버의 포트에 외부 주소를 만듭니다."""
    port = port or getattr(demo, 'server_port', None)
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError('게임 화면을 먼저 실행하고 실제 서버 포트를 전달하세요.')
    secret = _token(token)
    if not secret:
        raise RuntimeError('Colab 보안 비밀에 NGROK_TOKEN을 추가하고 노트북 액세스를 켜 주세요.')
    try:
        from pyngrok import ngrok
    except ImportError as error:
        raise RuntimeError('외부 주소가 필요하면 먼저 %pip install pyngrok를 실행하세요.') from error
    ngrok.set_auth_token(secret)
    return ngrok.connect(port, 'http').public_url
