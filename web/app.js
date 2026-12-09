/* 「잠긴 종」 화면. 판정·피해·상태 계산은 하지 않는다 — 서버(Python 엔진)가 준 결과를 보여 줄 뿐이다. */
/* 흐름: boot() → /api/meta → 메뉴 → startGame() /api/new → render()
 *       → 선택지 클릭·키 입력 choose() /api/choose → render() → … (자유 입력은 /api/free)
 * 서버 응답 r = { sid, mode, events, narration, state } — events는 기록창(log)에, state는 상태창·선택지에 그린다.
 * 소리는 audio.js의 window.Sound를 부른다 (index.html에서 audio.js를 먼저 불러온다). */
"use strict";
const $ = s => document.querySelector(s);
const el = (tag, cls, html) => { const e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; };
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

// 방 id → 배경 그림 파일 이름 (assets/bg/*.svg). 새 방에 배경을 붙이려면 여기에 추가한다. 없으면 dungeon.
const BG = { village_square: "village_square", halvik_house: "halvik_house", halvik_study: "halvik_study",
  village_market: "village_market", well_side: "well_side", shaft_upper: "shaft_upper", ledge_60: "ledge_60", shaft_lower: "shaft_lower",
  // 장면 3 「수몰된 회랑」 (방 id → 배경 파일 이름이 같다)
  cloister_entry: "cloister_entry", cloister_mid: "cloister_mid", cloister_bodies: "cloister_bodies", monk_cells: "monk_cells",
  infirmary: "infirmary", infirmary_inner: "infirmary_inner", quarry_passage: "quarry_passage", scriptorium_door: "scriptorium_door" };
const GROUP_LABEL = { pending: "결정", combat_action: "행동", bonus: "보너스 행동", combat_other: "그 밖", action: "행동",
  talk: "대화", item: "소모품", rest: "휴식", shop: "상점", move: "이동" };
// 선택지 구역 순서. 구역 이름(group)은 서버 server/webapp.py(또는 통합 노트북용 server/bae_web.py)의 _group()이 정한다.
const GROUP_ORDER = ["pending", "combat_action", "bonus", "combat_other", "action", "talk", "item", "rest", "shop", "move"];

// 화면 전역 상태: sid(서버 세션 id), meta(/api/meta 결과), data(마지막 state), mode(story/arena),
// pick*(선택 화면에서 고른 것), busy(요청 중 중복 클릭 막기). 게임 규칙 상태는 여기 없고 서버에만 있다.
const G = { sid: null, meta: null, data: null, mode: "story", pickChar: null, pickEnc: null, arenaChar: "bran",
  shownScene2: false, busy: false, lastChoiceLabel: null };

// 서버 호출. body가 있으면 POST(JSON), 없으면 GET. 서버가 오류(400·404)를 주면 error 문장으로 예외를 던진다.
async function api(path, body) {
  const r = await fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {});
  const j = await r.json();
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}

/* ---------------------------------------------------------------- 화면 전환 */
function show(name) {
  document.querySelectorAll(".screen").forEach(s => s.classList.toggle("active", s.id === "screen-" + name));
  if (name === "menu") { setBg("village_square"); Sound.music("menu"); }
  if (name === "charselect") renderCharSelect();
  if (name === "arena") { renderArena(); setBg("dungeon"); Sound.music("dungeon"); }
}
document.addEventListener("click", e => {
  const go = e.target.closest("[data-go]");
  if (go) { Sound.sfx("click"); show(go.dataset.go); }
});

/* ---- [임시 테스트 버전: 맵 이미지 위치 실험] ----
   · 본 버전과 같은 뒷배경(대각선 마스크)과 [배경: 켜짐/꺼짐] 버튼을 쓴다.
   · "이동할 때마다 기록에 끼는 장소 띠"는 없고, 대신 텍스트 박스(#log) 위에 고정된 장소 그림 칸(#place-view)이 있다.
     장소가 바뀔 때만 그림·이름이 바뀐다. */
// 배경 두 장(#bg-a, #bg-b)을 번갈아 쓰며 서서히 바꾼다 (CSS opacity 전환).
const bgUrl = name => `assets/bg/${name}.${PHOTO_BGS.has(name) ? "webp" : "svg"}`;
let bgFlip = false, bgName = "";
function setBg(name) {
  if (!name || name === bgName) return;
  bgName = name; bgFlip = !bgFlip;
  const on = bgFlip ? $("#bg-a") : $("#bg-b"), off = bgFlip ? $("#bg-b") : $("#bg-a");
  on.style.backgroundImage = `url(${bgUrl(name)})`;
  on.classList.add("show"); off.classList.remove("show");
}
let placeShown = "";
function showPlaceView(name, label) {
  const pv = $("#place-view"); if (!pv) return;
  $("#pv-name").textContent = label;
  if (name === placeShown) return;                // 같은 장소면 그림은 그대로 (이동했을 때만 바뀐다)
  placeShown = name;
  pv.style.backgroundImage = `url(${bgUrl(name)})`;
  pv.classList.remove("swap"); void pv.offsetWidth; pv.classList.add("swap");
}

