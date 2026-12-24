// 로그인·회원가입 창. 부모가 ref.current.open()으로 열고, 성공하면 onDone({ name, saved_at })를 부른다
// 처음에는 로그인 화면, 아래 작은 "회원가입"을 누르면 비밀번호 확인 칸이 있는 가입 화면으로 바뀐다
import { useImperativeHandle, useRef, useState } from "react";
import { api } from "../lib.js";
import "./account.css";

export default function Account({ ref, onDone }) {
  const dialog = useRef(null);
  const [mode, setMode] = useState("login");     // "login" | "signup"
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const signup = mode === "signup";
  const mismatch = signup && confirm !== "" && confirm !== password;   // 확인 칸을 적기 시작한 뒤에만 알림
  const ready = name.trim() !== "" && password !== "" && (!signup || confirm === password);

  useImperativeHandle(ref, () => ({
    open() { switchTo("login"); if (!dialog.current.open) dialog.current.showModal(); },
    get isOpen() { return !!(dialog.current && dialog.current.open); },
  }), []);

  // 로그인 ↔ 회원가입 화면 바꾸기 (비밀번호 칸은 비운다)
  function switchTo(next) {
    setMode(next); setPassword(""); setConfirm(""); setError("");
  }

  // 로그인 또는 가입 요청. 가입은 비밀번호 확인이 같을 때만 보낸다 (오타 방지라 화면에서만 확인)
  async function send(e) {
    e.preventDefault();
    if (busy || !ready) return;
    setBusy(true); setError("");
    try {
      const account = await api("/api/auth/" + mode, { name, password });
      switchTo("login");
      dialog.current.close();
      onDone(account);
    } catch (err) { setError(err.message); }
    finally { setBusy(false); }
  }

  return (
    <dialog className="help-dialog acct-dialog" aria-labelledby="acct-title" ref={dialog} onKeyDown={e => e.stopPropagation()}>
      <form onSubmit={send}>
        <div className="acct-head">
          <h2 id="acct-title">{signup ? "회원가입" : "로그인"}</h2>
          <button className="btn ghost small" type="button" onClick={() => dialog.current.close()}>닫기</button>
        </div>
        <p className="acct-note">{signup ? "가입하면 게임을 서버에 저장하고 어디서든 이어 할 수 있어요." : "로그인하면 서버에 저장한 게임을 이어 할 수 있어요."}</p>
        <label className="acct-field">아이디
          <input value={name} onChange={e => setName(e.target.value)} autoComplete="username" maxLength={20} autoFocus />
        </label>
        <label className="acct-field">비밀번호
          <input type="password" value={password} onChange={e => setPassword(e.target.value)}
            autoComplete={signup ? "new-password" : "current-password"} maxLength={128} />
        </label>
        {signup && <>
          <label className="acct-field">비밀번호 확인
            <input type="password" value={confirm} onChange={e => setConfirm(e.target.value)} autoComplete="new-password" maxLength={128}
              aria-invalid={mismatch} className={mismatch ? "acct-bad" : ""} />
          </label>
          {mismatch && <p className="acct-error" role="alert">비밀번호가 일치하지 않아요.</p>}
        </>}
        {error && <p className="acct-error" role="alert">{error}</p>}
        <button className="btn primary acct-submit" type="submit" disabled={busy || !ready}>{signup ? "가입하기" : "로그인"}</button>
        <p className="acct-switch">
          {signup
            ? <>이미 계정이 있나요? <button type="button" className="acct-link" onClick={() => switchTo("login")}>로그인</button></>
            : <>계정이 없나요? <button type="button" className="acct-link" onClick={() => switchTo("signup")}>회원가입</button></>}
        </p>
      </form>
    </dialog>
  );
}
