"""다른 도메인이 부르는 입구: 입력 문장 하나를 기록한다 (DB가 없으면 아무것도 안 함)."""
import hashlib

from common import db
from inputlog import repository


def record(sid, text):
    """세션 id는 해시로 바꿔 저장한다 (원래 id로 게임 세션을 찾을 수 없게)."""
    if not db.ready() or not text or not text.strip():
        return
    repository.insert(hashlib.sha256(sid.encode("utf-8")).hexdigest(), text)