/* ---------------------------------------------------------------- 캐릭터 선택 */
// 플레이어 4명은 그림 파일(.webp), 그 밖의 NPC 초상은 기존 .svg를 그대로 쓴다
// 몬스터 9종은 모두 그림(.webp)이다. 새 몬스터를 추가하면 assets/monsters/<kind>.webp를 같이 넣는다.
const monsterSrc = kind => `assets/monsters/${kind}.webp`;
const PHOTO_BGS =new Set(["village_square", "halvik_house", "halvik_study", "village_market", "well_side", "shaft_upper", "ledge_60", "shaft_lower",
  "cloister_entry", "cloister_mid", "cloister_bodies", "monk_cells", "infirmary", "infirmary_inner", "quarry_passage", "scriptorium_door"]);
const PHOTO_PORTRAITS = new Set(["bran", "harin", "seo", "maren", "halvik", "sera", "mera", "gran", "odan", "villagers"]);
const portraitSrc = id => `assets/portraits/${id}.${PHOTO_PORTRAITS.has(id) ? "webp" : "svg"}`;
function charCard(c) {
  const b = el("button", "char-card");
  b.innerHTML = `<div class="portrait"><img src="${portraitSrc(c.id)}" alt=""></div>
    <h3>${esc(c.name)}</h3><div class="cls">${esc(c.cls_ko)} · ${esc(c.species)} · ${esc(c.background)}</div>
    <div class="mini"><span>HP <b>${c.hp}</b></span><span>AC <b>${c.ac}</b></span>${c.darkvision ? `<span>암시야 <b>${c.darkvision}ft</b></span>` : ""}</div>
    <div class="abil">${c.abilities.map(a => `<div>${a.ko}<b>${a.score}</b>${a.mod >= 0 ? "+" : ""}${a.mod}</div>`).join("")}</div>
    <div class="line">기술: ${c.skills.map(esc).join(", ")}</div>
    <div class="line">무기: ${c.weapons.map(esc).join(", ")}${c.spells.length ? `<br>주문: ${c.spells.map(esc).join(", ")}` : ""}</div>`;
  return b;
}
function renderCharSelect() {
  const list = $("#char-list"); list.innerHTML = "";
  G.meta.characters.forEach(c => {
    const b = charCard(c);
    if (G.pickChar === c.id) b.classList.add("selected");
    // 카드를 다시 만들지 않고 선택 표시만 옮긴다 (다시 만들면 초상이 새로 디코딩되는 순간 검은 배경이 번쩍인다)
    b.onclick = () => {
      Sound.sfx("click"); G.pickChar = c.id;
      list.querySelectorAll(".char-card").forEach(x => x.classList.toggle("selected", x === b));
      $("#btn-start").disabled = false;
    };
    list.append(b);
  });
}
$("#btn-start").onclick = async () => {
  const seed = $("#seed-input").value;
  await startGame({ char: G.pickChar, seed: seed === "" ? null : Number(seed) });
};

/* ---------------------------------------------------------------- 전투 시험장 */
function renderArena() {
  const list = $("#enc-list"); list.innerHTML = "";
  G.meta.encounters.forEach(enc => {
    const b = el("button", "enc" + (G.pickEnc === enc.id ? " selected" : ""));
    const kind = enc.monsters[0].kind;
    b.innerHTML = `<img src="${monsterSrc(kind)}" alt=""><div><div class="t">${esc(enc.name)}</div>
      <div class="s">장면 ${enc.scene} · ${enc.level}레벨 · ${enc.monsters.map(m => `${esc(m.name)}×${m.count}`).join(", ")}</div></div>`;
    b.onclick = () => { Sound.sfx("click"); G.pickEnc = enc.id; renderArena(); };
    list.append(b);
  });
  const cl = $("#arena-chars"); cl.innerHTML = "";
  G.meta.characters.forEach(c => {
    const b = el("button", G.arenaChar === c.id ? "selected" : "", `<img src="${portraitSrc(c.id)}" alt="">${esc(c.name)} <small class="muted">${esc(c.cls_ko)}</small>`);
    b.onclick = () => { Sound.sfx("click"); G.arenaChar = c.id; renderArena(); };
    cl.append(b);
  });
  $("#btn-arena-start").disabled = !G.pickEnc;
}
$("#btn-arena-start").onclick = () => startGame({ char: G.arenaChar, combat: G.pickEnc, potions: Number($("#arena-potions").value || 0) });

/* ---------------------------------------------------------------- 게임 시작·진행 */
async function startGame(body) {
  try {
    const r = await api("/api/new", body);
    G.sid = r.sid; G.mode = r.mode; G.shownScene2 = false;
    $("#log").innerHTML = ""; hideDialogue();
    show("game");
    render(r, body.combat ? "전투 시험장 입장" : null);
  } catch (err) { alert(err.message); }
}

// 통합 노트북 서버(bae_web.py)는 모델이 글을 쓰는 데 몇 초~수십 초 걸린다. 기다리는 동안 기록창에 "쓰는 중"을 보여 준다.
async function withThinking(call) {
  const box = el("div", "ev say muted", ""); const t0 = Date.now();
  const tick = () => { box.innerHTML = `<i>GM이 장면을 쓰는 중… ${Math.floor((Date.now() - t0) / 1000)}초</i>`; };
  tick(); const timer = setInterval(tick, 1000);
  const wrap = el("div", "entry"); wrap.append(box);
  if (G.meta && G.meta.bae) { $("#log").append(wrap); scrollLog(); }
  try { return await call(); }
  finally { clearInterval(timer); wrap.remove(); }
}

async function choose(c) {
  if (G.busy) return;
  G.busy = true; Sound.sfx("click");
  try { render(await withThinking(() => api("/api/choose", { sid: G.sid, id: c.id })), c.label); }
  catch (err) { flash(err.message); }
  finally { G.busy = false; }
}

