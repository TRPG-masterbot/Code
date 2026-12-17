// 화면 연출 3가지: 주사위, 챕터 전환, 결말. 게임 상태는 건드리지 않는 장식이다
// 챕터·결말 타이밍은 기존 web/app.js 코드를 그대로 옮겼다 (CSS 애니메이션을 다시 시작시키려면 DOM을 직접 다뤄야 해서 ref로 처리)
import { useEffect, useImperativeHandle, useRef } from "react";
import { DICE_ROLL_MS, CHAPTER_MS, CHAPTER_BG, bgUrl } from "../lib.js";
import "./dice.css";

const Sound = window.Sound;
const SHOW_MS = 2400;   // 멈춘 뒤 결과를 보여 주는 시간
const QUICK_MS = 650;   // 전투 주사위: 구르는 시간 (턴마다 굴리니 짧게)
const QUICK_SHOW = 1100; // 전투 주사위: 결과를 보여 주는 시간
const GAP_MS = 300;     // 멈춘 뒤 이만큼 지나야 다음 클릭으로 지운다 (더블클릭 한 번에 결과까지 지워지지 않게)

// a~b 사이 무작위 수
const rand = (a, b) => a + Math.random() * (b - a);

// ── 3D 주사위(20면체) ─────────────────────────────────────────────
// 그림 한 장을 돌리는 대신 삼각형 면 20개를 CSS 3D로 조립해 진짜 입체로 굴린다.
// 행렬(3x3, 한 줄 9칸)로 회전을 직접 계산해 matrix3d로 넘긴다. 면의 밝기도 같은 행렬로 매 프레임 다시 계산한다.
const mul = (A, B) => { const C = []; for (let i = 0; i < 3; i++) for (let j = 0; j < 3; j++) C[i * 3 + j] = A[i * 3] * B[j] + A[i * 3 + 1] * B[3 + j] + A[i * 3 + 2] * B[6 + j]; return C; };
const apply = (M, v) => [M[0] * v[0] + M[1] * v[1] + M[2] * v[2], M[3] * v[0] + M[4] * v[1] + M[5] * v[2], M[6] * v[0] + M[7] * v[1] + M[8] * v[2]];
const rotAxis = ([x, y, z], th) => { const c = Math.cos(th), s = Math.sin(th), t = 1 - c; return [t * x * x + c, t * x * y - s * z, t * x * z + s * y, t * x * y + s * z, t * y * y + c, t * y * z - s * x, t * x * z - s * y, t * y * z + s * x, t * z * z + c]; };
const css3d = (M, tx = 0, ty = 0, tz = 0) => `matrix3d(${M[0]},${M[3]},${M[6]},0,${M[1]},${M[4]},${M[7]},0,${M[2]},${M[5]},${M[8]},0,${tx},${ty},${tz},1)`;
const norm = v => { const l = Math.hypot(...v); return v.map(c => c / l); };
const sub = (p, q) => p.map((c, i) => c - q[i]), dot = (p, q) => p[0] * q[0] + p[1] * q[1] + p[2] * q[2];

// 20면체의 면 20개: 꼭짓점 12개 중 서로 가까운 셋. 면마다 가로축(ex)·세로축(ey)·바깥 방향(n)을 구해 둔다 (변 길이 2 기준)
const FACES = (() => {
  const g = (1 + Math.sqrt(5)) / 2, V = [];
  for (const a of [-1, 1]) for (const b of [-g, g]) V.push([0, a, b], [a, b, 0], [b, 0, a]);
  const out = [];
  for (let i = 0; i < 12; i++) for (let j = i + 1; j < 12; j++) for (let k = j + 1; k < 12; k++) {
    const e = (p, q) => Math.hypot(...sub(V[p], V[q]));
    if (Math.abs(e(i, j) - 2) > .01 || Math.abs(e(j, k) - 2) > .01 || Math.abs(e(i, k) - 2) > .01) continue;
    const n = norm([0, 1, 2].map(c => (V[i][c] + V[j][c] + V[k][c]) / 3));
    let ex = norm(sub(V[j], V[i]));
    const w = sub(V[k], V[i]), perp = w.map((c, q) => c - ex[q] * dot(w, ex));
    const ey = norm(perp).map(c => -c);   // 꼭대기가 위로 가도록 (화면 y는 아래가 +)
    const cr = [ex[1] * ey[2] - ex[2] * ey[1], ex[2] * ey[0] - ex[0] * ey[2], ex[0] * ey[1] - ex[1] * ey[0]];
    if (dot(cr, n) < 0) ex = ex.map(c => -c);
    out.push({ ex, ey, n, num: 0 });
  }
  // 마주 보는 면의 합이 21이 되게 번호를 붙인다 (실제 d20과 같은 규칙)
  const ks = [1, 4, 7, 10, 3, 6, 9, 2, 5, 8]; let q = 0;
  out.forEach((f, i) => { if (f.num) return; const o = out.findIndex(h => dot(h.n, f.n) < -.99); f.num = ks[q]; out[o].num = 21 - ks[q]; q++; });
  return out;
})();
const LIGHT = norm([-0.35, -0.55, 0.75]);

