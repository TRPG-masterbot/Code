/* 「잠긴 종」 화면 (React). 판정·피해·상태 계산은 하지 않는다 — 서버(Python 엔진)가 준 결과를 보여 줄 뿐이다.
 * 흐름: 시작 → /api/meta → 메뉴 → startGame() /api/new → render()
 *       → 선택지 클릭·키 입력 choose() /api/choose → render() → … (자유 입력은 /api/free)
 * 서버 응답 r = { sid, mode, events, narration, state } — events는 기록창에, state는 상태창·선택지에 그린다.
 * 기존 web/app.js의 흐름·타이밍을 그대로 옮겼다. 소리는 audio.js의 window.Sound를 부른다. */
import { useEffect, useRef, useState } from "react";
import { BG, CHOICE_KEYS, GROUP_ORDER, SUGGEST_AFTER, api, authed, bgUrl, load, save, whoami } from "./lib.js";
import { endingSequence } from "./ending.js";
import { Menu, CharSelect, Arena } from "./components/Screens.jsx";
import Game, { Rich, Thinking } from "./components/Game.jsx";
import { Dice, Chapter, Ending } from "./components/Effects.jsx";
import { Modal, Help } from "./components/Overlays.jsx";
import DevPanel from "./components/DevPanel.jsx";
import Account from "./components/Account.jsx";