$("#free-form").onsubmit = async e => {
  e.preventDefault();
  const text = $("#free-input").value.trim();
  if (!text || G.busy) return;
  G.busy = true;
  try {
    const r = await withThinking(() => api("/api/free", { sid: G.sid, text }));
    $("#free-input").value = "";
    const f = r.free;
    if (f.engine === "bae") {                   // 통합 노트북: 입력 해석·실행·서술을 서버가 모두 끝내고 돌려준다
      render(r, text);
    } else if (!f.matched) {
      // 엔진이 처리하지 못한 입력: GM의 서술이 오면 그것이 답이다. 서술이 없을 때(꺼짐·실패)만 "처리할 수 없음"을 보여 준다.
      const entry = el("div", "entry");
      entry.append(el("div", "you", esc(text)));
      $("#log").append(entry); scrollLog();
      renderState(r.state);
      const fallback = () => {
        entry.append(el("div", "ev say", esc(f.message) + (f.suggestions.length ? `<br><span class="muted">비슷한 선택지: ${f.suggestions.map(esc).join(" · ")}</span>` : "")));
        scrollLog();
      };
      showScenarioCards(f, G.sid, entry, fallback);
    } else {
      render(r, `${text}  →  ${f.matched}`);
      showScenarioCards(f, G.sid);
    }
  } catch (err) { flash(err.message); }
  finally { G.busy = false; }
};

// 배경 켜기/끄기: 글이 읽기 어려울 때 장소 그림을 끈다. 선택은 브라우저에 기억한다 (게임 규칙·서버와 무관한 화면 설정).
function paintBgButton() { const off = document.body.classList.contains("no-bg"); $("#btn-bg").textContent = "배경: " + (off ? "꺼짐" : "켜짐"); }
try { if (localStorage.getItem("bell_bg") === "0") document.body.classList.add("no-bg"); } catch (e) {}
paintBgButton();
$("#btn-bg").onclick = () => {
  const off = document.body.classList.toggle("no-bg");
  try { localStorage.setItem("bell_bg", off ? "0" : "1"); } catch (e) {}
  paintBgButton();
};

// 대화 복사: 서버에서 지금까지의 공개 대화를 받아 클립보드에 넣는다. 복사가 막히면(주소가 http 등) .txt 파일로 내려받는다.
function flashButton(b, text) { const old = b.dataset.label || b.textContent; b.dataset.label = old; b.textContent = text; setTimeout(() => { b.textContent = old; }, 1800); }
// 진단 복사: 대화 + 턴별 측정(시간·토큰·모델에 간 근거 카드·검사 결과). 문제를 BAE·팀에 보낼 때 쓴다.
function copyButton(id, url, fileName, unit) {
  const b = $(id); if (!b) return;
  b.onclick = async () => {
    if (!G.sid) { flashButton(b, "게임 시작 전"); return; }
    try {
      const r = await api(url + "?sid=" + encodeURIComponent(G.sid));
      if (!r.text) { flashButton(b, "복사할 내용 없음"); return; }
      try { await navigator.clipboard.writeText(r.text); flashButton(b, "복사됨 (" + r.count + unit + ")"); }
      catch (e) {
        const a = document.createElement("a");
        a.href = URL.createObjectURL(new Blob([r.text], { type: "text/plain;charset=utf-8" }));
        a.download = fileName; document.body.appendChild(a); a.click(); a.remove();
        flashButton(b, "파일로 저장됨");
      }
    } catch (e) { flashButton(b, "실패: " + e.message); }
  };
}
copyButton("#btn-copy", "/api/transcript", "대화기록.txt", "개");
copyButton("#btn-diag", "/api/diagnostics", "진단기록.txt", "턴");

// 개발자 보기: 켜면 근거 카드·서술 시간·비슷한 선택지를 보여 준다 (발표·디버깅용). 평소(꺼짐)에는 플레이어가 볼 수 없는 정보다.
try { G.dev = localStorage.getItem("bell_dev") === "1"; } catch (e) { G.dev = false; }
function paintDevButton() { const b = $("#btn-dev"); if (b) b.textContent = "개발자 보기: " + (G.dev ? "켜짐" : "꺼짐"); }
paintDevButton();
if ($("#btn-dev")) $("#btn-dev").onclick = () => {
  G.dev = !G.dev;
  try { localStorage.setItem("bell_dev", G.dev ? "1" : "0"); } catch (e) { /* 저장 못 해도 이번 화면에서는 동작 */ }
  paintDevButton();
};

