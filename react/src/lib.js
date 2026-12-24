// 화면 공용 값·함수 (기존 web/app.js 맨 위 상수·도우미를 그대로 옮김). 판정·계산은 하지 않는다 — 서버 결과를 보여 줄 뿐

// 방 id → 배경 그림 파일 이름 (assets/bg/*). 새 방에 배경을 붙이려면 여기에 추가한다. 없으면 cloister_entry.
export const BG = { village_square: "village_square", halvik_house: "halvik_house", halvik_study: "halvik_study",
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

export const GROUP_LABEL = { pending: "결정", combat_action: "행동", bonus: "보너스 행동", combat_other: "그 밖", action: "행동",
  talk: "대화", item: "소모품", rest: "휴식", shop: "상점", move: "이동" };
// 선택지 구역 순서. 구역 이름(group)은 서버가 정한다.
export const GROUP_ORDER = ["pending", "combat_action", "bonus", "combat_other", "action", "talk", "item", "rest", "move", "shop"];   // shop은 맨 뒤 따로 된 판매 목록 칸
// 선택지 키: 1~9 다음은 a~z (판매 목록처럼 9개가 넘어도 키가 붙고, 키보드로 고를 수 있다)
export const CHOICE_KEYS = "123456789abcdefghijklmnopqrstuvwxyz";
// 추천 줄은 한 장소에서 이만큼 행동한 뒤부터 보인다 (막 도착했을 때는 선택지만 보여 공간을 아낀다)
export const SUGGEST_AFTER = 3;

const PHOTO_BGS = new Set(["village_square", "halvik_house", "halvik_study", "village_market", "well_side", "shaft_upper", "ledge_60", "shaft_lower",
  "cloister_entry", "cloister_mid", "cloister_bodies", "monk_cells", "infirmary", "infirmary_inner", "quarry_passage", "scriptorium_door",
  "scriptorium_hall", "scriptorium_desks", "armor_corner", "scriptorium_shelves", "stairs_down",
  "bell_chamber", "bell_underside", "bell_tongue", "sluice_works", "belfry_stair", "belfry_platform"]);
const PHOTO_PORTRAITS = new Set(["bran", "harin", "seo", "maren", "halvik", "sera", "mera", "gran", "odan", "villagers"]);

// 그림 주소: 배경·몬스터·초상 (플레이어·주요 인물은 .webp, 그 밖은 .svg)
export const bgUrl = name => `assets/bg/${name}.${PHOTO_BGS.has(name) ? "webp" : "svg"}`;
export const monsterSrc = kind => `assets/monsters/${kind}.webp`;
export const portraitSrc = id => `assets/portraits/${id}.${PHOTO_PORTRAITS.has(id) ? "webp" : "svg"}`;

// 챕터 번호 → 전환 화면 배경 (방 배경 재사용)
export const CHAPTER_BG = { 1: "village_square", 2: "shaft_upper", 3: "cloister_entry", 4: "scriptorium_hall", 5: "bell_chamber", 6: "belfry_platform" };

export const DICE_ROLL_MS = 2200;   // 주사위를 던져서 멈출 때까지 (화면을 누르면 바로 멈춤)
export const CHAPTER_MS = 4800;     // 챕터 화면이 저절로 닫히기까지

// 서버 호출. body가 있으면 POST(JSON), 없으면 GET. 서버가 오류(400·404)를 주면 error 문장으로 예외를 던진다.
export async function api(path, body) {
  const r = await fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {});
  const j = await r.json();
  if (!r.ok) throw new Error(j.error || r.statusText);
  return gpAll(j);
}

// 로그인 API에 POST 한 번 (응답 원본 그대로: 저장 데이터는 화면용 gp 변환을 거치면 안 됨)
async function post(path, body) {
  const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
  return { status: r.status, ok: r.ok, json: await r.json() };
}
const pause = ms => new Promise(done => setTimeout(done, ms));

// 리프레시 토큰으로 새 토큰 한 쌍 받기. 409(다른 탭이 방금 갱신)는 잠깐 기다리면 새 쿠키가 이미 와 있다
async function refresh() {
  const r = await post("/api/auth/refresh");
  if (r.status === 409) return pause(800);
  if (!r.ok) { const err = new Error(r.json.error || "다시 로그인해 주세요."); err.expired = true; throw err; }
  return r.json;
}

// 로그인이 필요한 호출. 액세스 토큰이 만료(401)면 한 번 갱신하고 다시 보낸다. 끝내 안 되면 err.expired
export async function authed(path, body) {
  let r = await post(path, body);
  if (r.status === 401) {
    await refresh();
    r = await post(path, body);
  }
  if (!r.ok) { const err = new Error(r.json.error || "요청이 실패했습니다."); err.expired = r.status === 401; throw err; }
  return r.json;
}

