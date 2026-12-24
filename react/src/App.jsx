/* 「잠긴 종」 화면 (React). 판정·피해·상태 계산은 하지 않는다 — 서버(Python 엔진)가 준 결과를 보여 줄 뿐이다.
 * 흐름: 시작 → /api/meta → 메뉴 → startGame() /api/new → render()
 *       → 선택지 클릭·키 입력 choose() /api/choose → render() → … (자유 입력은 /api/free)
 * 서버 응답 r = { sid, mode, events, narration, state } — events는 기록창에, state는 상태창·선택지에 그린다.
 * 기존 web/app.js의 흐름·타이밍을 그대로 옮겼다. 소리는 audio.js의 window.Sound를 부른다. */
import { useEffect, useRef, useState } from "react";
import { CHOICE_KEYS, GROUP_ORDER, api, bgUrl, load, save, whoami } from "./lib.js";
import { turns } from "./turns.jsx";
import { saves } from "./saves.js";
import { Menu, CharSelect, Arena } from "./components/Screens.jsx";
import Game, { Thinking } from "./components/Game.jsx";
import { Dice } from "./components/Dice.jsx";
import { Chapter, Ending } from "./components/Effects.jsx";
import { Modal, Help } from "./components/Overlays.jsx";
import DevPanel from "./components/DevPanel.jsx";
import Account from "./components/Account.jsx";

const Sound = window.Sound;
// 플레이어가 맞았을 때 신음 목소리 (게임 데이터에는 성별이 없어서 초상 그림 기준)
const PLACEHOLDER = "자유 행동 입력 (예: 할빅에게 실종자에 대해 묻는다) — 현재 선택지와 연결되는 행동만 처리됩니다";

let keySeq = 0;
// 기록창 한 줄: cls(클래스)와 내용(node). k는 React가 줄을 구분하는 이름
const item = (cls, node) => ({ k: ++keySeq, cls, node });