// 시나리오 RAG가 찾아 준 카드를 기록창에 보여 준다 (서버가 free.cards로 보냄). 연결 확인용 표시.
// 서술은 모델이 몇 초~수십 초 걸리므로 기다리지 않는다: 먼저 카드를 보여 주고, 서술 자리에 "쓰는 중" 표시를 둔 뒤
// /api/rag_narrate를 따로 불러 도착하면 그 자리를 바꾼다. 그동안 선택지·자유 입력은 그대로 쓸 수 있다 (G.busy를 잡지 않음).
// entry: 이미 화면에 있는 기록 묶음(안 주면 새로 만든다). onFail: 서술이 없거나 실패했을 때 대신 보여 줄 것.
// 근거 카드와 서술 시간은 개발자 보기(G.dev)가 켜졌을 때만 보인다.
function showScenarioCards(f, sid, entry = el("div", "entry"), onFail = null) {
  const cards = f.cards;
  const show = () => { if (!entry.isConnected) $("#log").append(entry); scrollLog(); };
  const cardsBox = () => {                      // 개발자 보기에서만: 근거로 쓴 카드
    if (!G.dev || !cards || !cards.length) return;
    entry.append(el("div", "ev say muted", "<b>근거로 쓴 카드</b>"));
    for (const c of cards) {
      const snippet = c.text.length > 70 ? c.text.slice(0, 70) + "…" : c.text;
      entry.append(el("div", "ev say muted", `${esc(c.label)}${c.room ? " · " + esc(c.room) : ""} (유사도 ${c.sim})<br>${esc(snippet)}`));
    }
  };
  if (!f.rag_id) {                              // 서술을 만들지 않는 경우 (RAG 서술 꺼짐 · 볼 수 있는 카드 없음)
    if (onFail) onFail();
    cardsBox(); if (entry.childElementCount) show();
    return;
  }
  const box = el("div", "ev say muted", "");
  const t0 = Date.now();
  const tick = () => { box.innerHTML = `<i>GM이 장면을 쓰는 중… ${Math.floor((Date.now() - t0) / 1000)}초</i>`; };
  tick();
  const timer = setInterval(tick, 1000);
  entry.append(box); show();
  api("/api/rag_narrate", { sid, rag_id: f.rag_id }).then(r => {
    clearInterval(timer);
    if (r.narration) {
      box.className = "ev say";
      box.innerHTML = esc(r.narration) + (G.dev ? `<div class="muted" style="font-size:.8em">${r.seconds}초 · 시도 ${r.tries}번</div>` : "");
      if (onFail) entry.append(el("div", "ev say muted", "<small>게임 상태는 바뀌지 않았습니다. 진행하려면 아래 선택지를 고르세요.</small>"));
    } else {                                    // 서술 실패: 플레이어에게는 "처리할 수 없음"과 선택지를, 원인은 개발자 보기에서만
      box.remove();
      if (onFail) onFail();
      if (!onFail || G.dev) entry.append(el("div", "ev say muted", `<i>서술을 만들지 못했습니다 (${esc(r.error || "알 수 없는 오류")}).</i>`));
    }
    cardsBox(); scrollLog();
  }).catch(err => { clearInterval(timer); box.innerHTML = `<i>서술 요청 실패: ${esc(err.message)}</i>`; if (onFail) onFail(); });
}

function flash(msg) { const e = el("div", "entry"); e.append(el("div", "ev damage", esc(msg))); $("#log").append(e); scrollLog(); }
function scrollLog() { const l = $("#log"); requestAnimationFrame(() => { l.scrollTop = l.scrollHeight; }); }

/* ---------------------------------------------------------------- 결과 그리기 */
// 서버 응답 하나를 화면에 반영: 이벤트를 기록창 한 묶음(entry)으로 추가 → 주사위 창·효과음·대화 창
// → 상태창·선택지 다시 그리기(renderState) → 결과 창 판단(afterTurn). label = 기록창 맨 위에 보일 플레이어 행동.
function render(r, label) {
  const prev = G.data;
  G.data = r.state; G.mode = r.mode;
  const entry = el("div", "entry");
  if (label) entry.append(el("div", "you", esc(label)));
  const checks = [];
  let sfx = [], heroHurt = 0, fell = false;       // heroHurt: 이번 응답에서 플레이어가 받은 피해 횟수, fell: 추락 여부
  for (const ev of r.events) {
    const node = eventNode(ev);
    if (node) entry.append(node);
    if (ev.kind === "check" && (ev.data.roll || ev.data.total != null)) checks.push(ev);
    if (ev.data && ev.data.fall_ft) fell = true;
    if (ev.kind === "damage") {
      if (ev.data.target) { sfx.push("hit"); hitEnemy(ev.data.target); }
      else heroHurt++;                             // 몬스터가 대상이 아니면 플레이어가 맞은 것 (함정·추락·몬스터 공격) → heroHit가 소리·화면을 낸다
    }
    if (ev.kind === "status" && /회복/.test(ev.text)) sfx.push("heal");
    if (ev.kind === "card" && ev.speaker) showDialogue(ev.speaker, ev.speaker_name, ev.text.replace(/^\[[^\]]+\]\s*/, ""));
    if (ev.kind === "say" && ev.speaker) showDialogue(ev.speaker, ev.speaker_name, ev.text.replace(/\*\*/g, ""));
    if (ev.kind === "move") hideDialogue();
  }
  if (r.narration) entry.append(el("div", "ev narr", esc(r.narration)));
  if (entry.childNodes.length) { $("#log").append(entry); scrollLog(); }
  if (r.notice) flash(r.notice);                // 모델 연결 실패 등 (통합 노트북 서버)
  if (checks.length) showDice(checks[checks.length - 1]);
  else sfx.forEach((s, i) => setTimeout(() => Sound.sfx(s), i * 120));
  if (heroHurt || fell) setTimeout(() => heroHit(fell), checks.length ? 900 : 120);   // 주사위 굴림이 보인 다음에 맞는다
  renderState(r.state);
  afterTurn(prev, r);
  pollSuggestions(r);
}

// **굵게**와 줄바꿈만 풀어 준다 (팀 서술 문장 표시용). 먼저 esc()를 거친 글에만 쓴다.
const rich = t => t.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/\n/g, "<br>");

