/* 「잠긴 종」 화면. 판정·피해·상태 계산은 하지 않는다 — 서버(Python 엔진)가 준 결과를 보여 줄 뿐이다. */
/* 흐름: boot() → /api/meta → 메뉴 → startGame() /api/new → render()
 *       → 선택지 클릭·키 입력 choose() /api/choose → render() → … (자유 입력은 /api/free)
 * 서버 응답 r = { sid, mode, events, narration, state } — events는 기록창(log)에, state는 상태창·선택지에 그린다.
 * 소리는 audio.js의 window.Sound를 부른다 (index.html에서 audio.js를 먼저 불러온다). */
"use strict";
const $ = s => document.querySelector(s);
const el = (tag, cls, html) => { const e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; };
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

// 방 id → 배경 그림 파일 이름 (assets/bg/*.svg). 새 방에 배경을 붙이려면 여기에 추가한다. 없으면 cloister_entry.
const BG = { village_square: "village_square", halvik_house: "halvik_house", halvik_study: "halvik_study",
  village_market: "village_market", well_side: "well_side", shaft_upper: "shaft_upper", ledge_60: "ledge_60", shaft_lower: "shaft_lower",
  // 장면 3 「수몰된 회랑」 (방 id → 배경 파일 이름이 같다)
  cloister_entry: "cloister_entry", cloister_mid: "cloister_mid", cloister_bodies: "cloister_bodies", monk_cells: "monk_cells",
  infirmary: "infirmary", infirmary_inner: "infirmary_inner", quarry_passage: "quarry_passage", scriptorium_door: "scriptorium_door",
  // 장면 4 「필사실」
  scriptorium_hall: "scriptorium_hall", scriptorium_desks: "scriptorium_desks", armor_corner: "armor_corner",
  scriptorium_shelves: "scriptorium_shelves", stairs_down: "stairs_down",
  // 장면 5 「종실」
  bell_chamber: "bell_chamber", bell_underside: "bell_underside", bell_tongue: "bell_tongue", sluice_works: "sluice_works",
  // 장면 6 「종루와 결말」
  belfry_stair: "belfry_stair", belfry_platform: "belfry_platform" };
const GROUP_LABEL = { pending: "결정", combat_action: "행동", bonus: "보너스 행동", combat_other: "그 밖", action: "행동",
  talk: "대화", item: "소모품", rest: "휴식", shop: "상점", move: "이동" };
// 선택지 구역 순서. 구역 이름(group)은 서버 server/webapp.py(또는 통합 노트북용 server/bae_web.py)의 _group()이 정한다.
const GROUP_ORDER = ["pending", "combat_action", "bonus", "combat_other", "action", "talk", "item", "rest", "shop", "move"];

// 화면 전역 상태: sid(서버 세션 id), meta(/api/meta 결과), data(마지막 state), mode(story/arena),
// pick*(선택 화면에서 고른 것), busy(요청 중 중복 클릭 막기). 게임 규칙 상태는 여기 없고 서버에만 있다.
const G = { sid: null, meta: null, data: null, mode: "story", pickChar: null, pickEnc: null, arenaChar: "bran",
  shownScene2: false, busy: false, lastChoiceLabel: null };

function setBusy(value) {
  G.busy = value;
  const retry = $("#btn-retry");
  if (retry) retry.disabled = value;
}

// 숫자 표기는 그대로 두고, 읽는 방법만 덧붙입니다. 판정과 회복 계산은 서버가 합니다.
function diceTerms(text) {
  const terms = new Map();
  for (const match of String(text || "").matchAll(/\b(\d*)d(\d+)\b/gi)) {
    const count = Number(match[1] || 1), sides = Number(match[2]);
    if (count < 1 || count > 100 || sides < 2 || sides > 10000) continue;
    terms.set(match[0].toLowerCase(), `${match[0]}: ${sides}면 주사위 ${count}개${count > 1 ? "를 더함" : ""}`);
  }
  return [...terms.values()].slice(0, 2).join(" · ");
}

function choiceHelp(choice) {
  if (choice.id === "cmb:wind") return "10면 주사위 1개 + 전사 레벨만큼 체력 회복 · 보너스 행동과 사용 횟수 각각 1회";
  return diceTerms(`${choice.label} ${choice.check || ""}`);
}

const friendlyLabel = text => String(text || "").replace(/Second Wind|세컨드 윈드|재기의 바람/gi, "숨 고르기 (체력 회복)");