// 주사위 하나를 만들어 stage에 붙인다. value가 나온 면이 정면(꼭대기가 위)에 오는 최종 방향(Mfin)도 같이 정한다
function buildDie(stage, a, value, spin, axis, tilt, spin2 = 0, axis2 = [0, 1, 0], decay = 2.6, sim = null) {
  const mk = (tag, cls) => { const e = document.createElement(tag); e.className = cls; return e; };
  const die = mk("div", "dt-die"), shadow = mk("div", "dt-shadow"), d3 = mk("div", "dt-3d"), cube = mk("div", "dt-cube");
  const hgt = a * Math.sqrt(3) / 2, k = a / 2, inr = 1.5115 * k;
  shadow.style.cssText = `width:${a * 1.7}px;height:${a * 0.55}px;left:${-a * 0.85}px;top:${-a * 0.275}px`;
  // 시뮬레이션으로 굴린 주사위는 멈춘 방향이 이미 정해져 있다: 위를 보는 면의 숫자와 결과 숫자가 있는 면의 숫자를 맞바꿔 결과가 위에 오게 한다
  const nums = FACES.map(f => f.num);
  if (sim) {
    let top = 0; FACES.forEach((f, i) => { if (apply(sim.end, f.n)[2] > apply(sim.end, FACES[top].n)[2]) top = i; });
    let vi = FACES.findIndex(f => f.num === value); if (vi < 0) vi = FACES.findIndex(f => f.num === 20);
    [nums[top], nums[vi]] = [nums[vi], nums[top]];
  }
  const els = FACES.map((f, fi) => {
    const e = mk("div", "dt-face"), i = document.createElement("i"), b = document.createElement("b");
    b.textContent = nums[fi]; b.style.fontSize = `${a * 0.34}px`;
    const W = a * 1.015, H = hgt * 1.015;   // 면을 살짝 키워 이웃 면과 맞닿게 한다 (틈 방지)
    e.style.cssText = `transform-origin:50% 66.667%;width:${W}px;height:${H}px;left:${-W / 2}px;top:${-H * 2 / 3}px;transform:matrix3d(${f.ex[0]},${f.ex[1]},${f.ex[2]},0,${f.ey[0]},${f.ey[1]},${f.ey[2]},0,${f.n[0]},${f.n[1]},${f.n[2]},0,${f.n[0] * inr},${f.n[1] * inr},${f.n[2] * inr},1)`;
    e.append(i, b); cube.append(e); return { i, b, n: f.n };
  });
  const hit = mk("div", "dt-hit"); hit.style.cssText = `width:${a * 2}px;height:${a * 2}px;left:${-a}px;top:${-a}px`;   // 클릭 받는 투명 원
  d3.append(cube); die.append(shadow, d3, hit); stage.append(die);
  const t = FACES.find(f => f.num === value) || FACES.find(f => f.num === 20);
  const R = [...t.ex, ...t.ey, ...t.n];   // 행: 이 면을 정면으로 보내는 회전
  const Mfin = sim ? sim.end : mul(mul(rotAxis([1, 0, 0], -0.22), mul(rotAxis([0, 1, 0], 0.16), rotAxis([0, 0, 1], tilt * Math.PI / 180))), R);
  // 진행도 t(0~1)에서의 회전: 처음엔 많이 돌고 있다가 갈수록 줄어 최종 방향으로 들어간다
  const at = sim ? sim.at : t01 => mul(mul(rotAxis(axis, spin * Math.PI / 180 * Math.pow(1 - t01, decay)), rotAxis(axis2, spin2 * Math.PI / 180 * Math.pow(1 - t01, decay * 0.85))), Mfin);
  // 면 밝기: 지금 방향에서 앞을 보는 면만, 빛 방향과 얼마나 마주 보는지로 정한다
  const lit = (t01, Mover) => {
    const M = Mover || at(t01);
    els.forEach(f => {
      const w = apply(M, f.n);
      if (w[2] < 0.02) return;
      const br = Math.max(0, Math.min(1, 0.3 + 0.7 * dot(w, LIGHT)));
      const L = 24 + br * 68;                               // 빛을 등진 면은 어둡고, 마주 본 면은 밝다
      f.i.style.background = `hsl(${38 + br * 4} ${40 + br * 6}% ${L}%)`;
      f.b.style.color = L < 52 ? "#f7e8c4" : "#1f1407";      // 어두운 면은 숫자를 밝게
    });
  };
  return { die, shadow, d3, cube, hit, at, lit, a, Mfin };
}

