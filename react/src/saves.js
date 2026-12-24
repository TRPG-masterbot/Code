// 저장·불러오기와 계정: 파일 저장·불러오기, 내 계정 저장·이어하기, 로그아웃, 게임 중 메뉴
// App이 가진 상태·도우미를 x로 받아 그 위에서 도는 함수들을 돌려준다 (함수 본문은 App에 있던 그대로)
import { api, authed, save } from "./lib.js";

// App의 상태·도우미(x)로 저장·계정 함수들을 만든다. App이 그릴 때마다 새로 만들어 최신 상태를 본다
export function saves(x) {
  const { g, item, setBusy, modal, fileInput, setDev, setFreeText, setSheetOpen, hideDialogue, setEntries, show, render, eventItem,
    scrollLog, setAccount, accountRef, account } = x;

  // 저장 원본의 금액과 대화는 화면용 gp 변환을 거치지 않는다.
  async function saveGame() {
    if (!g.sid || g.busy) return;
    setBusy(true);
    try {
      const response = await fetch("/api/save?sid=" + encodeURIComponent(g.sid), { cache: "no-store" });
      if (!response.ok) throw new Error((await response.json()).error || "저장할 수 없습니다.");
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = "잠긴종_저장.json";
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (err) { modal("저장하지 못했습니다", err.message, [["닫기"]]); }
    finally { setBusy(false); }
  }

  function openSaveFile() {
    if (!g.busy) fileInput.current.click();
  }

  async function restoreGame(event) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file || g.busy) return;
    setBusy(true);
    try {
      if (file.size > (g.meta?.max_save_bytes || 10000000)) throw new Error("저장 파일은 10 MB까지 지원합니다.");
      let data;
      try { data = JSON.parse((await file.text()).replace(/^\uFEFF/, "")); }
      catch { throw new Error("게임에서 저장한 JSON 파일을 선택해 주세요."); }
      await applyRestore(data);
    } catch (err) { modal("불러오지 못했습니다", err.message, [["닫기"]]); }
    finally { setBusy(false); }
  }

  // 저장 데이터(파일이든 서버든)를 기존 복원 API로 적용하고 게임 화면을 다시 그린다
  async function applyRestore(data) {
    const result = await api("/api/restore", { sid: g.sid, data });
    g.sid = result.sid;
    g.chapter = false; g.dev = false; g.stayRoom = "";
    setDev(false); save("bell_dev", "0");
    setFreeText(""); setSheetOpen(false); hideDialogue();
    const history = [];
    for (const msg of result.restored_messages || []) {
      const text = typeof msg.content === "string" ? msg.content :
        Array.isArray(msg.content) ? msg.content.map(row => row?.text || "").filter(Boolean).join("\n") : "";
      if (!text || !["user", "assistant"].includes(msg.role)) continue;
      const line = msg.role === "user" ? item("you", text) :
        eventItem({ kind: msg.kind === "narration" ? "narr" : "say", text, speaker_name: msg.speaker });
      history.push({ id: ++g.entryId, items: [line] });
    }
    setEntries(history);
    show("game");
    render(result);
    scrollLog();
  }

  // 서버에 저장된 내 게임으로 이어하기
  async function continueCloud() {
    if (g.busy) return;
    setBusy(true);
    try { await applyRestore((await authed("/api/auth/load")).data); }
    catch (err) { authFail(err, "불러오지 못했습니다"); }
    finally { setBusy(false); }
  }

  // 로그인 API 실패: 로그인이 끝났으면(expired) 로그아웃 상태로 바꾸고 다시 로그인을 권한다
  function authFail(err, title) {
    if (!err.expired) return modal(title, err.message, [["닫기"]]);
    setAccount(a => ({ ...a, name: null, saved_at: null }));
    modal(title, err.message, [["다시 로그인", () => accountRef.current.open(), "primary"], ["닫기"]]);
  }

  // 지금 게임을 내 계정에 저장 (계정마다 하나, 덮어씀)
  async function saveCloud() {
    if (!g.sid || g.busy) return;
    setBusy(true);
    try {
      const r = await authed("/api/auth/save", { sid: g.sid });
      setAccount(a => ({ ...a, saved_at: r.saved_at }));
      modal("저장했습니다", "메인 메뉴의 이어하기에서 언제든 이어 할 수 있어요.", [["닫기"]]);
    } catch (err) { authFail(err, "저장하지 못했습니다"); }
    finally { setBusy(false); }
  }

  // 로그아웃 (서버 저장은 계정에 그대로 남는다)
  async function logout() {
    try { await api("/api/auth/logout", {}); } catch { /* 이미 끊긴 로그인이면 그냥 화면만 바꾼다 */ }
    setAccount(a => ({ ...a, name: null, saved_at: null }));
  }

  function openMenu() {
    if (g.busy) return;
    const buttons = [["계속하기", null, "primary"]];
    if (account?.name) buttons.push(["내 계정에 저장하기", saveCloud]);
    if (g.meta?.save_available) buttons.push(["게임 저장하기", saveGame], ["저장 파일 불러오기", openSaveFile]);
    buttons.push(["메인 메뉴로", () => show("menu")]);
    modal("메뉴", g.meta?.save_available ? "저장한 JSON 파일로 모험을 이어갈 수 있습니다." : "", buttons);
  }

  return { openSaveFile, restoreGame, continueCloud, logout, openMenu };
}