// 처음 열 때 로그인 상태. 액세스가 만료됐어도 리프레시가 살아 있으면 조용히 갱신한다
export async function whoami() {
  const me = await (await fetch("/api/auth/me")).json();
  if (!me.refresh) return me;
  try {
    const profile = await refresh();
    return profile ? { enabled: true, ...profile } : await (await fetch("/api/auth/me")).json();
  } catch { return { enabled: true, name: null, saved_at: null }; }
}

// 화폐 표기를 gp 하나로 통일한다 (1 gp = 10 sp = 100 cp). 서버가 보낸 글자 속 "3 sp", "2 gp 5 sp", "20 cp"를 gp로 바꿔 보여 준다.
// 계산은 서버가 하고, 여기서는 읽는 글자만 바꾼다. 숫자 사이에 낱말이 끼면 따로 계산한다.
const CP = { gp: 100, sp: 10, cp: 1 };
const MONEY = /\b\d+(?:\.\d+)?\s*(?:gp|sp|cp)\b(?:[ \t]+\d+(?:\.\d+)?\s*(?:gp|sp|cp)\b)*/g;
const UNIT = /(\d+(?:\.\d+)?)\s*(gp|sp|cp)\b/g;
export function gpText(text) {
  if (typeof text !== "string" || !/\d\s*(?:gp|sp|cp)\b/.test(text)) return text;
  return text.replace(MONEY, run => {
    let cp = 0;
    for (const m of run.matchAll(UNIT)) cp += parseFloat(m[1]) * CP[m[2]];
    const gp = Math.round(cp) / 100;
    return `${Number.isInteger(gp) ? gp : gp.toFixed(2).replace(/0+$/, "")} gp`;
  });
}
function gpAll(v) {
  if (typeof v === "string") return gpText(v);
  if (Array.isArray(v)) return v.map(gpAll);
  if (v && typeof v === "object") { const o = {}; for (const k of Object.keys(v)) o[k] = gpAll(v[k]); return o; }
  return v;
}

// 숫자 표기는 그대로 두고, 읽는 방법만 덧붙인다. 판정과 회복 계산은 서버가 한다.
export function diceTerms(text) {
  const terms = new Map();
  for (const match of String(text || "").matchAll(/\b(\d*)d(\d+)\b/gi)) {
    const count = Number(match[1] || 1), sides = Number(match[2]);
    if (count < 1 || count > 100 || sides < 2 || sides > 10000) continue;
    terms.set(match[0].toLowerCase(), `${match[0]}: ${sides}면 주사위 ${count}개${count > 1 ? "를 더함" : ""}`);
  }
  return [...terms.values()].slice(0, 2).join(" · ");
}

// 선택지 아래 작은 설명 (주사위 읽는 법)
export function choiceHelp(choice) {
  if (choice.id === "cmb:wind") return "10면 주사위 1개 + 전사 레벨만큼 체력 회복 · 보너스 행동과 사용 횟수 각각 1회";
  return diceTerms(`${choice.label} ${choice.check || ""}`);
}

// 옛 기술 이름을 쉬운 이름으로
export const friendlyLabel = text => String(text || "").replace(/Second Wind|세컨드 윈드|재기의 바람/gi, "숨 고르기 (체력 회복)");

// 몬스터 남은 체력 (표시용). 정보가 없으면 null
export function monsterHealth(monster) {
  if (monster.hp == null || monster.hp_max == null) return null;
  const maximum = Number(monster.hp_max), value = Number(monster.hp);
  if (!Number.isFinite(maximum) || maximum <= 0 || !Number.isFinite(value)) return null;
  const current = monster.out === "dead" ? 0 : Math.max(0, Math.min(maximum, value));
  return { current, maximum, percent: current / maximum * 100 };
}

// 받침이 있으면 a(은·이), 없으면 b(는·가)
export function josa(name, a, b) {
  const c = name.charCodeAt(name.length - 1);
  return (c >= 0xAC00 && c <= 0xD7A3 && (c - 0xAC00) % 28 !== 0) ? a : b;
}

// 화면 설정 저장 (브라우저 localStorage). 막혀 있으면 조용히 넘어간다
export function load(key) { try { return localStorage.getItem(key); } catch (e) { return null; } }
export function save(key, value) { try { localStorage.setItem(key, value); } catch (e) { /* 저장 못 해도 이번 화면에서는 동작 */ } }