// 주사위 하나의 움직임: 화면 밖에서 툭 던져져 호를 그리며 날아와 바닥에 닿고, 작게 두어 번 튕기다
// 속도가 줄면서 데구르르 구르며 가운데에 멈춘다. 반환값은 주사위 몸통·큐브 회전·그림자 세 가지 키프레임
const LAND = [0, 0.34, 0.56, 0.72, 0.84, 0.93, 1];       // 바닥에 닿는 시각 (첫 구간은 던져서 날아오는 중)
const BOUNCE = [0, 0.30, 0.13, 0.06, 0.025, 0.01];       // 구간별 튕김 높이
function path(m, from, to) {
  const ts = new Set();
  for (let i = 0; i <= 60; i++) ts.add(i / 60);
  LAND.forEach(t => ts.add(t));
  const body = [], cube = [], shade = [];
  [...ts].sort((p, q) => p - q).forEach(t => {
    const s = 1 - Math.pow(1 - t, 2.6);                   // 가로 진행: 갈수록 느려진다 (바닥 마찰)
    let k = LAND.findIndex((v, i) => t >= v && t <= LAND[i + 1]);
    if (k < 0) k = LAND.length - 2;
    const u = (t - LAND[k]) / (LAND[k + 1] - LAND[k]);
    const h = k === 0 ? 1.7 * (1 - u) * (u + 0.45) : BOUNCE[k] * 4 * u * (1 - u);   // 공중 높이
    const x = from.x + (to.x - from.x) * s, y = from.y + (to.y - from.y) * s - h * 44;
    body.push({ offset: t, transform: `translate(${x}px, ${y}px) scale(${1 + h * 0.8})`, easing: "linear" });
    cube.push({ offset: t, transform: css3d(m.at(t)), easing: "linear" });
    shade.push({ offset: t, transform: `translate(${h * 24}px, ${m.a * 0.85 + h * 36}px) scale(${1 - h * 0.12})`, opacity: Math.max(0.15, 0.6 - h * 0.28), easing: "linear" });
  });
  return { body, cube, shade };
}

// 굴러가는 길 (발더스 게이트 3 주사위 연출 참고): 가운데에 놓인 주사위를 힘껏 던지면 빠르게 날아가 떨어지고,
// 바닥을 데구르르 굴러 화면 가장자리(벽)에 닿으면 튕겨 나가며 화면을 넓게 오가다가, 마찰로 속도가 줄어 멈춘다.
// 실제로 물리처럼 한 프레임씩 계산(시뮬레이션)해서 위치·높이·회전을 만든다 — 굴러간 거리만큼 주사위가 구른다.
const ROLL_START = 0.14;                                                // 던져서 날아가는 구간 (이 뒤로는 바닥을 굴러간다)
const HOPS = [[0, 0.18, 0.30], [0.18, 0.34, 0.14], [0.34, 0.5, 0.07], [0.5, 0.64, 0.035], [0.64, 1, 0]];   // [시작, 끝, 높이]: 굴러가며 통통 튀는 정도
const SIM_N = 240;
// bounds = 가운데 기준으로 주사위 중심이 갈 수 있는 범위 {x0, x1, y0, y1}. 벽에 닿으면 반대로 튕긴다
function simRoll(bounds, off, a, T) {
  const dt = T / SIM_N, R = a * 0.8, airT = ROLL_START * T, k = 5 / T;
  const side = Math.random() < 0.5 ? -1 : 1, ang = rand(-0.55, 0.55), v0 = rand(2300, 2800);
  let x = off, y = 0, vx = side * Math.cos(ang) * v0, vy = Math.sin(ang) * v0 * 0.8;
  let M = rotAxis(norm([rand(-1, 1), rand(-1, 1), rand(-1, 1)]), rand(0, 6.28));
  const airAxis = norm([rand(-1, 1), rand(-1, 1), rand(-1, 1)]), airSpin = rand(22, 32) * (Math.random() < 0.5 ? -1 : 1);   // 공중에서 도는 속도(rad/s)
  const out = { x: [], y: [], h: [], M: [], hits: [] };
  for (let i = 0; i <= SIM_N; i++) {
    const t = i * dt;
    let h;
    if (t < airT) { const u = t / airT; h = 2.8 * 4 * u * (1 - u); }
    else {
      const u = (t - airT) / (T - airT), hp = HOPS.find(v => u >= v[0] && u <= v[1]) || HOPS[HOPS.length - 1], v = (u - hp[0]) / (hp[1] - hp[0]);
      h = hp[2] * 4 * v * (1 - v);
    }
    out.x.push(x); out.y.push(y); out.h.push(h); out.M.push(M);
    // 다음 걸음
    const px = x, py = y;
    if (t < airT) M = mul(rotAxis(airAxis, airSpin * dt), M);                  // 공중: 제멋대로 빙글빙글
    else { const f = Math.exp(-k * dt); vx *= f; vy *= f; if (Math.hypot(vx, vy) < 14) vx = vy = 0; }   // 바닥: 마찰로 점점 느려진다
    x += vx * dt; y += vy * dt;
    if (x < bounds.x0) { x = 2 * bounds.x0 - x; vx = Math.abs(vx) * 0.85; out.hits.push(t / T); }       // 벽에 부딪혀 튕긴다
    if (x > bounds.x1) { x = 2 * bounds.x1 - x; vx = -Math.abs(vx) * 0.85; out.hits.push(t / T); }
    if (y < bounds.y0) { y = 2 * bounds.y0 - y; vy = Math.abs(vy) * 0.85; out.hits.push(t / T); }
    if (y > bounds.y1) { y = 2 * bounds.y1 - y; vy = -Math.abs(vy) * 0.85; out.hits.push(t / T); }
    const dx = x - px, dy = y - py, d = Math.hypot(dx, dy);
    if (t >= airT && d > 1e-6) M = mul(rotAxis(norm([-dy, dx, 0]), d / R * 1.15), M);   // 굴러간 거리만큼 구른다
  }
  out.end = out.M[SIM_N];
  out.at = t01 => out.M[Math.max(0, Math.min(SIM_N, Math.round(t01 * SIM_N)))];
  return out;
}
function trayPath(m, sim, c) {
  const body = [], cube = [], shade = [];
  for (let i = 0; i <= SIM_N; i++) {
    const t = i / SIM_N, h = sim.h[i];
    body.push({ offset: t, transform: `translate(${c.x + sim.x[i]}px, ${c.y + sim.y[i] - h * 40}px) scale(${1 + h * 0.4})`, easing: "linear" });
    cube.push({ offset: t, transform: css3d(sim.M[i]), easing: "linear" });
    shade.push({ offset: t, transform: `translate(${h * 20}px, ${m.a * 0.85 + h * 30}px) scale(${1 - h * 0.1})`, opacity: Math.max(0.15, 0.6 - h * 0.25), easing: "linear" });
  }
  return { body, cube, shade };
}