// 이벤트 종류(kind)별 기록창 모양. 종류 목록은 game/events.py Event.kind 주석 참고.
function eventNode(ev) {
  if (ev.silent) return null;                   // 주사위·효과음용 사건: 글은 이미 다른 사건으로 나갔다
  const t = esc(ev.text);
  switch (ev.kind) {
    case "narr": return el("div", "ev narr", rich(t));
    case "move": return el("div", "ev move", t.replace(/^==\s*|\s*==$/g, ""));
    case "scene": return el("div", "ev scene", t.replace(/=+/g, "").trim());
    case "card": {
      const body = t.replace(/^\[[^\]]+\]\s*/, "");
      if (ev.card_kind === "desc") return el("div", "ev desc", body);
      const box = el("div", "ev card-box " + (ev.card_kind || ""));
      const lbl = ev.card_kind === "clue" ? "단서 획득" : ev.card_kind === "rumor" ? "소문" : ev.card_kind === "npc" ? (ev.speaker_name || "인물") : (ev.label || "");
      const owner = (t.match(/^\[[^\]]+\]\s*\(([^)]+)\)/) || [])[1];
      box.innerHTML = `<div class="lbl">${lbl}${owner ? " · " + owner : ""}</div>${body.replace(/^\([^)]+\)\s*/, "")}`;
      return box;
    }
    case "say":
      if (ev.speaker_name) { const s = el("div", "ev speech"); s.innerHTML = `<span class="who">${esc(ev.speaker_name)}</span>${rich(t)}`; return s; }
      return el("div", "ev say", rich(t));
    case "check": {
      const ok = ev.data.success ?? ev.data.hit;
      return el("div", "ev check" + (ok === true ? " ok" : ok === false ? " bad" : ""), "🎲 " + t);
    }
    case "end": return el("div", "ev end", t);
    default: return el("div", "ev " + ev.kind, t);
  }
}

// 주사위 연출. 숫자는 엔진이 굴린 값(ev.data)을 그대로 보여 준다 — 여기서 다시 굴리지 않는다.
function showDice(ev) {
  const d = ev.data, box = $("#dice"), die = box.querySelector(".die");
  const roll = d.roll ?? (d.rolls ? d.rolls[0] : "?");
  const ok = d.success ?? d.hit;
  const res = d.crit ? ["치명타!", "crit"] : ok ? [d.hit !== undefined ? "명중" : "성공", "ok"] : [d.hit !== undefined ? "빗나감" : "실패", "bad"];
  $("#die-num").textContent = roll;
  const target = d.dc != null ? `DC ${d.dc}` : d.ac != null ? `AC ${d.ac}` : "";
  const rolls = d.rolls && d.rolls.length > 1 ? ` <span class="muted">(${d.rolls.join(", ")} 중)</span>` : "";
  const mod = d.mod != null ? d.mod : (typeof roll === "number" && d.total != null ? d.total - roll : null);  // 표시만 (계산은 엔진 결과)
  $("#dice-text").innerHTML = `<div class="res ${res[1]}">${res[0]}</div>d20 ${roll}${rolls}${mod != null ? ` ${mod >= 0 ? "+" : ""}${mod}` : ""} = <b>${d.total}</b> ${target ? "vs " + target : ""}`;
  box.classList.remove("hidden"); die.classList.remove("rolling"); void die.offsetWidth; die.classList.add("rolling");
  Sound.sfx("dice");
  setTimeout(() => Sound.sfx(d.crit ? "crit" : ok ? (d.hit !== undefined ? "hit" : "success") : (d.hit !== undefined ? "miss" : "fail")), 600);
  clearTimeout(showDice.t); showDice.t = setTimeout(() => box.classList.add("hidden"), 2600);
}

function showDialogue(who, name, text) {
  $("#dlg-portrait").src = portraitSrc(who);
  $("#dlg-name").textContent = name; $("#dlg-text").textContent = text;
  $("#dialogue").classList.remove("hidden");
}
function hideDialogue() { $("#dialogue").classList.add("hidden"); }
$("#dlg-close").onclick = hideDialogue;

// 플레이어가 맞았을 때: 화면 가장자리가 붉게 번쩍이고 대각선 타격 자국이 스치며 화면이 흔들린다. 추락(fall)은 더 길고 무겁게 어두워진다.
// 장식 전용이라 게임 상태와 무관하다 (#hit-fx는 index.html 맨 아래).
// 신음은 캐릭터 성별에 맞춰 낸다 (게임 데이터에는 성별이 없어서 초상 그림 기준으로 여기서 정한다).
const VOICE = { bran: "m", harin: "f", seo: "m", maren: "f" };
function heroHit(fall) {
  const fx = $("#hit-fx"), scr = $("#screen-game");
  if (!fx) return;
  const who = VOICE[G.data && G.data.hero && G.data.hero.id] || "m";
  Sound.sfx((fall ? "fall_" : "hurt_") + who);
  setTimeout(() => {                                 // 추락은 바람 소리가 끝나고 쿵 하는 순간(0.45초 뒤)에 화면이 터진다
    fx.className = ""; scr.classList.remove("shake", "shake-fall"); void fx.offsetWidth;
    fx.classList.add(fall ? "fall" : "hit"); scr.classList.add(fall ? "shake-fall" : "shake");
    setTimeout(() => { fx.className = ""; scr.classList.remove("shake", "shake-fall"); }, fall ? 1700 : 900);
  }, fall ? 450 : 0);
}

function hitEnemy(id) {
  setTimeout(() => { const n = document.querySelector(`.enemy[data-id="${id}"]`); if (n) { n.classList.remove("hit"); void n.offsetWidth; n.classList.add("hit"); } }, 50);
}