const Sound = window.Sound;
// 플레이어가 맞았을 때 신음 목소리 (게임 데이터에는 성별이 없어서 초상 그림 기준)
const VOICE = { bran: "m", harin: "f", seo: "m", maren: "f" };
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

  // 시나리오 RAG가 찾아 준 카드와 따로 받는 서술을 기록창에 보여 준다 (서버가 free.cards·rag_id를 줄 때만)
  // 서술을 기다리는 동안에도 선택지·자유 입력은 그대로 쓸 수 있다 (busy를 잡지 않음). 근거 카드와 시간은 개발자 보기에서만
  function showScenarioCards(f, sid, entryId = null, onFail = null) {
    const cards = f.cards;
    let id = entryId;
    const append = (...its) => { if (id == null) id = addEntry([]); appendTo(id, ...its); };
    const cardsBox = () => {
      if (!g.dev || !cards || !cards.length) return;
      append(item("ev say muted", <b>근거로 쓴 카드</b>));
      for (const c of cards) {
        const snippet = c.text.length > 70 ? c.text.slice(0, 70) + "…" : c.text;
        append(item("ev say muted", <>{c.label}{c.room ? " · " + c.room : ""} (유사도 {c.sim})<br />{snippet}</>));
      }
    };
    if (!f.rag_id) {                              // 서술을 만들지 않는 경우
      if (onFail) onFail();
      cardsBox(); if (id != null) scrollLog();
      return;
    }
    const box = item("ev say muted", <Thinking t0={Date.now()} />);
    append(box); scrollLog();
    api("/api/rag_narrate", { sid, rag_id: f.rag_id }).then(r => {
      if (r.narration) {
        replaceIn(id, box.k, { ...box, cls: "ev say", node: <>{r.narration}{g.dev ? <div className="muted" style={{ fontSize: ".8em" }}>{r.seconds}초 · 시도 {r.tries}번</div> : null}</> });
        if (onFail) append(item("ev say muted", <small>게임 상태는 바뀌지 않았습니다. 진행하려면 아래 선택지를 고르세요.</small>));
      } else {                                    // 서술 실패: 플레이어에게는 "처리할 수 없음"과 선택지를, 원인은 개발자 보기에서만
        removeFrom(id, box.k);
        if (onFail) onFail();
        if (!onFail || g.dev) append(item("ev say muted", <i>서술을 만들지 못했습니다 ({r.error || "알 수 없는 오류"}).</i>));
      }
      cardsBox(); scrollLog();
    }).catch(err => { replaceIn(id, box.k, { ...box, node: <i>서술 요청 실패: {err.message}</i> }); if (onFail) onFail(); });
  }

  /* ---------------------------------------------------------------- 결과 그리기 */
  // 한 행동에 나온 판정을 차례로 굴린다 (함정 구원 → 근력 판정처럼). 마지막 판정이 멈추면 끝나는 Promise.
  // 앞의 판정은 결과를 보여 준 뒤 다음으로: 전투 중엔 잠깐(0.5초)만, 판정 틀은 결과가 사라지거나 화면을 누르면
  async function rollAll(checks, fight) {
    for (let i = 0; i < checks.length; i++) {
      await diceRef.current.show(checks[i], fight);
      const last = i === checks.length - 1;
      if (last) break;
      if (fight) await new Promise(done => setTimeout(done, 500));
      else await diceRef.current.gone();
    }
  }

  // 서버 응답 하나를 화면에 반영: 플레이어 행동 → (주사위가 있으면 굴림) → 결과 글·대화 창·상태창·선택지 → 결과 창 판단
  // 주사위가 있으면 결과(기록창 글, HP, 선택지)는 주사위가 멈춘 뒤에 보인다 — 미리 들키지 않게.
  // label = 기록창 맨 위에 보일 플레이어 행동. 결과가 다 보인 순간 끝나는 Promise를 돌려준다
  function render(r, label, entryId = null) {     // entryId: 플레이어 행동 줄을 이미 올려 둔 묶음 (있으면 label로 새로 만들지 않고 거기에 결과를 붙인다)
    const prev = r.restored_messages ? null : g.data;
    g.data = r.state; g.mode = r.mode;
    const items = [], talks = [];
    const checks = [];
    let sfx = [], heroHurt = 0, fell = false;       // heroHurt: 이번 응답에서 플레이어가 받은 피해 횟수, fell: 추락 여부
    const struck = [];                              // 맞은 몬스터
    for (const ev of r.events) {
      const node = eventItem(ev);
      if (node) items.push(node);
      if (ev.kind === "check" && (ev.data.roll || ev.data.total != null)) checks.push(ev);
      if (ev.data && ev.data.fall_ft) fell = true;
      if (ev.kind === "damage") {
        if (ev.data.target) { sfx.push("hit"); struck.push(ev.data.target); }
        else heroHurt++;                             // 몬스터가 대상이 아니면 플레이어가 맞은 것
      }
      if (ev.kind === "status" && /회복/.test(ev.text)) sfx.push("heal");
      if (ev.kind === "card" && ev.speaker) talks.push(() => showDialogue(ev.speaker, ev.speaker_name, ev.text.replace(/^\[[^\]]+\]\s*/, "")));
      if (ev.kind === "say" && ev.speaker) talks.push(() => showDialogue(ev.speaker, ev.speaker_name, ev.text.replace(/\*\*/g, "")));
      if (ev.kind === "move") talks.push(hideDialogue);
    }
    if (r.narration) items.push(item("ev narr", r.narration));

    // 플레이어 행동은 바로 기록창에 (결과는 아래 reveal에서 같은 묶음 뒤에 붙인다)
    const id = entryId ?? (label ? addEntry([item("you", label)]) : null);
    if (label && entryId == null) scrollLog();

    // 결과 보여 주기: 기록창 글, 대화 창, 상태창·선택지, 결과 창
    const reveal = () => {
      talks.forEach(f => f());
      if (items.length) {
        if (id != null) appendTo(id, ...items);
        else addEntry(items);
        scrollLog();
      }
      if (r.notice) flash(r.notice);                // 모델 연결 실패 등
      renderState(r.state);
      afterTurn(prev, r);
      pollSuggestions(r);
    };
    // 맞는 연출(몬스터 흔들림·화면 흔들림)
    const hits = delay => {
      struck.forEach(hitEnemy);
      if (heroHurt || fell) setTimeout(() => heroHit(fell), delay);
    };

    // 개발자 모드면 주사위 연출 없이 바로 결과 (굴린 값은 기록창 🎲 줄에 그대로 남는다). 패널의 주사위 미리보기는 따로 굴린다
    if (checks.length && !g.dev) {                  // 주사위가 멈추면 (건너뛰면 그만큼 빨리) 결과
      const fight = !!((prev && prev.combat) || (r.state && r.state.combat));   // 전투 중엔 작고 짧게 (턴마다 굴리니까)
      // 장면이 바뀌거나 끝나는 판정이면 결과를 본 뒤(사라지거나 한 번 더 누른 뒤)에 챕터·결말·게임 오버 화면을 띄운다
      const big = !!(prev && r.state && (r.state.scene > prev.scene || r.state.ended));
      return rollAll(checks, fight)
        .then(() => big ? diceRef.current.gone() : null)
        .then(() => { reveal(); hits(fight ? 200 : 500); });
    }
    reveal();
    sfx.forEach((s, i) => setTimeout(() => Sound.sfx(s), i * 120));
    hits(120);
    return Promise.resolve();
  }

  // 이벤트 종류(kind)별 기록창 모양. 종류 목록은 game/events.py Event.kind 주석 참고
  function eventItem(ev) {
    if (ev.silent) return null;                   // 주사위·효과음용 사건: 글은 이미 다른 사건으로 나갔다
    const t = String(ev.text ?? "");
    switch (ev.kind) {
      case "narr": return item("ev narr", <Rich text={t} />);
      case "move": return item("ev move", t.replace(/^==\s*|\s*==$/g, ""));
      case "scene": return item("ev scene", t.replace(/=+/g, "").trim());
      case "card": {
        const body = t.replace(/^\[[^\]]+\]\s*/, "");
        if (ev.card_kind === "desc") return item("ev desc", body);
        const lbl = ev.card_kind === "clue" ? "단서 획득" : ev.card_kind === "rumor" ? "소문" : ev.card_kind === "npc" ? (ev.speaker_name || "인물") : (ev.label || "");
        const owner = (t.match(/^\[[^\]]+\]\s*\(([^)]+)\)/) || [])[1];
        return item("ev card-box " + (ev.card_kind || ""), <><div className="lbl">{lbl}{owner ? " · " + owner : ""}</div>{body.replace(/^\([^)]+\)\s*/, "")}</>);
      }
      case "say":
        if (ev.speaker_name) return item("ev speech", <><span className="who">{ev.speaker_name}</span><Rich text={t} /></>);
        return item("ev say", <Rich text={t} />);
      case "check": {
        const ok = ev.data.success ?? ev.data.hit;
        return item("ev check" + (ok === true ? " ok" : ok === false ? " bad" : ""), "🎲 " + t);
      }
      case "end": return item("ev end", t);
      default: return item("ev " + ev.kind, t);
    }
  }

  // 플레이어가 맞았을 때: 화면 가장자리가 붉게 번쩍이고 화면이 흔들린다. 추락은 더 길고 무겁다 (장식 전용)
  function heroHit(fall) {
    const fx = fxRef.current, scr = gameRef.current;
    if (!fx || !scr) return;
    const who = VOICE[g.data && g.data.hero && g.data.hero.id] || "m";
    Sound.sfx((fall ? "fall_" : "hurt_") + who);
    setTimeout(() => {                                 // 추락은 바람 소리가 끝나고 쿵 하는 순간(0.45초 뒤)에 화면이 터진다
      fx.className = ""; scr.classList.remove("shake", "shake-fall"); void fx.offsetWidth;
      fx.classList.add(fall ? "fall" : "hit"); scr.classList.add(fall ? "shake-fall" : "shake");
      setTimeout(() => { fx.className = ""; scr.classList.remove("shake", "shake-fall"); }, fall ? 1700 : 900);
    }, fall ? 450 : 0);
  }

  // 몬스터가 맞았을 때 그 카드를 흔든다 (장식 전용)
  function hitEnemy(id) {
    setTimeout(() => { const n = document.querySelector(`.enemy[data-id="${CSS.escape(id)}"]`); if (n) { n.classList.remove("hit"); void n.offsetWidth; n.classList.add("hit"); } }, 50);
  }

  /* ---------------------------------------------------------------- 상태 */
  // state로 상단 장소·배경·음악, 상태창, 전투 패널, 선택지, 추천을 다시 그린다
  function renderState(s) {
    setData(s);
    const place = s.combat ? (s.scene >= 2 && BG[s.room] ? BG[s.room] : "cloister_entry") : (BG[s.room] || "cloister_entry");
    setBg(place);                                  // 뒷배경
    setPlace(p => p.name === place ? { ...p, label: s.room_name } : { name: place, url: bgUrl(place), label: s.room_name });   // 텍스트 박스 위 장소 그림
    Sound.music(s.combat ? "combat" : s.scene >= 2 ? "dungeon" : "town");
    if (s.room === g.stayRoom) g.stay++;          // 같은 장소에서 몇 번째 행동인지 (추천 줄을 언제 보일지)
    else { g.stayRoom = s.room; g.stay = 0; }
    renderTalkBar(s);
  }

  // 추천 칸. 서버가 people·suggestions를 줄 때, 그리고 한 장소에서 SUGGEST_AFTER번 넘게 행동했을 때만 보인다
  function renderTalkBar(s) {
    setTalk(g.stay >= SUGGEST_AFTER ? s : null);
    if (!Array.isArray(s.people)) return;
    setPlaceholder(s.npc ? `${s.npc}에게 할 말이나 행동을 입력하세요` : "하고 싶은 말이나 행동을 입력하세요 (예: 우물을 살펴본다)");
  }

  // 추천은 본문보다 늦게 만들어진다. 한 턴 뒤 몇 번만 /api/state로 다시 읽어 추천 칸만 바꾼다 (다른 입력이 시작되면 멈춘다)
  function pollSuggestions(r) {
    clearTimeout(g.suggestTimer);
    if (!r.state?.recommendations_pending || r.state.ended) return;
    const sid = g.sid, state = r.state;
    const current = () => g.sid === sid && g.data === state && g.screen === "game";
    let tries = 0;
    const tick = async () => {
      if (!current() || ++tries > 8) return;
      if (!g.busy) {
        try {
          const x = await api("/api/state?sid=" + encodeURIComponent(sid));
          if (!current() || g.busy) return;
          if (!x.busy) {
            if (x.state?.revision !== state.revision) return;
            if (!x.state.recommendations_pending) {
              renderTalkBar(x.state);
              return;
            }
          }
        } catch { return; }
      }
      g.suggestTimer = setTimeout(tick, 2500);
    };
    g.suggestTimer = setTimeout(tick, 2500);
  }

  /* ---------------------------------------------------------------- 결과 창 */
  // 행동 뒤 결과 창을 띄울지 정한다: 게임 오버 / 전투 시험장 결과 / 장면 완료 / 골격만 있는 장면 안내 / 장면이 바뀌면 챕터 화면
  function afterTurn(prev, r) {
    const s = r.state;
    if (s.ended === "game_over" && g.mode === "arena") {
      Sound.sfx("gameover");
      return modal("패배", `${s.hero.name}이(가) 쓰러졌다. (전투 시험장 — 이야기 진행에는 영향 없음)`, [
        ["같은 전투 다시", arenaAgain, "primary"],
        ["전투 시험장으로", () => show("arena")], ["메인 메뉴", () => show("menu")]], "gameover");
    }
    if (s.ended === "game_over") {
      Sound.sfx("gameover");
      return modal("게임 오버", `${s.hero.name}의 모험이 여기서 끝났다.\n체크포인트: ${s.checkpoint}`, [
        ["체크포인트에서 다시 시작", async () => { const x = await api("/api/restart", { sid: g.sid, dev: g.dev }); if (x.sid) g.sid = x.sid; setEntries([]); render(x, "다시 시작"); }, "primary"],
        ["메인 메뉴", () => show("menu")]], "gameover");
    }
    const ended = r.events.find(e => e.kind === "combat" && e.data && e.data.outcome);
    if (g.mode === "arena" && ended) {
      const names = { victory: "승리", retreat: "물러남", avoid: "전투 회피", peace: "적대 해제" };
      return modal(names[ended.data.outcome] || "전투 종료", `${ended.data.rounds}라운드 · 남은 HP ${s.hero.hp}/${s.hero.max_hp}`, [
        ["같은 전투 다시", arenaAgain, "primary"],
        ["전투 시험장으로", () => show("arena")], ["메인 메뉴", () => show("menu")]]);
    }
    // 장면 완료는 "sceneN_complete", 캠페인 결말은 "campaign_toll|drain|flee"로 온다
    const finale = !!(s.ended && s.ended.startsWith("campaign_"));
    if (g.mode === "story" && s.ended && (s.ended.endsWith("_complete") || finale)) {
      Sound.sfx("bell");
      const end = r.events.find(e => e.kind === "end");
      if (s.scene >= 6 || finale) {   // 마지막 장면: 결말 연출
        const seq = endingSequence(s, end ? end.text : "");
        if (seq) { g.chapter = true; return setEnding({ seq, n: Date.now() }); }
        return modal("결말", (end ? end.text : "") + "\n\n「잠긴 종」의 이야기는 여기서 끝납니다. 다른 선택을 하면 다른 결말을 볼 수 있습니다.", [
          ["새 게임", () => show("menu"), "primary"], ["메인 메뉴", () => show("menu")]]);
      }
      return modal(`장면 ${s.scene} 완료`, (end ? end.text : "") + `\n\n${s.hero.name} · HP ${s.hero.hp}/${s.hero.max_hp} · 소지금 ${s.gold}\n(다음 장면은 아직 구현되지 않았습니다. 메뉴에서 직접 저장할 수 있습니다.)`, [
        ["메인 메뉴", () => show("menu"), "primary"]]);
    }
    if (g.mode === "story" && s.scene_status === "skeleton" && g.shownScene2 !== s.scene) {
      g.shownScene2 = s.scene;   // 골격만 있는 장면에 들어왔을 때만 안내
      Sound.sfx("bell");
      modal(`장면 ${s.scene} · ${s.scene_title}`, "이 장면은 아직 방 이동만 구현되어 있습니다.", [
        ["계속 둘러보기", null, "primary"], ["메인 메뉴", () => show("menu")]]);
    } else if (prev && s.scene > prev.scene) {
      chapterRef.current.show(s.scene, s.scene_title);   // 장면(챕터) 전환 화면
    }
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