// 던질 방향: 화면 밖 왼쪽·오른쪽·아래 중 한 곳에서 날아온다
function origin(w, h) {
  const side = Math.floor(Math.random() * 3);
  if (side === 0) return { x: -120, y: rand(h * 0.5, h + 60) };
  if (side === 1) return { x: w + 120, y: rand(h * 0.5, h + 60) };
  return { x: rand(w * 0.2, w * 0.8), y: h + 140 };
}

// 결과 화면: [성공/실패 글자] + 20면체 틀 안의 큰 숫자 + 작은 계산식.
// 성공이면 번쩍임·빛줄기·고리·불꽃이 크게 터지고, 실패는 작게 금이 간 틀에 먼지가 떨어진다
const EMBLEM = `<svg class="dt-emblem" viewBox="0 0 200 200" aria-hidden="true">
  <defs>
    <linearGradient id="dtgOk" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff4cf"/><stop offset=".55" stop-color="#f0d38c"/><stop offset="1" stop-color="#c9973f"/></linearGradient>
    <linearGradient id="dtgBad" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#cfc5b8"/><stop offset="1" stop-color="#8a7d70"/></linearGradient>
  </defs>
  <polygon class="hex" points="100,4 183,52 183,148 100,196 17,148 17,52"/>
  <g class="edges"><polygon points="100,40 146,118 54,118"/><path d="M100 40V4M146 118L183 148M146 118L183 52M146 118L100 196M54 118L17 148M54 118L17 52M54 118L100 196M100 40L183 52M100 40L17 52"/></g>
  <path class="crack" d="M118 20 L108 62 L124 84 L104 120 L118 150 L102 196"/>
</svg>`;
function resultView({ label, tone, num, calc, at, quick, crit }) {
  const el = document.createElement("div");
  el.className = `dt-result ${tone}${crit ? " crit" : ""}`;
  el.style.left = `${at.x}px`; el.style.top = `${at.y}px`;
  el.innerHTML = `<div class="dt-label">${label}</div><div class="dt-stack">${EMBLEM}<div class="dt-big">${num}</div></div><div class="dt-sub">${calc}</div>`;
  const fx = document.createElement("div"); fx.className = "dt-fx";
  const mk = (cls, css) => { const i = document.createElement("i"); i.className = cls; if (css) i.style.cssText = css; fx.append(i); };
  // 성공·실패 모두 같은 조용한 연출(위에서 툭 내려앉고 가루가 떨어짐). 성공은 금색, 실패는 회색으로 색만 다르다
  for (let i = 0; i < (crit ? 10 : 7); i++) mk("dt-dust", `--dx:${rand(-70, 70)}px;--dy:${rand(40, 100)}px;--sz:${rand(4, 8)}px;animation-delay:${.25 + rand(0, .15)}s`);
  el.prepend(fx);
  return el;
}