/* ---------------------------------------------------------------- 상태 */
// state(서버 Game.snapshot 결과)로 상단 장소·배경·음악, 상태창 탭 4개, 전투 패널, 선택지 버튼을 다시 그린다.
function renderState(s) {
  $("#scene-name").textContent = s.combat ? `전투 · ${s.combat.name}` : `장면 ${s.scene} · ${s.scene_title}`;
  $("#room-name").textContent = s.room_name;
  const h = Math.floor(s.minutes / 60), m = s.minutes % 60;
  $("#clock").textContent = `경과 ${h}시간 ${m}분`;
  $("#checkpoint").textContent = `체크포인트: ${s.checkpoint}`;
  const place = s.combat ? (s.scene >= 2 && BG[s.room] ? BG[s.room] : "dungeon") : (BG[s.room] || "dungeon");
  setBg(place);                                  // 뒷배경 (본 버전과 같다)
  showPlaceView(place, s.room_name);             // 텍스트 박스 위 장소 그림
  Sound.music(s.combat ? "combat" : s.scene >= 2 ? "dungeon" : "town");

  const hero = s.hero;
  $("#hero-portrait").src = portraitSrc(hero.id);
  $("#hero-name").textContent = hero.name;
  $("#hero-class").textContent = `${hero.cls_ko} ${hero.level}레벨 · ${hero.species}`;
  $("#hp-fill").style.width = `${Math.max(0, Math.min(100, hero.hp / Math.max(1, hero.max_hp) * 100))}%`;
  $("#hp-text").textContent = `HP ${hero.hp} / ${hero.max_hp}`;
  $("#ac").textContent = hero.ac; $("#hd").textContent = hero.hd.split(" ")[0]; $("#gold").textContent = s.gold;

  const conds = hero.conditions.length ? hero.conditions.map(c => `<span class="chip">${esc(c)}</span>`).join("") : '<span class="muted">없음</span>';
  const ds = hero.death_saves ? `<h4>죽음 구원</h4>성공 ${hero.death_saves.success} / 실패 ${hero.death_saves.fail}` : "";
  $("#tab-stats").innerHTML = `
    <div class="abil">${hero.abilities.map(a => `<div>${a.ko}<b>${a.score}</b>${a.mod >= 0 ? "+" : ""}${a.mod}</div>`).join("")}</div>
    <h4>상태 이상</h4><div class="chips">${conds}${hero.inspiration ? '<span class="chip good">영웅적 영감</span>' : ""}</div>${ds}
    <h4>Hit Point Dice</h4>${esc(hero.hd)}
    <h4>직업 자원</h4>${hero.resources.length ? hero.resources.map(esc).join("<br>") : '<span class="muted">없음</span>'}`;

  $("#tab-items").innerHTML = `<h4>소지금</h4>${esc(s.gold)}<h4>소지품</h4>` + (s.inventory.length ?
    s.inventory.map(i => `<div class="item-row"><span>${esc(i.name)}${i.quest ? ' <span class="q">중요</span>' : ""}</span><span>×${i.count}</span></div>`).join("")
    : '<span class="muted">아직 아무것도 없다.</span>');

  const groups = { clue: "단서", rumor: "소문", npc: "만난 인물" };
  $("#tab-clues").innerHTML = Object.entries(groups).map(([k, name]) => {
    const list = s.clues.filter(c => c.kind === k);
    return `<h4>${name} (${list.length})</h4>` + (list.length ? list.map(c => `<div class="clue"><div class="h"><span>${esc(c.label)}</span><span>${esc(c.room)}</span></div><p>${esc(c.text)}</p></div>`).join("") : '<span class="muted">-</span>');
  }).join("");

  $("#tab-progress").innerHTML = `<h4>현재</h4>장면 ${s.scene} · ${esc(s.scene_title)}${s.scene_status === "skeleton" ? ' <span class="muted">(골격만 구현)</span>' : ""}<br>${esc(s.room_name)}
    <h4>진행 상황</h4>${s.progress.length ? `<ul class="progress-list">${s.progress.map(p => `<li>${esc(p)}</li>`).join("")}</ul>` : '<span class="muted">아직 없음</span>'}
    <h4>가 본 곳 (${s.visited.length})</h4>${s.visited.map(esc).join(" · ")}
    <h4>체크포인트</h4>${esc(s.checkpoint)}`;

  if (typeof renderMap === "function") renderMap(s);     // 미니맵 (web/map.js)
  renderCombat(s.combat);
  renderChoices(s.choices);
  renderTalkBar(s);
}

