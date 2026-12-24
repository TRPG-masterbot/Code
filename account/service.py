"""가입 · 로그인 · 토큰 회전 · 로그아웃 · 서버 저장 흐름 (HTTP와 SQL은 모른다)."""
from account import password, repository, tokens
from account.dto import Profile
from account.tokens import Expired, Retry
from common import db


def issue(conn, uid, group=None):
    """새 토큰 한 쌍 (액세스, 리프레시). 리프레시는 해시만 DB에. group: 이어 갈 로그인 묶음."""
    raw = tokens.fresh()
    repository.insert(conn, tokens.fingerprint(raw), uid, group or tokens.family(), tokens.LONG)
    return tokens.sign(uid), raw


def signup(form):
    """Credentials → 새 계정을 만들고 바로 로그인 → (계정 id, 토큰 한 쌍)."""
    salt = password.salt()
    with db.connect() as conn:
        uid = repository.create(conn, form.name, salt, password.digest(form.password, salt))
        if uid is None:
            raise ValueError("이미 있는 아이디예요. 다른 아이디를 정해 주세요.")
        return uid, issue(conn, uid)


def login(form):
    """Credentials 확인 → (계정 id, 토큰 한 쌍). 연속으로 틀리면 잠시 잠근다."""
    password.locked(form.name)
    with db.connect() as conn:
        user = repository.find(conn, form.name)
        salt = user.salt if user else password.salt()
        if not password.same(form.password, salt, user.hash if user else None):
            password.fail(form.name)
            raise ValueError("아이디 또는 비밀번호가 맞지 않아요.")
        password.clear(form.name)
        return user.id, issue(conn, user.id)


def rotate(raw):
    """리프레시 토큰 → (계정 id, 새 토큰 한 쌍). 이미 쓴 토큰이면 그 로그인 묶음을 전부 끊는다."""
    if not raw:
        raise Expired("로그인이 필요해요.")
    mark = tokens.fingerprint(raw)
    with db.connect() as conn:
        token = repository.claim(conn, mark, tokens.GRACE)
        if not token:
            raise Expired("로그인이 만료됐어요. 다시 로그인해 주세요.")
        if token.used and token.recent:         # 다른 탭이 방금 갱신함: 그 탭이 받은 새 쿠키로 다시 시도하면 된다
            raise Retry("잠시 뒤 다시 시도해 주세요.")
        if token.used:                          # 이미 쓴 토큰이 또 옴 = 누가 훔쳐 씀 → 이 로그인 전부 끊기
            repository.cut(conn, token.family)
            conn.commit()                       # 아래 예외가 트랜잭션을 되돌리지 않게 먼저 확정
            print("[로그인] 리프레시 토큰 재사용 감지 - 해당 로그인 차단", flush=True)
            raise Expired("보안을 위해 로그아웃됐어요. 다시 로그인해 주세요.")
        if not token.alive:
            raise Expired("로그인이 만료됐어요. 다시 로그인해 주세요.")
        repository.use(conn, mark)
        return token.user, issue(conn, token.user, token.family)


def logout(raw):
    """리프레시 토큰이 속한 로그인 묶음을 지운다 (액세스 토큰은 15분 안에 저절로 만료)."""
    if raw:
        repository.drop(tokens.fingerprint(raw))


def profile(uid):
    """계정 id → Profile (아이디·마지막 저장 시각만)."""
    row = repository.summary(uid)
    if not row:
        raise Expired("계정을 찾을 수 없어요. 다시 로그인해 주세요.")
    return Profile(row[0], row[1])


def keep(uid, data):
    """게임 저장 JSON을 계정에 저장 → 저장 시각."""
    return repository.keep(uid, data)


def load(uid):
    """계정에 저장된 게임 JSON. 없으면 막는다."""
    data = repository.load(uid)
    if data is None:
        raise ValueError("서버에 저장된 게임이 없어요.")
    return data