// 주사위 연출 두 가지:
//  · 판정(기본): 판정 틀(제목·난이도)에 주사위가 놓여 천천히 돈다 → 플레이어가 주사위를 누르면(또는 Enter·Space) 위로 던져져
//    틀 안에서 벽에 튕기며 데구르르 구르다 가운데에 멈춘다 → 큰 숫자 결과.
//  · 전투 중(quick) / 애니메이션 줄이기: 누를 필요 없이 바로 짧게 굴린다.
// 숫자는 엔진이 굴린 값(ev.data)을 그대로 보여 준다 — 여기서 다시 굴리지 않는다.
// 굴러가는 중 화면을 누르면 바로 멈추고 결과만 보인다. 부모는 ref.current.show(ev, quick)로 부르고, 멈춘 순간 끝나는 Promise를 받는다
export function Dice({ ref }) {
  const rootRef = useRef(null), stageRef = useRef(null), textRef = useRef(null);
  const run = useRef(null);   // 지금 굴리는 중인 연출 (건너뛰기용)

  // 굴리는 중이면 바로 멈춘다. 굴리는 중 한 번 누르면(터치) 건너뛴다. 누르길 기다리는 중에는 주사위를 눌러야만 시작한다
  function skip() {
    const r = run.current;
    if (r && !r.done && !r.waiting && performance.now() - r.startedAt > 400) r.anims.forEach(a => a.finish());   // 막 굴리기 시작한 클릭은 무시
  }

  useImperativeHandle(ref, () => ({
    // 굴림 연출 시작. 멈춰서 결과가 보이는 순간 끝나는 Promise를 돌려준다
    // full: 개발자 미리보기용. 컴퓨터의 '애니메이션 줄이기' 설정이 켜져 있어도 굴리는 연출을 그대로 보여 준다
    show(ev, quick = false, full = false) {
      const d = ev.data, root = rootRef.current, stage = stageRef.current, text = textRef.current;
      const roll = d.roll ?? (d.rolls ? d.rolls[0] : "?");
      const ok = d.success ?? d.hit;
      const res = d.crit ? ["치명타!", "crit"] : ok ? [d.hit !== undefined ? "명중" : "성공", "ok"] : [d.hit !== undefined ? "빗나감" : "실패", "bad"];
      const target = d.dc != null ? `DC ${d.dc}` : d.ac != null ? `AC ${d.ac}` : "";
      const rolls = d.rolls && d.rolls.length > 1 ? ` <span class="muted">(${d.rolls.join(", ")} 중)</span>` : "";
      const mod = d.mod != null ? d.mod : (typeof roll === "number" && d.total != null ? d.total - roll : null);  // 표시만 (계산은 엔진 결과)
      const calcHtml = `d20 ${roll}${rolls}${mod != null ? ` ${mod >= 0 ? "+" : ""}${mod}` : ""} = <b>${d.total}</b> ${target ? "vs " + target : ""}`;
      const title = ((ev.text || "").match(/의\s+(.+?)\s+(?:판정|공격)/) || [])[1];   // "브란의 매력(설득) 판정: ..." → "매력(설득)"

      // 이전 연출이 남아 있으면 정리
      const prev = run.current;
      if (prev) {
        prev.anims.forEach(x => x.cancel()); prev.idle.forEach(x => x.cancel());
        cancelAnimationFrame(prev.raf); clearTimeout(prev.hide); clearTimeout(prev.gone);
        document.removeEventListener("pointerdown", prev.away, true); document.removeEventListener("keydown", prev.key); document.removeEventListener("pointerdown", prev.skipDown, true); document.removeEventListener("mousedown", prev.noSel, true);
        if (!prev.done) { prev.done = true; prev.finish(); }
        prev.left();
      }

      // 굴릴 주사위: 이점·불리점이면 2개 (쓰인 값 하나만 밝게), 아니면 1개
      const faces = d.rolls && d.rolls.length > 1 ? d.rolls : [roll];
      const used = faces.indexOf(roll);
      const w = window.innerWidth, h = window.innerHeight;
      // 컴퓨터의 "애니메이션 줄이기" 설정이 켜져 있으면 날아오지 않고 제자리에서 잠깐 멈춘다
      const still = !full && window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      const tray = !quick && !still;   // 판정 틀 + 눌러서 굴리기
      const ms = still ? 600 : quick ? QUICK_MS : DICE_ROLL_MS;
      const a = quick ? Math.min(60, w * 0.14) : Math.min(92, w * 0.22);   // 주사위 한 변의 길이
      const spread = Math.min(quick ? 120 : 200, w * 0.3);
      const center = { x: w / 2, y: tray ? h * 0.46 : h * 0.42 };
      const bounds = { x0: -(w / 2 - a * 0.9), x1: w / 2 - a * 0.9, y0: -(h * 0.46 - a * 0.9), y1: h * 0.54 - a * 0.9 };   // 주사위가 굴러다니는 범위: 게임 화면 전체 (가장자리 벽에 튕긴다)
      const from = origin(w, h);
      stage.innerHTML = "";

      let panel = null;   // 굴리기 전에 보이는 안내 글 (박스 없이 글자만)
      if (tray) {
        panel = document.createElement("div");
        panel.className = "dt-hint";
        panel.style.cssText = `left:${center.x}px;top:${center.y + a * 1.7}px`;
        panel.textContent = "화면 아무 곳이나 눌러 주사위를 굴리세요";
        stage.append(panel);
      }

      const dice = faces.map((face, i) => {
        const off = tray ? (i - (faces.length - 1) / 2) * a * 1.5 : 0;
        const to = tray ? { x: center.x + off, y: center.y }
          : { x: center.x + (i - (faces.length - 1) / 2) * spread + rand(-20, 20), y: center.y + rand(-20, 20) };
        const start = tray ? to : quick ? { x: to.x + rand(-70, 70), y: to.y - rand(110, 150) }   // 바로 위에서 떨어진다
          : { x: from.x + rand(-40, 40), y: from.y + rand(-40, 40) };
        const sign = () => (Math.random() < 0.5 ? -1 : 1);
        const plan = tray ? simRoll(bounds, off, a, ms / 1000) : null;
        const spin = (quick ? rand(360, 540) : rand(900, 1500)) * sign();
        const dx = to.x - start.x, dy = to.y - start.y;                       // 굴러가는 방향에 수직인 축으로 돈다
        const axis = tray ? [0, 1, 0] : norm([-dy, dx, Math.hypot(dx, dy) * 0.35]);   // 굴러가는 방향에 수직인 축
        const axis2 = norm([rand(-1, 1), rand(-1, 1), rand(-0.5, 0.5)]);
        const m = buildDie(stage, a, Number(face), spin, axis, rand(-10, 10), tray ? 0 : 0, axis2, 2.6, plan);
        return { ...m, face, to, start, pts: plan };
      });

      text.innerHTML = tray ? "" : `<div class="res rolling-txt">굴리는 중… <small>(화면을 누르면 건너뜀)</small></div>`;
      text.classList.remove("show");
      root.classList.remove("hidden", "out", "settled", "win", "lose", "crit", "waiting");
      root.classList.toggle("fight", quick);   // 클래스 이름 quick은 style.css(.quick div)와 겹쳐서 안 씀

      let finish;
      const done = new Promise(resolve => { finish = resolve; });
      const r = { anims: [], idle: [], startedAt: 0, done: false, waiting: false, finish, raf: null, hide: null, gone: null, away: null, key: null, left: null };
      r.leftP = new Promise(resolve => { r.left = resolve; });   // 결과까지 사라진 순간
      run.current = r;

      // 멈춘 순간 (끝까지 굴렀거나 건너뛰었을 때): 주사위가 커지며 사라지고 큰 숫자 + 효과음
      const settle = () => {
        if (r.done || run.current !== r) return;
        r.done = true; cancelAnimationFrame(r.raf); document.removeEventListener("pointerdown", r.skipDown, true); window.getSelection()?.removeAllRanges();
        setTimeout(() => document.removeEventListener("mousedown", r.noSel, true), 500);   // 막 더블클릭한 두 번째 누름까지 글자 선택을 막는다
        dice.forEach(x => x.lit(1));
        root.classList.remove("rolling"); root.classList.add("settled", d.crit ? "crit" : ok ? "win" : "lose");
        // 결과 연출: 주사위는 커지며 사라지고, 그 자리에 20면체 틀 + 나온 숫자가 뜬다
        const hero = dice[used] || dice[0];
        dice.forEach(x => { x.d3.classList.add("dt-zoom"); x.die.classList.add("dt-out"); });
        if (panel) panel.classList.add("dt-tray-out");
        stage.append(resultView({ label: res[0], tone: res[1], num: faces[used >= 0 ? used : 0], calc: calcHtml, at: hero.to, quick, crit: !!d.crit }));
        text.innerHTML = ""; text.classList.remove("show");
        Sound.sfx(d.crit ? "crit" : ok ? (d.hit !== undefined ? "hit" : "success") : (d.hit !== undefined ? "miss" : "fail"));
        // 천천히 사라지기. 그 전에 화면을 한 번 더 누르면(멈춘 뒤 0.3초부터) 바로 사라진다
        const clear = () => {
          clearTimeout(r.hide); clearTimeout(r.gone);
          document.removeEventListener("pointerdown", r.away, true);
          root.classList.add("hidden");
          r.left();
        };
        const at = performance.now();
        r.away = () => { if (performance.now() - at >= GAP_MS) clear(); };   // 누른 클릭은 막지 않아 선택지도 그대로 눌린다
        document.addEventListener("pointerdown", r.away, true);
        r.hide = setTimeout(() => {
          root.classList.add("out");
          r.gone = setTimeout(clear, 400);
        }, quick ? QUICK_SHOW : SHOW_MS);
        finish();
      };

      // 굴리기 시작 (판정: 주사위를 누른 순간 / 전투·애니메이션 줄이기: 바로)
      const go = () => {
        if (r.done || !run.current || run.current !== r) return;
        r.waiting = false; r.startedAt = performance.now(); cancelAnimationFrame(r.raf); root.classList.remove("waiting"); root.classList.add("rolling");
        r.idle.forEach(x => x.cancel()); r.idle = [];
        document.removeEventListener("keydown", r.key);
        if (!quick) {
          r.skipDown = () => {   // 굴러가는 중 화면 어디든 한 번 누르면(터치) 건너뛴다. 굴리기 시작한 직후 0.4초는 무시(같은 손동작 방지)
            if (performance.now() - r.startedAt < 400) return;
            window.getSelection()?.removeAllRanges(); skip();
          };
          document.addEventListener("pointerdown", r.skipDown, true);
        }
        if (panel) { panel.textContent = "화면 아무 곳이나 터치하면 건너뜁니다"; panel.style.left = `${w / 2}px`; panel.style.top = "84px"; panel.classList.add("dt-skip"); }
        Sound.sfx(quick ? "dicefast" : tray ? "dicetray" : "dice");
        if (tray) [ROLL_START, ...dice[0].pts.hits].forEach(f => setTimeout(() => { if (!r.done && run.current === r) Sound.sfx("wall"); }, f * ms));   // 떨어질 때·벽에 부딪힐 때마다 "쿵"
        dice.forEach(x => {
          if (still) {
            const f = o => [o, o];
            r.anims.push(x.die.animate(f({ transform: `translate(${x.to.x}px, ${x.to.y}px)` }), { duration: ms, fill: "forwards" }),
              x.cube.animate(f({ transform: css3d(x.at(1)) }), { duration: ms, fill: "forwards" }),
              x.shadow.animate(f({ transform: `translate(0, ${a * 0.85}px)`, opacity: .5 }), { duration: ms, fill: "forwards" }));
            return;
          }
          const k = tray ? trayPath(x, x.pts, center) : path(x, x.start, x.to);
          r.anims.push(x.die.animate(k.body, { duration: ms, fill: "forwards" }),
            x.cube.animate(k.cube, { duration: ms, fill: "forwards" }),
            x.shadow.animate(k.shade, { duration: ms, fill: "forwards" }));
        });
        // 굴러가는 동안 면의 밝기를 매 프레임 다시 계산한다 (돌아가는 방향에 따라 빛을 받는 면이 바뀐다)
        const t0 = performance.now();
        const frame = () => {
          if (r.done) return;
          const p = Math.min(1, (performance.now() - t0) / Math.max(1, ms));
          dice.forEach(x => x.lit(still ? 1 : p));
          r.raf = requestAnimationFrame(frame);
        };
        frame();
        Promise.all(r.anims.map(x => x.finished)).then(settle, () => {});
      };

      if (!tray) { root.classList.add("rolling"); go(); return done; }

      // 판정 틀: 주사위가 제자리에서 천천히 돌며 눌러 주길 기다린다
      r.waiting = true; r.go = go; root.classList.add("waiting");
      r.noSel = e => e.preventDefault();   // 더블클릭 때 글자가 선택·복사되지 않게 한다
      document.addEventListener("mousedown", r.noSel, true);
      const Q = th => mul(rotAxis([0, 1, 0], th), rotAxis(norm([1, 0, 0.3]), 0.9));
      dice.forEach(x => {
        x.die.style.transform = `translate(${x.to.x}px, ${x.to.y}px)`;
        x.shadow.style.transform = `translate(0, ${a * 0.85}px)`; x.shadow.style.opacity = ".5";
        const frames = []; for (let i = 0; i <= 24; i++) frames.push({ offset: i / 24, transform: css3d(Q(i / 24 * Math.PI * 2)), easing: "linear" });
        r.idle.push(x.cube.animate(frames, { duration: 8000, iterations: Infinity }));
        x.die.classList.add("dt-click");
        x.hit.addEventListener("click", e => { e.stopPropagation(); go(); });   // 눌린 클릭이 바깥(건너뛰기)으로 번지지 않게 막는다
      });
      const idleLight = () => {
        if (!r.waiting) return;
        const ph = ((r.idle[0].currentTime || 0) % 8000) / 8000;      // 천천히 도는 주사위와 같은 시점
        dice.forEach(x => x.lit(null, Q(ph * Math.PI * 2)));
        r.raf = requestAnimationFrame(idleLight);
      };
      idleLight();
      r.key = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(); } };
      document.addEventListener("keydown", r.key);
      Sound.sfx("click");
      return done;
    },
    // 결과 글까지 사라질 때 끝나는 Promise (챕터 화면이 결과를 덮지 않게 기다릴 때)
    gone() {
      return run.current ? run.current.leftP : Promise.resolve();
    },
  }), []);

  return (
    <div id="dice" className="dice-throw dice-throw--root hidden" ref={rootRef} onClick={() => { const r = run.current; if (r && r.waiting) r.go(); else if (rootRef.current.classList.contains("fight")) skip(); }} aria-live="polite">
      <div className="dt-stage" ref={stageRef}></div>
      <div className="dice-text dt-text" id="dice-text" ref={textRef}></div>
    </div>
  );
}