/* ---------------------------------------------------------------- 통합 노트북 전용: 대화 상대·추천 */
// 서버가 people(말을 걸 수 있는 사람)·npc(지금 대화 상대)·suggestions(다음에 할 만한 말·행동)를 줄 때만 보인다.
function renderTalkBar(s) {
  const bar = $("#talk-bar"), sug = $("#suggest");
  const has = Array.isArray(s.people);
  bar.classList.toggle("hidden", !has);
  sug.classList.toggle("hidden", !(has && s.suggestions && s.suggestions.length));
  if (!has) return;
  bar.innerHTML = '<span class="muted">대화 상대</span>';
  const mk = (label, name) => {
    const b = el("button", "chip-btn" + ((s.npc || "") === name ? " on" : ""), esc(label));
    b.onclick = async () => {
      if (G.busy) return; G.busy = true;
      try { render(await api("/api/talk", { sid: G.sid, name }), name ? `${name}에게 말을 건다` : null); }
      catch (err) { flash(err.message); } finally { G.busy = false; }
    };
    bar.append(b);
  };
  mk("장면 / GM", "");
  s.people.forEach(n => mk(n, n));
  $("#free-input").placeholder = s.npc ? `${s.npc}에게 할 말이나 행동을 입력하세요` : "하고 싶은 말이나 행동을 입력하세요 (예: 우물을 살펴본다)";
  sug.innerHTML = '<span class="muted">추천</span>';
  (s.suggestions || []).forEach(x => {
    const b = el("button", "chip-btn sug " + x.kind, esc(x.label));
    b.onclick = async () => {
      if (G.busy) return; G.busy = true; Sound.sfx("click");
      try { render(await withThinking(() => api("/api/suggest", { sid: G.sid, index: x.index })), x.label); }
      catch (err) { flash(err.message); } finally { G.busy = false; }
    };
    sug.append(b);
  });
}

// 추천은 본문보다 늦게 만들어진다. 한 턴 뒤 몇 번만 /api/state로 다시 읽어 추천 칸만 바꾼다 (다른 입력이 시작되면 멈춘다).
let suggestTimer = null;
function pollSuggestions(r) {
  clearTimeout(suggestTimer);
  if (!G.meta || !G.meta.bae || !r.state || r.state.ended) return;
  const sid = G.sid; let tries = 0, last = JSON.stringify(r.state.suggestions || []);
  const tick = async () => {
    if (G.sid !== sid || tries++ >= 8) return;
    if (!G.busy) {
      try {
        const x = await api("/api/state?sid=" + sid);
        if (!x.busy && x.state) {
          const now = JSON.stringify(x.state.suggestions || []);
          if (now !== last) { last = now; G.data = x.state; renderTalkBar(x.state); }
        }
      } catch (e) { return; }
    }
    suggestTimer = setTimeout(tick, 2500);
  };
  suggestTimer = setTimeout(tick, 2500);
}

function renderCombat(cb) {
  const p = $("#combat-panel");
  if (!cb) { p.classList.add("hidden"); return; }
  p.classList.remove("hidden");
  $("#combat-title").textContent = `⚔ ${cb.name}`;
  $("#combat-round").textContent = `${cb.round}라운드`;
  $("#enemy-row").innerHTML = cb.enemies.map(m => `<div class="enemy ${m.out ? "out" : ""}" data-id="${m.id}">
    <img src="${monsterSrc(m.kind)}" alt=""><div class="n">${esc(m.name)}</div>
    <div class="w ${m.bloodied && !m.out ? "bloodied" : ""}">${esc(m.wound)} · AC ${m.ac}</div>
    <div class="c">${m.conditions.map(esc).join(", ")}</div></div>`).join("");
  $("#turn-order").innerHTML = "순서: " + cb.order.map((n, i) => i === cb.turn_index ? `<b>${esc(n)}</b>` : esc(n)).join(" → ");
}

function renderChoices(choices) {
  const box = $("#choices"); box.innerHTML = "";
  const byGroup = {};
  choices.forEach(c => (byGroup[c.group] = byGroup[c.group] || []).push(c));
  GROUP_ORDER.forEach(g => {
    if (!byGroup[g]) return;
    box.append(el("div", "choice-group-label", GROUP_LABEL[g]));
    byGroup[g].forEach(c => {
      const b = el("button", "choice " + g);
      b.innerHTML = `<span class="k">${esc(c.key)}</span><span>${esc(c.label)}${c.check ? `<span class="chk">${esc(c.check)}</span>` : ""}</span>`;
      b.onclick = () => choose(c);
      box.append(b);
    });
  });
  $("#free-form").classList.toggle("hidden", !!(G.data && G.data.combat));
}