export default function App() {
  // 흐름용 값 (비동기 요청 중에도 최신 값을 읽어야 해서 ref). 게임 규칙 상태는 여기 없고 서버에만 있다
  const G = useRef(null);
  if (!G.current) G.current = { sid: null, meta: null, data: null, mode: "story", pickChar: null, pickEnc: null, arenaChar: "bran",
    potions: "0", shownScene2: false, busy: false, chapter: false, numbered: [], screen: "menu", modalOpen: false,
    dev: load("bell_dev") === "1", entryId: 0, bgName: "", bgFlip: false, suggestTimer: null, stayRoom: "", stay: 0 };
  const g = G.current;

  // 화면에 보이는 값
  const [bootError, setBootError] = useState(null);
  const [meta, setMeta] = useState(null);
  const [screen, setScreen] = useState("menu");
  const [bg, setBgLayers] = useState({ a: "", b: "", on: "" });
  const [noBg, setNoBg] = useState(load("bell_bg") === "0");
  const [data, setData] = useState(null);
  const [talk, setTalk] = useState(null);
  const [placeholder, setPlaceholder] = useState(PLACEHOLDER);
  const [place, setPlace] = useState({ name: "", url: "", label: "" });
  const [entries, setEntries] = useState([]);
  const [scroll, setScroll] = useState(0);
  const [dialogue, setDialogue] = useState(null);
  const [modalBox, setModalBox] = useState(null);
  const [busy, setBusyState] = useState(false);
  const [dev, setDev] = useState(g.dev);
  const [soundOn, setSoundOn] = useState(false);
  const [tab, setTab] = useState("stats");
  const [sheetOpen, setSheetOpen] = useState(false);
  const [pickChar, setPickChar] = useState(null);
  const [pickEnc, setPickEnc] = useState(null);
  const [arenaChar, setArenaChar] = useState("bran");
  const [potions, setPotions] = useState("0");
  const [seed, setSeed] = useState("");
  const fileInput = useRef(null);
  const [freeText, setFreeText] = useState("");
  const [ending, setEnding] = useState(null);
  const [account, setAccount] = useState(null);   // 로그인 상태 { enabled, name, saved_at } (로그인 없는 서버면 null)
  const accountRef = useRef(null);

  const diceRef = useRef(null), chapterRef = useRef(null), helpRef = useRef(null), fxRef = useRef(null), gameRef = useRef(null), devRef = useRef(null);

  /* ---------------------------------------------------------------- 작은 도우미 */
  function setBusy(value) { g.busy = value; setBusyState(value); }
  function scrollLog() { setScroll(n => n + 1); }
  // 기록창에 묶음(entry) 하나 추가. 묶음 id를 돌려준다
  function addEntry(items) { const id = ++g.entryId; setEntries(es => [...es, { id, items }]); return id; }
  function appendTo(id, ...items) { setEntries(es => es.map(e => e.id === id ? { ...e, items: [...e.items, ...items] } : e)); }
  function replaceIn(id, k, next) { setEntries(es => es.map(e => e.id === id ? { ...e, items: e.items.map(x => x.k === k ? next : x) } : e)); }
  function removeFrom(id, k) { setEntries(es => es.map(e => e.id === id ? { ...e, items: e.items.filter(x => x.k !== k) } : e)); }
  function removeEntry(id) { setEntries(es => es.filter(e => e.id !== id)); }
  function flash(msg) { addEntry([item("ev damage", msg)]); scrollLog(); }
  function showDialogue(who, name, text) { setDialogue({ who, name, text }); }
  function hideDialogue() { setDialogue(null); }
  function modal(title, text, buttons, cls) { g.modalOpen = true; setModalBox({ title, text, buttons, cls }); }

  /* ---------------------------------------------------------------- 화면 전환·배경 */
  function show(name) {
    g.screen = name; setScreen(name);
    if (name === "menu") { setBg("village_square"); Sound.music("menu"); }
    if (name === "arena") { setBg("cloister_entry"); Sound.music("dungeon"); }
  }
  function go(name) { Sound.sfx("click"); show(name); }
  // 배경 두 장을 번갈아 쓰며 서서히 바꾼다 (CSS opacity 전환)
  function setBg(name) {
    if (!name || name === g.bgName) return;
    g.bgName = name; g.bgFlip = !g.bgFlip;
    const url = `url(${bgUrl(name)})`, flip = g.bgFlip;
    setBgLayers(b => flip ? { ...b, a: url, on: "a" } : { ...b, b: url, on: "b" });
  }

  /* ---------------------------------------------------------------- 턴 결과 그리기 (turns.jsx)·저장과 계정 (saves.js) */
  const { showScenarioCards, render, eventItem, renderState } = turns({ g, item, addEntry, appendTo, replaceIn, removeFrom, scrollLog, flash,
    showDialogue, hideDialogue, modal, show, setBg, setData, setPlace, setTalk, setPlaceholder, setEntries, setEnding, arenaAgain,
    diceRef, chapterRef, fxRef, gameRef });
  const { openSaveFile, restoreGame, continueCloud, logout, openMenu } = saves({ g, item, setBusy, modal, fileInput, setDev, setFreeText,
    setSheetOpen, hideDialogue, setEntries, show, render, eventItem, scrollLog, setAccount, accountRef, account });

  /* ---------------------------------------------------------------- 게임 시작·진행 */
  async function startGame(body) {
    const q = new URLSearchParams(location.search);   // 시험용: ?start=ending&v=rota|sera|halvik|self&answer=1&easy=1 (design 시험 서버만 처리)
    if (q.get("start") && !body.combat) body = { ...body, start: q.get("start"), v: q.get("v"), easy: q.get("easy"), answer: q.get("answer") };
    try {
      const r = await api("/api/new", { ...body, dev: g.dev });
      g.sid = r.sid; g.mode = r.mode; g.shownScene2 = false;
      setEntries([]); hideDialogue();
      show("game");
      render(r, body.combat ? "전투 시험장 입장" : null);
      if (r.mode === "story" && r.state) chapterRef.current.show(r.state.scene, r.state.scene_title);   // 새 게임: 챕터 1 화면
    } catch (err) { alert(err.message); }
  }
  function arenaAgain() { return startGame({ char: g.arenaChar, combat: g.pickEnc, potions: Number(g.potions || 0) }); }

  // 모델이 글을 쓰는 데 몇 초~수십 초 걸린다. 기다리는 동안 기록창에 "쓰는 중"을 보여 준다
  async function withThinking(call) {
    let id = null;
    if (g.meta && g.meta.bae) { id = addEntry([item("ev say muted", <Thinking t0={Date.now()} />)]); scrollLog(); }
    try { return await call(); }
    finally { if (id != null) removeEntry(id); }
  }

  async function choose(c, confirmed = false) {
    if (g.busy || g.chapter || c.disabled) return;
    if (c.confirm && !confirmed) {
      return modal("암벽 하강", c.confirm, [["내려간다", () => choose(c, true), "primary"], ["취소"]]);
    }       // 챕터 화면이 떠 있는 동안은 선택 불가
    setBusy(true); Sound.sfx("click");
    try { await render(await withThinking(() => api("/api/choose", { sid: g.sid, id: c.id, revision: c.revision, method: c.method, plan_id: c.plan_id })), c.label); }   // 주사위가 멈출 때까지 다음 입력을 막는다
    catch (err) { flash(err.message); }
    finally { setBusy(false); }
  }

  async function free(e) {
    e.preventDefault();
    const text = freeText.trim();
    if (!text || g.busy) return;
    // 선택지 번호(1~9, a~z) 한 글자만 쳤으면 그 선택지를 누른 것으로 본다 (확인 대기 중 "1" = 실행)
    const hit = text.length === 1 ? (g.numbered || [])[CHOICE_KEYS.indexOf(text.toLowerCase())] : null;
    if (hit) { setFreeText(""); return choose(hit); }
    setBusy(true);
    // 보낸 글은 답을 기다리기 전에 기록창에 먼저 올리고 입력칸을 비운다 — 기다리는 동안 다음 말을 미리 적어 둘 수 있다
    const you = item("you", text), id = addEntry([you]);
    setFreeText(""); scrollLog();
    try {
      const r = await withThinking(() => api("/api/free", { sid: g.sid, text }));
      const f = r.free;
      if (f.engine === "bae") {                   // 통합 노트북: 입력 해석·실행·서술을 서버가 모두 끝내고 돌려준다
        await render(r, null, id);
      } else if (!f.matched) {
        // 엔진이 처리하지 못한 입력: GM의 서술이 오면 그것이 답이다. 서술이 없을 때만 "처리할 수 없음"을 보여 준다.
        renderState(r.state);
        const fallback = () => {
          appendTo(id, item("ev say", <>{f.message}{f.suggestions.length ? <><br /><span className="muted">비슷한 선택지: {f.suggestions.join(" · ")}</span></> : null}</>));
          scrollLog();
        };
        showScenarioCards(f, g.sid, id, fallback);
      } else {
        replaceIn(id, you.k, { ...you, node: `${text}  →  ${f.matched}` });
        await render(r, null, id);
        showScenarioCards(f, g.sid);
      }
    } catch (err) {                               // 실패하면 먼저 올린 글을 거두고, 입력칸이 비어 있으면 그 글을 되돌려 다시 보낼 수 있게 한다
      removeEntry(id); setFreeText(cur => cur || text);
      flash(err.message);
    }
    finally { setBusy(false); }
  }

  async function retry(turn) {
    const sid = g.sid;
    if (g.busy || g.chapter || !sid || !Number.isInteger(turn) || turn <= 0) return;
    setBusy(true);
    try {
      const result = await withThinking(() => api("/api/retry", { sid, turn_id: turn }));
      if (g.sid === sid) await render(result);
    } catch (error) {
      flash(error.message);
      // 장소 이동 등으로 오래된 재시도 버튼은 서버의 현재 상태에 맞춘다
      try {
        const current = await api("/api/state?sid=" + encodeURIComponent(sid));
        if (g.sid === sid && current.state) { g.data = current.state; renderState(current.state); }
      } catch (_) { setData(d => d ? { ...d, retry_turn_id: null } : d); }
    } finally { setBusy(false); }
  }

  async function suggest(x) {
    if (g.busy) return; setBusy(true); Sound.sfx("click");
    try { await render(await withThinking(() => api("/api/suggest", { sid: g.sid, index: x.index })), x.label); }
    catch (err) { flash(err.message); } finally { setBusy(false); }
  }

  /* ---------------------------------------------------------------- 위 막대 버튼 */
  function toggleBg() { setNoBg(off => { save("bell_bg", off ? "1" : "0"); return !off; }); }
  // 개발자 보기: 근거 카드·서술 시간 표시. 게임 중이면 서버의 개발자 모드(피해 무시·판정 항상 성공·전체 선택지)도 같이 켜고 끈다
  async function toggleDev() {
    g.dev = !g.dev; setDev(g.dev);
    save("bell_dev", g.dev ? "1" : "0");
    if (g.sid && g.mode === "story") {
      try { render(await api("/api/developer", { sid: g.sid, on: g.dev })); } catch (err) { alert(err.message); }
    }
  }
  /* ---------------------------------------------------------------- 개발자 도구 (톱니바퀴) */
  // 서버 개발자 API 하나를 부르고 결과를 그린다. reset이면 기록창을 비우고 그 시점 글 전체로 다시 그린다 (되돌리기)
  async function devCall(path, body, label) {
    if (g.busy || g.chapter) return;
    setBusy(true);
    try {
      const r = await api(path, { sid: g.sid, ...body });
      if (r.reset) { setEntries([]); hideDialogue(); }
      await render(r, label);
    } catch (err) { flash(err.message); }
    finally { setBusy(false); }
  }
  const devtools = {
    toggleDev,
    dice: (ev, quick) => diceRef.current.show(ev, quick, true),   // 그림만 (기록창·상태 그대로), 애니메이션 줄이기 설정 무시
    talk: name => devCall("/api/dev/talk", { name }, `[개발자] ${name}에게 바로 이동`),
    battle: (monster, count) => devCall("/api/dev/battle", { monster, count }, `[개발자] 시험 전투 시작`),
    grant: key => devCall("/api/dev/grant", { key }, null),
    go: room => devCall("/api/dev/go", { room }, "[개발자] 엔딩 장소로 이동"),
    chapter: scene => devCall("/api/dev/chapter", { scene }, `[개발자] ${scene}장으로 이동`),
    engine: action => devCall("/api/dev/engine", { action }, action === "win" ? "[개발자] 전투 즉시 승리" : "[개발자] 완전 회복"),
    save: label => devCall("/api/dev/save", { label }, null),
    restore: id => devCall("/api/dev/restore", { id }, null),
  };

  function toggleSound() { Sound.enable(!Sound.enabled); setSoundOn(Sound.enabled); if (Sound.enabled) Sound.sfx("bell"); }
  /* ---------------------------------------------------------------- 시작할 때 한 번 */
  // 최신 함수를 담아 두는 곳 (한 번만 등록하는 키 입력에서 부른다)
  const latest = useRef(null);
  latest.current = { choose };

  useEffect(() => {
    // 키보드: 목록 왼쪽 키(1~9, 그다음 a~z)를 누르면 그 선택지를 고른다
    const onKey = e => {
      if ((helpRef.current && helpRef.current.isOpen) || (devRef.current && devRef.current.isOpen) || g.screen !== "game" || e.target.tagName === "INPUT" || g.modalOpen) return;
      const at = e.key.length === 1 ? CHOICE_KEYS.indexOf(e.key.toLowerCase()) : -1;
      if (at < 0 || e.ctrlKey || e.metaKey || e.altKey) return;
      const hit = (g.numbered || [])[at];
      if (hit) latest.current.choose(hit);
    };
    document.addEventListener("keydown", onKey);
    // 소리는 처음부터 켜진 상태로 시작한다. 브라우저가 자동재생을 막으면 첫 클릭·키 입력 순간에 푼다
    const unlocks = ["pointerdown", "keydown", "touchstart"].map(ev => {
      const once = () => { Sound.unlock(); document.removeEventListener(ev, once); };
      document.addEventListener(ev, once);
      return [ev, once];
    });
    // 서버 정보 받기 → 메뉴
    (async () => {
      try { g.meta = await api("/api/meta"); setMeta(g.meta); }
      catch (err) { setBootError(err.message); return; }
      whoami().then(setAccount).catch(() => setAccount(null));   // 로그인 기능이 없는 서버(코랩 등)면 숨김
      if (Sound.wanted()) Sound.enable(true);       // 처음부터 소리 켬 (show("menu")가 메뉴 음악을 건다)
      setSoundOn(Sound.enabled);
      show("menu");
    })();
    return () => { document.removeEventListener("keydown", onKey); unlocks.forEach(([ev, fn]) => document.removeEventListener(ev, fn)); };
    // 처음 한 번만
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // 배경 끄기 설정은 body 클래스로 (CSS가 body.no-bg를 본다)
  useEffect(() => { document.body.classList.toggle("no-bg", noBg); }, [noBg]);

  if (bootError) return <p style={{ padding: 24 }}>서버에 연결할 수 없습니다: {bootError}</p>;

  // 선택지를 구역 순서대로 묶고, 보이는 순서대로 번호(1~9 키)를 매긴다
  const groups = [];
  if (data) {
    const byGroup = {};
    data.choices.forEach(c => (byGroup[c.group] = byGroup[c.group] || []).push(c));
    GROUP_ORDER.forEach(k => { if (byGroup[k]) groups.push([k, byGroup[k]]); });
  }
  g.numbered = groups.flatMap(([, list]) => list).filter(c => !c.disabled);

  const view = { active: screen === "game", data, talk, placeholder, place, entries, scroll, dialogue, busy, dev, noBg, soundOn,
    tab, sheetOpen, freeText, groups, sid: g.sid };
  const actions = { help: b => helpRef.current.open(b), devtools: b => devRef.current.open(b), toggleBg, toggleDev, toggleSound, togglePanel: () => setSheetOpen(o => !o),
    menu: openMenu, hideDialogue, retry, choose, suggest, free, freeText: setFreeText, tab: setTab };

  return (
    <>
      {/* 배경 두 장(bg-a/bg-b)을 번갈아 쓴다 */}
      <div id="bg" className="bg">
        <div className={"bg-layer" + (bg.on === "a" ? " show" : "")} id="bg-a" style={bg.a ? { backgroundImage: bg.a } : undefined}></div>
        <div className={"bg-layer" + (bg.on === "b" ? " show" : "")} id="bg-b" style={bg.b ? { backgroundImage: bg.b } : undefined}></div>
        <div className="vignette"></div><div className="fog"></div>
      </div>

      {/* 물 일렁임용 왜곡 필터(장식) */}
      <svg width="0" height="0" style={{ position: "absolute" }} aria-hidden="true"><filter id="water-warp" x="0" y="0" width="100%" height="100%" colorInterpolationFilters="sRGB">
        <feTurbulence type="fractalNoise" baseFrequency="0.006 0.018" numOctaves="2" seed="4" result="n"><animate attributeName="baseFrequency" dur="16s" values="0.006 0.018;0.009 0.024;0.006 0.018" repeatCount="indefinite" /></feTurbulence>
        <feDisplacementMap in="SourceGraphic" in2="n" scale="16" xChannelSelector="R" yChannelSelector="G" />
      </filter></svg>

      <input id="save-file-input" ref={fileInput} type="file" hidden accept=".json,application/json" onChange={restoreGame} />
      <Menu onLoadGame={openSaveFile} account={account} onContinue={continueCloud} onAccount={() => accountRef.current.open()} onLogout={logout}
        active={screen === "menu"} meta={meta} soundOn={soundOn} onGo={go} onHelp={b => helpRef.current.open(b)} onSound={toggleSound} />
      <CharSelect active={screen === "charselect"} meta={meta} pick={pickChar} seed={seed}
        onPick={id => { Sound.sfx("click"); g.pickChar = id; setPickChar(id); }} onSeed={setSeed}
        onStart={() => startGame({ char: g.pickChar, seed: seed === "" ? null : Number(seed) })} onGo={go} />
      <Arena active={screen === "arena"} meta={meta} enc={pickEnc} hero={arenaChar} potions={potions}
        onEnc={id => { Sound.sfx("click"); g.pickEnc = id; setPickEnc(id); }}
        onHero={id => { Sound.sfx("click"); g.arenaChar = id; setArenaChar(id); }}
        onPotions={value => { g.potions = value; setPotions(value); }} onStart={arenaAgain} onGo={go} />
      <Game v={view} on={actions} screenRef={gameRef} />

      <Chapter ref={chapterRef} onBlock={value => { g.chapter = value; }} />
      {ending ? <Ending key={ending.n} seq={ending.seq}
        onClose={() => { g.chapter = false; Sound.sfx("click"); show("menu"); }}
        onHidden={() => setEnding(null)} /> : <div id="ending" className="ending hidden" aria-hidden="true"></div>}
      <Dice ref={diceRef} />
      <Modal box={modalBox} onClose={() => { g.modalOpen = false; setModalBox(null); }} />
      <Help ref={helpRef} />
      <Account ref={accountRef} onDone={a => setAccount({ enabled: true, ...a })} />
      <DevPanel ref={devRef} v={{ sid: g.sid, dev, story: g.mode === "story", combat: !!(data && data.combat) }} on={devtools} />
      <div id="hit-fx" aria-hidden="true" ref={fxRef}></div>
    </>
  );
}
