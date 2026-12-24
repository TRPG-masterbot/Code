// 로그인·가입 창. 부모가 ref.current.open()으로 열고, 성공하면 onDone({ name, saved_at })를 부른다
import { useImperativeHandle, useRef, useState } from "react";
import { api } from "../lib.js";
import "./account.css";

export default function Account({ ref, onDone }) {
  const dialog = useRef(null);
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useImperativeHandle(ref, () => ({
    open() { setPassword(""); setError(""); if (!dialog.current.open) dialog.current.showModal(); },
    get isOpen() { return !!(dialog.current && dialog.current.open); },
  }), []);

  // 로그인(kind="login") 또는 가입(kind="signup") 요청
  async function send(kind) {
    if (busy) return;
    setBusy(true); setError("");
    try {
      const account = await api("/api/auth/" + kind, { name, password });
      setPassword("");
      dialog.current.close();
      onDone(account);
    } catch (err) { setError(err.message); }
    finally { setBusy(false); }
  }

  return (
    <dialog className="help-dialog acct-dialog" aria-labelledby="acct-title" ref={dialog} onKeyDown={e => e.stopPropagation()}>
      <form onSubmit={e => { e.preventDefault(); send("login"); }}>
        <h2 id="acct-title">로그인</h2>
        <p className="acct-note">로그인하면 게임을 서버에 저장하고 어디서든 이어 할 수 있어요.</p>
        <label className="acct-field">아이디
          <input value={name} onChange={e => setName(e.target.value)} autoComplete="username" maxLength={20} autoFocus />
        </label>
        <label className="acct-field">비밀번호
          <input type="password" value={password} onChange={e => setPassword(e.target.value)} autoComplete="current-password" maxLength={128} />
        </label>
        <p className="acct-warn">다른 사이트에서 쓰는 비밀번호는 쓰지 마세요. 잊어버리면 찾을 수 없어요.</p>
        {error && <p className="acct-error" role="alert">{error}</p>}
        <div className="acct-buttons">
          <button className="btn primary" type="submit" disabled={busy}>로그인</button>
          <button className="btn" type="button" disabled={busy} onClick={() => send("signup")}>처음이면 가입</button>
          <button className="btn ghost" type="button" onClick={() => dialog.current.close()}>닫기</button>
        </div>
      </form>
    </dialog>
  );
}