/* ---------------------------------------------------------------- 결과 창 */
// 행동 뒤 결과 창(모달)을 띄울지 정한다: 게임 오버 / 전투 시험장 결과 / 장면 완료(state.ended가 "sceneN_complete")
// / 골격만 있는 장면 안내 / 장면이 바뀌면 종소리. 판단은 서버가 준 state.ended·scene 값으로만 한다.
function afterTurn(prev, r) {
  const s = r.state;
  if (s.ended === "game_over" && G.mode === "arena") {
    Sound.sfx("gameover");
    return modal("패배", `${s.hero.name}이(가) 쓰러졌다. (전투 시험장 — 이야기 진행에는 영향 없음)`, [
      ["같은 전투 다시", () => startGame({ char: G.arenaChar, combat: G.pickEnc, potions: Number($("#arena-potions").value || 0) }), "primary"],
      ["전투 시험장으로", () => show("arena")], ["메인 메뉴", () => show("menu")]], "gameover");
  }
  if (s.ended === "game_over") {
    Sound.sfx("gameover");
    return modal("게임 오버", `${s.hero.name}의 모험이 여기서 끝났다.\n체크포인트: ${s.checkpoint}`, [
      ["체크포인트에서 다시 시작", async () => { const x = await api("/api/restart", { sid: G.sid }); if (x.sid) G.sid = x.sid; $("#log").innerHTML = ""; render(x, "다시 시작"); }, "primary"],
      ["메인 메뉴", () => show("menu")]], "gameover");
  }
  const ended = r.events.find(e => e.kind === "combat" && e.data && e.data.outcome);
  if (G.mode === "arena" && ended) {
    const names = { victory: "승리", retreat: "물러남", avoid: "전투 회피", peace: "적대 해제" };
    return modal(names[ended.data.outcome] || "전투 종료", `${ended.data.rounds}라운드 · 남은 HP ${s.hero.hp}/${s.hero.max_hp}`, [
      ["같은 전투 다시", () => startGame({ char: G.arenaChar, combat: G.pickEnc, potions: Number($("#arena-potions").value || 0) }), "primary"],
      ["전투 시험장으로", () => show("arena")], ["메인 메뉴", () => show("menu")]]);
  }
  if (G.mode === "story" && s.ended && s.ended.endsWith("_complete")) {
    Sound.sfx("bell");
    const end = r.events.find(e => e.kind === "end");
    return modal(`장면 ${s.scene} 완료`, (end ? end.text : "") + `\n\n${s.hero.name} · HP ${s.hero.hp}/${s.hero.max_hp} · 소지금 ${s.gold}\n(다음 장면은 아직 구현되지 않았습니다. 진행 상황은 저장되지 않습니다.)`, [
      ["메인 메뉴", () => show("menu"), "primary"]]);
  }
  if (G.mode === "story" && s.scene_status === "skeleton" && G.shownScene2 !== s.scene) {
    G.shownScene2 = s.scene;   // 골격만 있는 장면에 들어왔을 때만 안내
    Sound.sfx("bell");
    modal(`장면 ${s.scene} · ${s.scene_title}`, "이 장면은 아직 방 이동만 구현되어 있습니다.", [
      ["계속 둘러보기", null, "primary"], ["메인 메뉴", () => show("menu")]]);
  } else if (prev && s.scene > prev.scene) {
    Sound.sfx("bell");          // 장면 전환 종소리
  }
}

function modal(title, text, buttons, cls) {
  const m = $("#modal");
  m.className = "modal " + (cls || "");
  $("#modal-title").textContent = title; $("#modal-text").textContent = text;
  const bx = $("#modal-buttons"); bx.innerHTML = "";
  buttons.forEach(([label, fn, kind]) => {
    const b = el("button", "btn " + (kind || ""), esc(label));
    b.onclick = async () => { m.classList.add("hidden"); Sound.sfx("click"); if (fn) await fn(); };
    bx.append(b);
  });
}

/* ---------------------------------------------------------------- 단축키·버튼 */
// 키보드: 목록 왼쪽의 키를 그대로 누른다 (p·u·b·x는 뒤에 숫자를 하나 더 누름)
let keyPrefix = "";
document.addEventListener("keydown", e => {
  if (!$("#screen-game").classList.contains("active") || e.target.tagName === "INPUT" || !$("#modal").classList.contains("hidden")) return;
  if (e.key.length !== 1 || e.ctrlKey || e.metaKey || e.altKey) return;
  const k = e.key.toLowerCase(), list = (G.data && G.data.choices) || [];
  const key = keyPrefix ? keyPrefix + k : k;
  if (!keyPrefix && "pubx".includes(k)) { keyPrefix = k; return; }
  keyPrefix = "";
  const hit = list.find(c => c.key === key);
  if (hit) choose(hit);
});
document.querySelectorAll(".tab").forEach(t => t.onclick = () => {
  document.querySelectorAll(".tab").forEach(x => x.classList.toggle("active", x === t));
  document.querySelectorAll(".tab-body").forEach(x => x.classList.toggle("active", x.id === "tab-" + t.dataset.tab));
});
$("#btn-panel").onclick = () => $("#sheet").classList.toggle("open");
$("#btn-menu").onclick = () => modal("메뉴", "진행 상황은 저장되지 않습니다 (저장 기능 미구현).", [
  ["계속하기", null, "primary"], ["메인 메뉴로", () => show("menu")]]);
function syncSoundButtons() {
  $("#btn-sound").classList.toggle("off", !Sound.enabled);
  $("#btn-sound-menu").textContent = Sound.enabled ? "소리 끄기" : "소리 켜기";
}
function toggleSound() { Sound.enable(!Sound.enabled); syncSoundButtons(); if (Sound.enabled) Sound.sfx("bell"); }
$("#btn-sound").onclick = toggleSound;
$("#btn-sound-menu").onclick = toggleSound;
// 소리는 처음부터 켜진 상태로 시작한다(사용자가 직접 끈 적이 있으면 꺼진 채로). 다만 브라우저 정책상
// 자동재생이 막혀 있으면 첫 클릭·키 입력 순간에 바로 풀리도록 한다 (Sound.unlock).
["pointerdown", "keydown", "touchstart"].forEach(ev => document.addEventListener(ev, function once() {
  Sound.unlock(); document.removeEventListener(ev, once);
}));

(async function boot() {
  try { G.meta = await api("/api/meta"); }
  catch (err) { document.body.innerHTML = `<p style="padding:24px">서버에 연결할 수 없습니다: ${esc(err.message)}</p>`; return; }
  if (Sound.wanted()) Sound.enable(true);       // 처음부터 소리 켬 (show("menu")가 메뉴 음악을 건다)
  syncSoundButtons();
  if (G.meta.bae) {                             // 통합 노트북 서버: 전투 시험장·저장 안내는 쓰지 않는다
    document.querySelector('[data-go="arena"]').classList.add("hidden");
    $("#menu-note").textContent = "SRD 5.2 기반 1인 텍스트 어드벤처 · 통합 버전 (게임 진행·입력·출력 연결)";
  }
  show("menu");
})();