// 챕터 전환 화면: 전체 화면을 검게 덮고 "챕터 N / 장소 이름"을 천천히 띄운다. 클릭으로 건너뛴다
// 이 동안 선택지는 눌리지 않는다 (onBlock(true) → 끝나면 onBlock(false))
export function Chapter({ ref, onBlock }) {
  const cardRef = useRef(null), imgRef = useRef(null), numRef = useRef(null), titleRef = useRef(null);
  const state = useRef({ open: false });

  useImperativeHandle(ref, () => ({
    // 챕터 n, 제목 title로 전환 화면 띄우기
    show(n, title) {
      const card = cardRef.current, s = state.current;
      clearTimeout(s.t); clearTimeout(s.h);
      imgRef.current.style.backgroundImage = CHAPTER_BG[n] ? `url(${bgUrl(CHAPTER_BG[n])})` : "none";
      numRef.current.textContent = `챕터 ${n}`; titleRef.current.textContent = title;
      card.classList.remove("hidden", "out", "go"); void card.offsetWidth; card.classList.add("go");
      s.open = true; onBlock(true); Sound.sfx("chapter");
      const done = () => {
        if (!s.open) return;
        s.open = false; onBlock(false); card.classList.add("out");
        s.h = setTimeout(() => card.classList.add("hidden"), 950);
      };
      card.onclick = done;
      s.t = setTimeout(done, CHAPTER_MS);
    },
  }), [onBlock]);

  return (
    <div id="chapter-card" className="chapter-card hidden" aria-hidden="true" ref={cardRef}>
      <div className="cc-img" id="cc-img" ref={imgRef}></div><div className="cc-shade"></div><div className="cc-fog"></div><div className="cc-fog f2"></div>
      <div className="cc-inner"><div className="cc-num" id="cc-num" ref={numRef}></div><div className="cc-rule"></div><div className="cc-title" id="cc-title" ref={titleRef}></div></div>
    </div>
  );
}

