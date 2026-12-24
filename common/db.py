"""Postgres 연결 (주소는 common/config.py의 DATABASE_URL). 테이블·쿼리는 각 도메인의 repository.py가 가진다."""
import psycopg

from common import config


def ready():
    """DATABASE_URL이 있는지 (없으면 입력 기록·로그인이 꺼진다)."""
    return bool(config.DATABASE_URL)


def connect():
    """새 연결 하나. with 블록이 끝나면 커밋하고 닫힌다."""
    if not config.DATABASE_URL:
        raise RuntimeError("DATABASE_URL이 설정되지 않았습니다.")
    return psycopg.connect(config.DATABASE_URL, connect_timeout=10)