const helpDialog = $("#help-dialog");
let helpOpener = null;
document.querySelectorAll("[data-help]").forEach(button => {
  button.onclick = () => {
    helpOpener = button;
    if (!helpDialog.open) helpDialog.showModal();
  };
});
$("#btn-help-close").onclick = () => helpDialog.close();
helpDialog.addEventListener("keydown", event => event.stopPropagation());
helpDialog.addEventListener("close", () => {
  if (helpOpener && helpOpener.isConnected) helpOpener.focus();
});

function renderRetry(turn) {
  const valid = Number.isInteger(turn) && turn > 0;
  const area = $("#response-retry"), button = $("#btn-retry");
  area.classList.toggle("hidden", !valid);
  button.dataset.turn = valid ? String(turn) : "";
  button.disabled = G.busy;
}

$("#btn-retry").onclick = async () => {
  const turn = Number($("#btn-retry").dataset.turn), sid = G.sid;
  if (G.busy || G.chapter || !sid || !Number.isInteger(turn) || turn <= 0) return;
  setBusy(true);
  try {
    const result = await withThinking(() => api("/api/retry", { sid, turn_id: turn }));
    if (G.sid === sid) render(result);
  } catch (error) {
    flash(error.message);
    // 장소 이동 등으로 오래된 재시도 버튼은 서버의 현재 상태에 맞춥니다.
    try {
      const current = await api("/api/state?sid=" + encodeURIComponent(sid));
      if (G.sid === sid && current.state) { G.data = current.state; renderState(current.state); }
    } catch (_) { renderRetry(null); }
  } finally { setBusy(false); }
};

// 서버 호출. body가 있으면 POST(JSON), 없으면 GET. 서버가 오류(400·404)를 주면 error 문장으로 예외를 던진다.
async function api(path, body) {
  const r = await fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {});
  const j = await r.json();
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}