// 결말 연출: 장면 이미지가 겹쳐 바뀌고 서술이 한 줄씩 떠오른다. 클릭(또는 Space·Enter)으로 넘기고,
// 마지막에 제목 카드와 [새 게임]/[메인 메뉴]가 나온다. 결말마다 새로 그려진다 (부모가 key를 바꿈)
// seq: 결말 내용, onClose: 버튼을 눌렀을 때, onHidden: 사라지는 연출이 끝났을 때
export function Ending({ seq, onClose, onHidden }) {
  const rootRef = useRef(null), aRef = useRef(null), bRef = useRef(null), lineRef = useRef(null), nextRef = useRef(null);
  const titleRef = useRef(null), skipRef = useRef(null), kickerRef = useRef(null), nameRef = useRef(null), subRef = useRef(null);
  const newRef = useRef(null), menuRef = useRef(null);

  useEffect(() => {
    const root = rootRef.current, imgs = [aRef.current, bRef.current], line = lineRef.current, next = nextRef.current, title = titleRef.current;
    let idx = -1, cur = 0, typing = null, full = "", finished = false;
    const timers = [];
    seq.slides.forEach(([img]) => { const i = new Image(); i.src = `assets/bg/${img}.webp`; });   // 미리 불러와 장면 전환이 끊기지 않게
    void root.offsetWidth; root.classList.add("on"); root.setAttribute("aria-hidden", "false");
    // 다음 장면 그림으로 겹쳐 바꾸기
    const setImage = name => {
      const nxt = imgs[1 - cur], old = imgs[cur];
      nxt.src = `assets/bg/${name}.webp`; nxt.classList.remove("show"); void nxt.offsetWidth; nxt.classList.add("show");
      old.classList.remove("show"); cur = 1 - cur;
    };
    // 한 줄을 한 글자씩 띄우기
    const typeLine = text => {
      clearInterval(typing); full = text; line.textContent = ""; next.classList.remove("ready");
      let k = 0;
      typing = setInterval(() => {
        k++; line.textContent = full.slice(0, k);
        if (k >= full.length) { clearInterval(typing); typing = null; next.classList.add("ready"); }
      }, 46);
    };
    // 마지막 제목 카드
    const toTitle = () => {
      if (finished) return; finished = true; clearInterval(typing); typing = null;
      kickerRef.current.textContent = seq.kicker; nameRef.current.textContent = seq.name; subRef.current.textContent = seq.sub;
      line.textContent = ""; next.classList.remove("ready"); skipRef.current.style.display = "none";
      title.classList.remove("hidden"); void title.offsetWidth; title.classList.add("on");
      Sound.sfx("chapter");
    };
    // 클릭 한 번: 타자 중이면 한 줄 다 보이기, 아니면 다음 장면
    const advance = () => {
      if (finished) return;
      if (typing) { clearInterval(typing); typing = null; line.textContent = full; next.classList.add("ready"); return; }
      idx++;
      if (idx >= seq.slides.length) return toTitle();
      const [img, text] = seq.slides[idx];
      setImage(img); typeLine(text);
    };
    // 버튼으로 닫기: 서서히 사라진 뒤 부모에게 알림
    const close = () => {
      document.removeEventListener("keydown", onKey);
      root.classList.remove("on"); root.setAttribute("aria-hidden", "true");
      timers.push(setTimeout(onHidden, 1400));
      onClose();
    };
    const onKey = e => { if (e.key === " " || e.key === "Enter") { e.preventDefault(); advance(); } };
    document.addEventListener("keydown", onKey);
    root.onclick = e => { if (title.contains(e.target)) return; advance(); };
    skipRef.current.onclick = e => { e.stopPropagation(); toTitle(); };
    newRef.current.onclick = close;
    menuRef.current.onclick = close;
    timers.push(setTimeout(advance, 1500));   // 검은 화면에서 서서히 밝아진 뒤 첫 장면
    return () => { document.removeEventListener("keydown", onKey); clearInterval(typing); timers.forEach(clearTimeout); };
    // 결말 하나에 한 번만 실행 (부모가 key로 새로 그림)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <div id="ending" className="ending" aria-hidden="true" ref={rootRef}>
      <div className="en-bg"><img id="en-a" className="en-img" alt="" ref={aRef} /><img id="en-b" className="en-img" alt="" ref={bRef} /></div>
      <div className="en-vignette"></div>
      <button id="en-skip" className="en-skip" type="button" ref={skipRef}>건너뛰기</button>
      <div className="en-text" id="en-text"><p id="en-line" ref={lineRef}></p><span className="en-next" id="en-next" ref={nextRef}>▾</span></div>
      <div className="en-title hidden" id="en-title" ref={titleRef}>
        <div className="et-kicker" id="et-kicker" ref={kickerRef}></div><div className="et-rule"></div><div className="et-name" id="et-name" ref={nameRef}></div><div className="et-sub" id="et-sub" ref={subRef}></div>
        <div className="et-buttons"><button id="et-new" className="btn primary" type="button" ref={newRef}>새 게임</button><button id="et-menu" className="btn" type="button" ref={menuRef}>메인 메뉴</button></div>
      </div>
    </div>
  );
}
