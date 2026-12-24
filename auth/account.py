"""가입 · 로그인 · 토큰 회전 · 로그아웃 · 서버 저장 흐름 (HTTP와 SQL은 모른다)."""
from auth import password, tokens
from auth.tokens import Expired, Retry
from database import accounts, db


def issue(conn, uid, group=None):
    """새 토큰 한 쌍 (액세스, 리프레시). 리프레시는 해시만 DB에. group: 이어 갈 로그인 묶음."""
    raw = tokens.fresh()
    accounts.insert(conn, tokens.fingerprint(raw), uid, group or tokens.family(), tokens.LONG)
    return tokens.sign(uid), raw


def signup(name, secret):
    """새 계정을 만들고 바로 로그인 → (계정 id, 토큰 한 쌍). 비밀번호 확인(오타 방지)은 화면에서만 한다."""
    name = password.check(name, secret)
    salt = password.salt()
    with db.get_connection() as conn:
        uid = accounts.create(conn, name, salt, password.digest(secret, salt))
        if uid is None:
            raise ValueError("이미 있는 아이디예요. 다른 아이디를 정해 주세요.")
        return uid, issue(conn, uid)


def login(name, secret):
    """아이디·비밀번호 확인 → (계정 id, 토큰 한 쌍). 연속으로 틀리면 잠시 잠근다."""
    name = password.check(name, secret)
    password.locked(name)
    with db.get_connection() as conn:
        row = accounts.find(conn, name)
        salt = row[1] if row else password.salt()
        if not password.same(secret, salt, row[2] if row else None):
            password.fail(name)
            raise ValueError("아이디 또는 비밀번호가 맞지 않아요.")
        password.clear(name)
        return row[0], issue(conn, row[0])


def rotate(raw):
    """리프레시 토큰 → (계정 id, 새 토큰 한 쌍). 이미 쓴 토큰이면 그 로그인 묶음을 전부 끊는다."""
    if not raw:
        raise Expired("로그인이 필요해요.")
    mark = tokens.fingerprint(raw)
    with db.get_connection() as conn:
        row = accounts.claim(conn, mark, tokens.GRACE)
        if not row:
            raise Expired("로그인이 만료됐어요. 다시 로그인해 주세요.")
        uid, group, alive, used, recent = row
        if used and recent:                     # 다른 탭이 방금 갱신함: 그 탭이 받은 새 쿠키로 다시 시도하면 된다
            raise Retry("잠시 뒤 다시 시도해 주세요.")
        if used:                                # 이미 쓴 토큰이 또 옴 = 누가 훔쳐 씀 → 이 로그인 전부 끊기
            accounts.cut(conn, group)
            conn.commit()                       # 아래 예외가 트랜잭션을 되돌리지 않게 먼저 확정
            print("[로그인] 리프레시 토큰 재사용 감지 - 해당 로그인 차단", flush=True)
            raise Expired("보안을 위해 로그아웃됐어요. 다시 로그인해 주세요.")
        if not alive:
            raise Expired("로그인이 만료됐어요. 다시 로그인해 주세요.")
        accounts.use(conn, mark)
        return uid, issue(conn, uid, group)


def logout(raw):
    """리프레시 토큰이 속한 로그인 묶음을 지운다 (액세스 토큰은 15분 안에 저절로 만료)."""
    if raw:
        accounts.drop(tokens.fingerprint(raw))


def profile(uid):
    """계정 id → 화면에 보낼 정보 { name, saved_at }."""
    row = accounts.profile(uid)
    if not row:
        raise Expired("계정을 찾을 수 없어요. 다시 로그인해 주세요.")
    return {"name": row[0], "saved_at": row[1]}


def keep(uid, data):
    """게임 저장 JSON을 계정에 저장 → 저장 시각."""
    return accounts.keep(uid, data)


def load(uid):
    """계정에 저장된 게임 JSON. 없으면 막는다."""
    data = accounts.load(uid)
    if data is None:
        raise ValueError("서버에 저장된 게임이 없어요.")
    return data