async function saveCurrentGame() {
  if (!G.sid || G.busy) return;
  setBusy(true);
  try {
    const data = await api("/api/save?sid=" + encodeURIComponent(G.sid));
    const blob = new Blob([JSON.stringify(data)], { type: "application/json;charset=utf-8" });
    const link = document.createElement("a"), url = URL.createObjectURL(blob);
    link.href = url; link.download = "잠긴종_저장.json";
    document.body.appendChild(link); link.click(); link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (error) { modal("저장하지 못했습니다", error.message, [["닫기"]]); }
  finally { setBusy(false); }
}

function openSaveFile() {
  if (G.busy) return;
  const input = $("#save-file-input"); input.value = ""; input.click();
}

function restoreLog(messages) {
  const log = $("#log"); log.innerHTML = "";
  for (const message of messages || []) {
    const text = typeof message.content === "string" ? message.content : Array.isArray(message.content)
      ? message.content.map(row => row && row.text || "").filter(Boolean).join("\n") : "";
    if (!text) continue;
    const entry = el("div", "entry");
    if (message.role === "user") entry.append(el("div", "you", esc(text)));
    else if (message.role === "assistant") entry.append(eventNode({kind: message.kind === "narration" ? "narr" : "say", text, speaker_name: message.speaker || ""}));
    else continue;
    log.append(entry);
  }
  scrollLog();
}

$("#btn-continue").onclick = openSaveFile;
$("#save-file-input").onchange = async event => {
  const file = event.target.files && event.target.files[0];
  if (!file || G.busy) return;
  setBusy(true);
  try {
    if (file.size > (G.meta && G.meta.max_save_bytes || 10000000)) throw new Error("지원하는 최대 저장 파일 크기는 10 MB입니다.");
    let data;
    try { data = JSON.parse((await file.text()).replace(/^\uFEFF/, "")); }
    catch (_) { throw new Error("JSON 저장 파일을 읽을 수 없습니다. 파일 내용을 확인하세요."); }
    const result = await api("/api/restore", { sid: G.sid, data });
    G.sid = result.sid; G.mode = "story"; G.chapter = false; G.dev = false;
    try { localStorage.setItem("bell_dev", "0"); } catch (_) {}
    paintDevButton(); hideDialogue(); show("game");
    restoreLog(result.restored_messages);
    render(result);
  } catch (error) { modal("불러오지 못했습니다", error.message, [["닫기"]]); }
  finally { setBusy(false); event.target.value = ""; }
};

/* ---------------------------------------------------------------- 화면 전환 */
function show(name) {
  document.querySelectorAll(".screen").forEach(s => s.classList.toggle("active", s.id === "screen-" + name));
  if (name === "menu") { setBg("village_square"); Sound.music("menu"); }
  if (name === "charselect") renderCharSelect();
  if (name === "arena") { renderArena(); setBg("cloister_entry"); Sound.music("dungeon"); }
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
  "cloister_entry", "cloister_mid", "cloister_bodies", "monk_cells", "infirmary", "infirmary_inner", "quarry_passage", "scriptorium_door",
  "scriptorium_hall", "scriptorium_desks", "armor_corner", "scriptorium_shelves", "stairs_down",
  "bell_chamber", "bell_underside", "bell_tongue", "sluice_works", "belfry_stair", "belfry_platform"]);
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
  const q = new URLSearchParams(location.search);   // 시험용: ?start=ending&v=rota|sera|halvik|self&answer=1&easy=1 (design 시험 서버만 처리)
  if (q.get("start") && !body.combat) body = { ...body, start: q.get("start"), v: q.get("v"), easy: q.get("easy"), answer: q.get("answer") };
  try {
    const r = await api("/api/new", { ...body, dev: G.dev });
    G.sid = r.sid; G.mode = r.mode; G.shownScene2 = false;
    $("#log").innerHTML = ""; hideDialogue();
    show("game");
    render(r, body.combat ? "전투 시험장 입장" : null);
    if (r.mode === "story" && r.state) showChapter(r.state.scene, r.state.scene_title);   // 새 게임: 챕터 1 화면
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

async function choose(c, confirmed = false) {
  if (c.confirm && !confirmed && !G.busy && !G.chapter && !c.disabled) {
    return modal("암벽 하강", c.confirm, [["내려간다", () => choose(c, true), "primary"], ["취소"]]);
  }
  if (G.busy || G.chapter || c.disabled) return;       // 챕터 화면이 떠 있는 동안은 선택 불가
  setBusy(true); Sound.sfx("click");
  try { render(await withThinking(() => api("/api/choose", { sid: G.sid, id: c.id, plan_id: c.plan_id, revision: c.revision, method: c.method })), c.label); }
  catch (err) { flash(err.message); }
  finally { setBusy(false); }
}

$("#free-form").onsubmit = async e => {
  e.preventDefault();
  const text = $("#free-input").value.trim();
  if (!text || G.busy) return;
  setBusy(true);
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
  finally { setBusy(false); }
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
// 게임 중이면 서버의 개발자 모드(피해 무시·전체 선택지)도 같이 켜고 끈다. 새 게임·다시 시작은 dev 값을 함께 보낸다.
if ($("#btn-dev")) $("#btn-dev").onclick = async () => {
  G.dev = !G.dev;
  try { localStorage.setItem("bell_dev", G.dev ? "1" : "0"); } catch (e) { /* 저장 못 해도 이번 화면에서는 동작 */ }
  paintDevButton();
  if (G.sid && G.mode === "story") {
    try { render(await api("/api/developer", { sid: G.sid, on: G.dev })); } catch (err) { alert(err.message); }
  }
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
  if (heroHurt || fell) setTimeout(() => heroHit(fell), checks.length ? DICE_ROLL_MS + 500 : 120);   // 주사위가 멈춰 결과가 보인 다음에 맞는다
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
  const target = d.dc != null ? `DC ${d.dc}` : d.ac != null ? `AC ${d.ac}` : "";
  const rolls = d.rolls && d.rolls.length > 1 ? ` <span class="muted">(${d.rolls.join(", ")} 중)</span>` : "";
  const mod = d.mod != null ? d.mod : (typeof roll === "number" && d.total != null ? d.total - roll : null);  // 표시만 (계산은 엔진 결과)
  const resultHtml = `<div class="res ${res[1]}">${res[0]}</div>d20 ${roll}${rolls}${mod != null ? ` ${mod >= 0 ? "+" : ""}${mod}` : ""} = <b>${d.total}</b> ${target ? "vs " + target : ""}`;

  // 굴림 연출: 굴러가는 동안(DICE_ROLL_MS) 숫자가 빠르게 바뀌다가, 멈추면서 진짜 결과와 소리가 나온다.
  // 화면에 보이는 연출일 뿐이다 — 마지막에 멈추는 숫자는 항상 엔진이 굴린 roll이다.
  clearTimeout(showDice.t); clearTimeout(showDice.s); clearInterval(showDice.iv);
  const num = $("#die-num");
  $("#dice-text").innerHTML = `<div class="res rolling-txt">굴리는 중…</div>`;
  box.classList.remove("hidden");
  die.classList.remove("settled", "crit", "bad"); die.classList.remove("rolling"); void die.offsetWidth; die.classList.add("rolling");
  Sound.sfx("dice");
  showDice.iv = setInterval(() => { num.textContent = 1 + Math.floor(Math.random() * 20); }, 70);
  showDice.s = setTimeout(() => {
    clearInterval(showDice.iv); num.textContent = roll;
    die.classList.add("settled"); if (d.crit) die.classList.add("crit"); else if (!ok) die.classList.add("bad");
    $("#dice-text").innerHTML = resultHtml;
    Sound.sfx(d.crit ? "crit" : ok ? (d.hit !== undefined ? "hit" : "success") : (d.hit !== undefined ? "miss" : "fail"));
    showDice.t = setTimeout(() => box.classList.add("hidden"), 2400);
  }, DICE_ROLL_MS);
}
const DICE_ROLL_MS = 1000;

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
  const place = s.combat ? (s.scene >= 2 && BG[s.room] ? BG[s.room] : "cloister_entry") : (BG[s.room] || "cloister_entry");
  setBg(place);                                  // 뒷배경 (본 버전과 같다)
  showPlaceView(place, s.room_name);             // 텍스트 박스 위 장소 그림
  Sound.music(s.combat ? "combat" : s.scene >= 2 ? "dungeon" : "town");

  const hero = s.hero;
  renderRetry(s.retry_turn_id);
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
    <h4>체력 주사위</h4>${esc(hero.hd)}
    <h4>직업 자원</h4>${hero.resources.length ? hero.resources.map(text => esc(friendlyLabel(text))).join("<br>") : '<span class="muted">없음</span>'}
    ${hero.resources.some(text => /second wind|second_wind|세컨드 윈드|재기의 바람|숨 고르기/i.test(text)) ? '<p class="resource-help">숨 고르기는 10면 주사위 1개 + 전사 레벨만큼 체력을 회복합니다. 자세한 사용법은 게임 도움말에서 확인하세요.</p>' : ""}`;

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

/* ---------------------------------------------------------------- 통합 노트북 전용: 추천 */
// 서버가 people·npc·suggestions(다음에 할 만한 말·행동)를 줄 때만 보인다.
// '대화 상대' 막대는 선택지의 "○○에게 말을 건다"와 겹쳐 쓰지 않는다. 입력창에 이름을 부르면 상대가 바뀐다.
function renderTalkBar(s) {
  const sug = $("#suggest");
  const has = Array.isArray(s.people);
  $("#talk-bar").classList.add("hidden");
  sug.classList.toggle("hidden", !(has && s.suggestions && s.suggestions.length));
  if (!has) return;
  $("#free-input").placeholder = s.npc ? `${s.npc}에게 할 말이나 행동을 입력하세요` : "하고 싶은 말이나 행동을 입력하세요 (예: 우물을 살펴본다)";
  sug.innerHTML = '<span class="muted">추천</span>';
  (s.suggestions || []).forEach(x => {
    const b = el("button", "chip-btn sug " + x.kind, esc(x.label));
    b.onclick = async () => {
      if (G.busy) return; setBusy(true); Sound.sfx("click");
      try { render(await withThinking(() => api("/api/suggest", { sid: G.sid, index: x.index })), x.label); }
      catch (err) { flash(err.message); } finally { setBusy(false); }
    };
    sug.append(b);
  });
}

// 추천은 본문보다 늦게 만들어진다. 한 턴 뒤 몇 번만 /api/state로 다시 읽어 추천 칸만 바꾼다 (다른 입력이 시작되면 멈춘다).
let suggestTimer = null;
function pollSuggestions(r) {
  clearTimeout(suggestTimer);
  if (!r.state?.recommendations_pending || r.state.ended) return;
  const sid = G.sid, state = r.state;
  let tries = 0;
  const current = () => G.sid === sid && G.data === state;
  const tick = async () => {
    if (!current() || ++tries > 8) return;
    if (!G.busy) {
      try {
        const reply = await api("/api/state?sid=" + encodeURIComponent(sid));
        if (!current() || G.busy) return;
        if (!reply.busy) {
          if (reply.state?.revision !== state.revision) return;
          if (!reply.state.recommendations_pending) {
            state.suggestions = reply.state.suggestions || [];
            state.recommendations_pending = false;
            renderTalkBar(state);
            return;
          }
        }
      } catch { return; }
    }
    if (current() && tries < 8) suggestTimer = setTimeout(tick, 2500);
  };
  suggestTimer = setTimeout(tick, 2500);
}

function monsterHealth(monster) {
  if (monster.hp == null || monster.hp_max == null) return null;
  const maximum = Number(monster.hp_max), value = Number(monster.hp);
  if (!Number.isFinite(maximum) || maximum <= 0 || !Number.isFinite(value)) return null;
  const current = monster.out === "dead" ? 0 : Math.max(0, Math.min(maximum, value));
  return { current, maximum, percent: current / maximum * 100 };
}

function monsterHealthBar(monster) {
  const health = monsterHealth(monster);
  if (!health) return '<div class="enemy-hp-unknown">체력 정보 없음</div>';
  return `<div class="enemy-hp" role="progressbar" aria-label="${esc(monster.name)} 체력" aria-valuemin="0" aria-valuemax="${health.maximum}" aria-valuenow="${health.current}" aria-valuetext="체력 ${health.current} / ${health.maximum}">
    <div class="enemy-hp-fill" style="width:${health.percent}%"></div><span>HP ${health.current} / ${health.maximum}</span></div>`;
}

function renderCombat(cb) {
  const p = $("#combat-panel");
  if (!cb) { p.classList.add("hidden"); return; }
  p.classList.remove("hidden");
  $("#combat-title").textContent = `⚔ ${cb.name}`;
  $("#combat-round").textContent = `${cb.round}라운드`;
  $("#enemy-row").innerHTML = cb.enemies.map(m => `<div class="enemy ${m.out ? "out" : ""}" data-id="${esc(m.id)}">
    <img src="${monsterSrc(m.kind)}" alt=""><div class="n">${esc(m.name)}</div>
    ${monsterHealthBar(m)}
    <div class="w ${m.bloodied && !m.out ? "bloodied" : ""}">${esc(m.wound)} · AC ${m.ac}</div>
    <div class="c">${m.conditions.map(esc).join(", ")}</div></div>`).join("");
  $("#turn-order").innerHTML = "순서: " + cb.order.map((n, i) => i === cb.turn_index ? `<b>${esc(n)}</b>` : esc(n)).join(" → ");
}

// 선택지 그리기. 전투 중에는 행동·보너스 행동 구분이 규칙상 필요해 묶음 제목을 두고,
// 그 밖에는 제목 없이 한 줄로 이어 붙인다 (예: 주변을 둘러본다 / 이동: 우물가 / 할빅과 대화를 이어간다).
function renderChoices(choices) {
  const box = $("#choices"); box.innerHTML = "";
  const combat = !!(G.data && G.data.combat);
  box.classList.toggle("flat", !combat);
  const byGroup = {};
  choices.forEach(c => (byGroup[c.group] = byGroup[c.group] || []).push(c));
  G.numbered = [];                                // 화면에 보이는 순서대로 1~9 번호를 붙이고, 숫자키로 고른다
  GROUP_ORDER.forEach(g => {
    if (!byGroup[g]) return;
    if (combat) box.append(el("div", "choice-group-label", GROUP_LABEL[g]));
    byGroup[g].forEach(c => {
      const b = el("button", "choice " + g);
      b.disabled = !!c.disabled;
      if (!c.disabled) G.numbered.push(c);
      const n = c.disabled ? Infinity : G.numbered.length;
      const badge = n <= 9 ? `<span class="k">${n}</span>` : "";
      const help = choiceHelp(c);
      b.innerHTML = `${badge}<span>${esc(friendlyLabel(c.label))}${c.check ? `<span class="chk">${esc(c.check)}</span>` : ""}${help ? `<span class="choice-explain">${esc(help)}</span>` : ""}</span>`;
      if (help) b.title = help;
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
      ["같은 모험가로 다시 시작", async () => { const x = await api("/api/restart", { sid: G.sid, dev: G.dev }); if (x.sid) G.sid = x.sid; $("#log").innerHTML = ""; render(x, "다시 시작"); }, "primary"],
      ["메인 메뉴", () => show("menu")]], "gameover");
  }
  const ended = r.events.find(e => e.kind === "combat" && e.data && e.data.outcome);
  if (G.mode === "arena" && ended) {
    const names = { victory: "승리", retreat: "물러남", avoid: "전투 회피", peace: "적대 해제" };
    return modal(names[ended.data.outcome] || "전투 종료", `${ended.data.rounds}라운드 · 남은 HP ${s.hero.hp}/${s.hero.max_hp}`, [
      ["같은 전투 다시", () => startGame({ char: G.arenaChar, combat: G.pickEnc, potions: Number($("#arena-potions").value || 0) }), "primary"],
      ["전투 시험장으로", () => show("arena")], ["메인 메뉴", () => show("menu")]]);
  }
  // 장면 완료는 "sceneN_complete", 캠페인 결말은 "campaign_toll|drain|flee"로 온다
  const finale = !!(s.ended && s.ended.startsWith("campaign_"));
  if (G.mode === "story" && s.ended && (s.ended.endsWith("_complete") || finale)) {
    Sound.sfx("bell");
    const end = r.events.find(e => e.kind === "end");
    if (s.scene >= 6 || finale) {   // 마지막 장면: 결말 연출 (end_scene 문구가 결말 이름)
      const seq = endingSequence(s, end ? end.text : "");
      if (seq) return showEnding(seq);
      return modal("결말", (end ? end.text : "") + "\n\n「잠긴 종」의 이야기는 여기서 끝납니다. 다른 선택을 하면 다른 결말을 볼 수 있습니다.", [
        ["새 게임", () => show("menu"), "primary"], ["메인 메뉴", () => show("menu")]]);
    }
    return modal(`장면 ${s.scene} 완료`, (end ? end.text : "") + `\n\n${s.hero.name} · HP ${s.hero.hp}/${s.hero.max_hp} · 소지금 ${s.gold}\n(다음 장면은 아직 구현되지 않았습니다. 메뉴에서 현재 진행을 파일로 저장할 수 있습니다.)`, [
      ["메인 메뉴", () => show("menu"), "primary"]]);
  }
  if (G.mode === "story" && s.scene_status === "skeleton" && G.shownScene2 !== s.scene) {
    G.shownScene2 = s.scene;   // 골격만 있는 장면에 들어왔을 때만 안내
    Sound.sfx("bell");
    modal(`장면 ${s.scene} · ${s.scene_title}`, "이 장면은 아직 방 이동만 구현되어 있습니다.", [
      ["계속 둘러보기", null, "primary"], ["메인 메뉴", () => show("menu")]]);
  } else if (prev && s.scene > prev.scene) {
    showChapter(s.scene, s.scene_title);   // 장면(챕터) 전환 화면
  }
}

// 챕터 전환 화면: 전체 화면을 검게 덮고 "챕터 N / 장소 이름"을 천천히 띄운다. 클릭·키 입력으로 건너뛴다.
// 이 동안 선택지는 눌리지 않는다(G.chapter). 게임 상태는 건드리지 않는 화면 연출이다.
const CHAPTER_MS = 4800;
// 챕터 번호 → 전환 화면 배경 (방 배경 재사용)
const CHAPTER_BG = { 1: "village_square", 2: "shaft_upper", 3: "cloister_entry", 4: "scriptorium_hall", 5: "bell_chamber", 6: "belfry_platform" };
function showChapter(n, title) {
  const card = $("#chapter-card");
  clearTimeout(showChapter.t); clearTimeout(showChapter.h);
  $("#cc-img").style.backgroundImage = CHAPTER_BG[n] ? `url(${bgUrl(CHAPTER_BG[n])})` : "none";
  $("#cc-num").textContent = `챕터 ${n}`; $("#cc-title").textContent = title;
  card.classList.remove("hidden", "out", "go"); void card.offsetWidth; card.classList.add("go");
  G.chapter = true; Sound.sfx("chapter");
  const done = () => {
    if (!G.chapter) return;
    G.chapter = false; card.classList.add("out");
    showChapter.h = setTimeout(() => card.classList.add("hidden"), 950);
  };
  card.onclick = done;
  showChapter.t = setTimeout(done, CHAPTER_MS);
}

/* ---------------------------------------------------------------- 결말 연출 */
// 결말이 나면 전체 화면에 장면 이미지가 겹쳐 바뀌고 서술이 한 줄씩 떠오른다. 클릭(또는 Space·Enter)으로 넘기고,
// 마지막에 제목 카드와 [새 게임]/[메인 메뉴]가 나온다. 게임 상태는 건드리지 않는 화면 연출이다.
// 서술은 원본 결말 카드·보상 카드와 결말 선택지의 문장에서 가져왔다 (chapter6/결말서술_초안.md).
function josa(name, a, b) {   // 받침이 있으면 a(은·이), 없으면 b(는·가)
  const c = name.charCodeAt(name.length - 1);
  return (c >= 0xAC00 && c <= 0xD7A3 && (c - 0xAC00) % 28 !== 0) ? a : b;
}
function endingSequence(s, endText) {
  const flags = s.flags || [], has = f => flags.includes(f), n = s.hero.name;
  if (has("ending_toll")) {   // 결말 1 · 종을 울린다 — 누가 남는지는 고른 선택지(end 문구의 괄호)로 구분
    // 서버가 준 당번(keeper: [누가, 교대표 발견 여부])이 있으면 그것으로, 없으면 예전처럼 결말 문구로 구분
    const k = s.keeper;
    const who = k ? (k[0] === "player" ? "self" : k[0] === "sera" ? "sera" : k[1] ? "rota" : "halvik")
      : endText.includes("교대표") ? "rota" : endText.includes("세라의 서약") ? "sera"
      : endText.includes("할빅이 남는다") ? "halvik" : "self";
    const stay = {
      rota: ["ending1_rota", "할빅이 첫 당번으로 단에 오른다. 마을 사람 아홉이 여덟 시간씩 돌아가며 종을 맡겠다는 약속이 선다. 일행은 내려가도 된다. 구원이 아니라 약속이다. 마을은 대대로 이 의무를 질 것이다."],
      sera: ["ending1_rota", "세라가 첫 당번으로 단에 오른다. 교대표가 없어 우선 마을 여섯 명이 순번을 정한다. 이틀 반이 지나면 순환이 시작된다. 약속은 지켜지겠지만 오래 가기는 어려울지 모른다. 일행은 남지 않아도 된다."],
      halvik: ["ending1_keeper", "\"내가 하겠소.\" 할빅이 단에 서서 망치를 쥔다. 여덟 시간 뒤 교대가 와야 그는 내려올 수 있다. 마을이 당번을 짜야 한다. 속죄가 시작된다."],
      self: ["ending1_keeper", `${n}${josa(n, "은", "는")} 단에 남기로 한다. 망치를 쥐고 종을 친다. 마을은 구원받는다. 하지만 여덟 시간 뒤 교대가 올 때까지, 어쩌면 그 뒤로도, 이 삶은 종에 묶인다. 사례금은 약속되었지만 쓸 사람이 단에 남았다.`],
    }[who];
    const slides = [
      ["ending1_ring", "망치를 쥔 손이 사슬을 당긴다. 세 번, 쉬고, 세 번. 수도사들이 지켜 온 박자가 단 위에서 다시 이어진다."],
      ["ending1_sink", "종소리가 물 위를 건너자 검은 물속의 그림자들이 하나씩 몸을 눕히듯 가라앉는다. 푸르스름하던 빛이 꺼지고, 벽을 타고 오르던 한기가 멎는다. 봉인이 다시 선다."],
      stay,
    ];
    if (has("answered_the_call")) slides.push(["ending1_answer", "첫 당번이 칼릭의 박자를 한 번 이어 친 뒤 정규 박자로 돌아간다. 그 순간 종소리가 한 번 맑게 울린다. 수도사들의 신호에 마을이 마침내 답한 것이다."]);
    slides.push(["ending1_village", "종이 다시 울리자 마을은 일행을 영웅으로 맞이한다. 약속된 사례금 100 gp와 여관의 무료 숙박이 일행을 기다린다."]);
    return { kicker: "결말 1", name: "종을 울린다", sub: "마을은 구원받지만, 누군가의 삶이 종에 묶인다.", slides };
  }
  if (has("ending_drain")) {   // 결말 2 · 수문을 복구한다
    return { kicker: "결말 2", name: "수문을 복구한다", sub: "가장 어려운 길이었고, 아무도 남지 않아도 되는 유일한 결말이다.", slides: [
      ["ending2_drained", "마지막 형체가 흩어질 무렵, 물이 완전히 빠진다. 젖은 돌바닥과 웅덩이만 남고, 종은 처음으로 공기 속에 매달려 있다." + (has("answered_the_call") ? " 종을 두드리던 망령은 손을 멈춘 채, 끝내 덤비지 않았다." : "")],
      ["ending2_wind", "바람이 종을 건드린다. 누가 치지 않아도 종이 스스로 울리기 시작한다. 물살이 아니라 바람의 박자다."],
      ["ending2_village", "당번이 필요 없다. 아무도 남지 않아도 된다. 밤마다 마을을 흔들던 그 일그러진 소리는 이제 들리지 않는다."],
      ["ending2_vault", "단 아래 보관함에서 수도원의 유산이 나온다. 사례금 150 gp, 그리고 수도원이 남긴 보호의 망토가 일행의 몫이다."],
    ] };
  }
  if (has("ending_flee")) {   // 결말 3 · 포기하고 올라간다 (종루 단에서만 고를 수 있어 할빅은 항상 이미 나온 뒤다)
    return { kicker: "결말 3", name: "포기하고 올라간다", sub: "선금 50 gp 외에는 얻은 것이 없다. 보상이 없는 것이 이 결말의 값이다.", slides: [
      ["ending3_descend", "종도, 단도 뒤로하고 계단을 내려간다. 등 뒤에서 종소리가 일그러진 채 이어진다."],
      ["ending3_well", "일행이 지상에 닿는 순간, 마을 우물에서 검은 물이 솟구친다."],
      ["ending3_empty", "에코 타운은 한 달 안에 비워진다. 지도에서 이름이 지워진다."],
      ["ending3_halvik", "할빅은 따라오지 않았다. 그는 단에 남아 종을 치기 시작했다. 며칠 뒤, 종소리가 멎었다."],
    ] };
  }
  return null;   // 아직 연출이 없는 결말은 예전 모달로 보여 준다
}

function showEnding(seq) {
  const root = $("#ending"), imgs = [$("#en-a"), $("#en-b")], line = $("#en-line"), next = $("#en-next"), title = $("#en-title");
  let idx = -1, cur = 0, typing = null, full = "", finished = false;
  seq.slides.forEach(([img]) => { const i = new Image(); i.src = `assets/bg/${img}.webp`; });   // 미리 불러와 장면 전환이 끊기지 않게
  imgs.forEach(i => { i.classList.remove("show"); i.removeAttribute("src"); });
  line.textContent = ""; next.classList.remove("ready"); title.classList.add("hidden"); title.classList.remove("on");
  root.classList.remove("hidden"); void root.offsetWidth; root.classList.add("on"); root.setAttribute("aria-hidden", "false");
  G.chapter = true;
  const setImage = name => {
    const nxt = imgs[1 - cur], old = imgs[cur];
    nxt.src = `assets/bg/${name}.webp`; nxt.classList.remove("show"); void nxt.offsetWidth; nxt.classList.add("show");
    old.classList.remove("show"); cur = 1 - cur;
  };
  const typeLine = text => {
    clearInterval(typing); full = text; line.textContent = ""; next.classList.remove("ready");
    let k = 0;
    typing = setInterval(() => {
      k++; line.textContent = full.slice(0, k);
      if (k >= full.length) { clearInterval(typing); typing = null; next.classList.add("ready"); }
    }, 46);
  };
  const toTitle = () => {
    if (finished) return; finished = true; clearInterval(typing); typing = null;
    $("#et-kicker").textContent = seq.kicker; $("#et-name").textContent = seq.name; $("#et-sub").textContent = seq.sub;
    line.textContent = ""; next.classList.remove("ready"); $("#en-skip").style.display = "none";
    title.classList.remove("hidden"); void title.offsetWidth; title.classList.add("on");
    Sound.sfx("chapter");
  };
  const advance = () => {
    if (finished) return;
    if (typing) { clearInterval(typing); typing = null; line.textContent = full; next.classList.add("ready"); return; }   // 한 줄 다 보이기
    idx++;
    if (idx >= seq.slides.length) return toTitle();
    const [img, text] = seq.slides[idx];
    setImage(img); typeLine(text);
  };
  const close = go => {
    document.removeEventListener("keydown", onKey);
    root.classList.remove("on"); root.setAttribute("aria-hidden", "true");
    setTimeout(() => root.classList.add("hidden"), 1400);
    G.chapter = false; Sound.sfx("click"); go();
  };
  const onKey = e => { if (e.key === " " || e.key === "Enter") { e.preventDefault(); advance(); } };
  document.addEventListener("keydown", onKey);
  $("#en-skip").style.display = "";
  root.onclick = e => { if (title.contains(e.target)) return; advance(); };
  $("#en-skip").onclick = e => { e.stopPropagation(); toTitle(); };
  $("#et-new").onclick = () => close(() => show("menu"));
  $("#et-menu").onclick = () => close(() => show("menu"));
  setTimeout(advance, 1500);   // 검은 화면에서 서서히 밝아진 뒤 첫 장면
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
// 키보드: 목록 왼쪽 번호(1~9)를 누르면 그 선택지를 고른다
document.addEventListener("keydown", e => {
  if (helpDialog.open || !$("#screen-game").classList.contains("active") || e.target.tagName === "INPUT" || !$("#modal").classList.contains("hidden")) return;
  if (!/^[1-9]$/.test(e.key) || e.ctrlKey || e.metaKey || e.altKey) return;
  const hit = (G.numbered || [])[Number(e.key) - 1];
  if (hit) choose(hit);
});
document.querySelectorAll(".tab").forEach(t => t.onclick = () => {
  document.querySelectorAll(".tab").forEach(x => x.classList.toggle("active", x === t));
  document.querySelectorAll(".tab-body").forEach(x => x.classList.toggle("active", x.id === "tab-" + t.dataset.tab));
});
$("#btn-panel").onclick = () => $("#sheet").classList.toggle("open");
$("#btn-menu").onclick = () => modal("메뉴", "현재 진행을 JSON 파일로 저장하고 나중에 불러올 수 있습니다. 자동 저장은 하지 않습니다.", [
  ["계속하기", null, "primary"], ["게임 저장하기", saveCurrentGame], ["저장 파일 불러오기", openSaveFile], ["메인 메뉴로", () => show("menu")]]);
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
  if (G.meta.bae) {                             // 통합 서버에서는 이야기 모험을 사용합니다.
    document.querySelector('[data-go="arena"]').classList.add("hidden");
    $("#menu-note").textContent = "SRD 5.2 기반 1인 텍스트 어드벤처 · 통합 버전 (게임 진행·입력·출력 연결)";
  }
  show("menu");
})();
