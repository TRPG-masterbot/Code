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

// 주사위 하나가 날아와 세 번 튕기며 구르다 멈추는 길 (Web Animations 키프레임)
// from·to = 화면 좌표, spin = 도는 각도. h = 공중 높이(0이면 바닥) → 클수록 크게·그림자 멀리
function path(from, to, spin, tilt) {
  const hops = [   // [시간 비율, 이동 비율, 높이]
    [0, 0, 1], [0.40, 0.70, 0], [0.58, 0.84, 0.35], [0.72, 0.93, 0], [0.82, 0.97, 0.12], [0.90, 0.995, 0], [1, 1, 0],
  ];
  return hops.map(([offset, go, h], i) => {
    const x = from.x + (to.x - from.x) * go, y = from.y + (to.y - from.y) * go;
    const r = tilt + spin * (1 - go);
    const rising = i + 1 < hops.length && hops[i + 1][2] > h;      // 다음 칸이 더 높으면 튀어 오르는 중
    return {
      offset,
      transform: `translate(${x}px, ${y}px) translate(-50%, -50%) rotate(${r}deg) scale(${1 + h * 0.9})`,
      filter: `drop-shadow(${h * 26}px ${10 + h * 38}px ${4 + h * 10}px rgba(0,0,0,.6))`,
      easing: rising ? "cubic-bezier(.2,.7,.4,1)" : "cubic-bezier(.6,0,.9,.5)",   // 올라갈 땐 느려지고, 떨어질 땐 빨라진다
    };
  });
}

// 던질 방향: 화면 밖 왼쪽·오른쪽·아래 중 한 곳에서 날아온다
function origin(w, h) {
  const side = Math.floor(Math.random() * 3);
  if (side === 0) return { x: -120, y: rand(h * 0.5, h + 60) };
  if (side === 1) return { x: w + 120, y: rand(h * 0.5, h + 60) };
  return { x: rand(w * 0.2, w * 0.8), y: h + 140 };
}

// 주사위 연출: 화면 밖에서 던져져 가운데쯤 흩어져 떨어지고, 데구르르 구르다 멈추며 결과 숫자가 나온다.
// 숫자는 엔진이 굴린 값(ev.data)을 그대로 보여 준다 — 여기서 다시 굴리지 않는다.
// 굴러가는 중 화면을 누르면 바로 멈추고 결과만 보인다. 부모는 ref.current.show(ev, quick)로 부르고, 멈춘 순간 끝나는 Promise를 받는다
// quick(전투 중) = 화면 밖에서 던지지 않고 바로 위에서 작게 떨어져 짧게 구르고, 화면도 어둡게 하지 않는다
export function Dice({ ref }) {
  const rootRef = useRef(null), stageRef = useRef(null), textRef = useRef(null);
  const run = useRef(null);   // 지금 굴리는 중인 연출 (건너뛰기용)

  // 굴리는 중이면 바로 멈춘다 (화면 클릭)
  function skip() {
    const r = run.current;
    if (r && !r.done) r.anims.forEach(a => a.finish());
  }

  useImperativeHandle(ref, () => ({
    // 굴림 연출 시작. 멈춰서 결과가 보이는 순간 끝나는 Promise를 돌려준다
    show(ev, quick = false) {
      const d = ev.data, root = rootRef.current, stage = stageRef.current, text = textRef.current;
      const roll = d.roll ?? (d.rolls ? d.rolls[0] : "?");
      const ok = d.success ?? d.hit;
      const res = d.crit ? ["치명타!", "crit"] : ok ? [d.hit !== undefined ? "명중" : "성공", "ok"] : [d.hit !== undefined ? "빗나감" : "실패", "bad"];
      const target = d.dc != null ? `DC ${d.dc}` : d.ac != null ? `AC ${d.ac}` : "";
      const rolls = d.rolls && d.rolls.length > 1 ? ` <span class="muted">(${d.rolls.join(", ")} 중)</span>` : "";
      const mod = d.mod != null ? d.mod : (typeof roll === "number" && d.total != null ? d.total - roll : null);  // 표시만 (계산은 엔진 결과)
      const resultHtml = `<div class="res ${res[1]}">${res[0]}</div>d20 ${roll}${rolls}${mod != null ? ` ${mod >= 0 ? "+" : ""}${mod}` : ""} = <b>${d.total}</b> ${target ? "vs " + target : ""}`;

      // 이전 연출이 남아 있으면 정리
      const prev = run.current;
      if (prev) { prev.anims.forEach(a => a.cancel()); clearTimeout(prev.tick); clearTimeout(prev.hide); clearTimeout(prev.gone); document.removeEventListener("pointerdown", prev.away, true); if (!prev.done) { prev.done = true; prev.finish(); } prev.left(); }

      // 굴릴 주사위: 이점·불리점이면 2개 (쓰인 값 하나만 밝게), 아니면 1개
      const faces = d.rolls && d.rolls.length > 1 ? d.rolls : [roll];
      const used = faces.indexOf(roll);
      const w = window.innerWidth, h = window.innerHeight;
      const from = origin(w, h);
      const center = { x: w / 2, y: h * 0.42 };
      const spread = quick ? 80 : 120;   // 주사위 2개일 때 사이 간격
      stage.innerHTML = "";
      const dice = faces.map((face, i) => {
        const die = document.createElement("div");
        die.className = "dt-die";
        die.innerHTML = `<img src="assets/icons/d20.svg" alt="" /><span></span>`;
        stage.append(die);
        const to = { x: center.x + (i - (faces.length - 1) / 2) * spread + rand(-24, 24), y: center.y + rand(-26, 26) };
        const start = quick ? { x: to.x + rand(-70, 70), y: to.y - rand(110, 150) }   // 바로 위에서 떨어진다
          : { x: from.x + rand(-40, 40), y: from.y + rand(-40, 40) };
        return { die, num: die.querySelector("span"), face, to, start };
      });

      text.innerHTML = `<div class="res rolling-txt">굴리는 중… <small>(화면을 누르면 건너뜀)</small></div>`;
      text.classList.remove("show");
      root.classList.remove("hidden", "out", "settled");
      root.classList.toggle("fight", quick);   // 클래스 이름 quick은 style.css(.quick div)와 겹쳐서 안 씀
      root.classList.add("rolling");
      Sound.sfx("dice");

      // 컴퓨터의 "애니메이션 줄이기" 설정이 켜져 있으면 날아오지 않고 제자리에서 숫자만 잠깐 돌다 멈춘다
      const still = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      const ms = still ? 600 : quick ? QUICK_MS : DICE_ROLL_MS;
      const anims = dice.map(x => {
        if (still) {
          const rest = { transform: `translate(${x.to.x}px, ${x.to.y}px) translate(-50%, -50%)`, filter: "drop-shadow(0 10px 4px rgba(0,0,0,.6))" };
          return x.die.animate([rest, rest], { duration: ms, fill: "forwards" });
        }
        const spin = (quick ? rand(360, 540) : rand(720, 1260)) * (Math.random() < 0.5 ? -1 : 1);
        return x.die.animate(path(x.start, x.to, spin, rand(-14, 14)), { duration: ms, fill: "forwards" });
      });

      let finish;
      const done = new Promise(resolve => { finish = resolve; });
      const r = { anims, done: false, finish, tick: null, hide: null, gone: null, away: null, left: null };
      r.leftP = new Promise(resolve => { r.left = resolve; });   // 결과까지 사라진 순간
      run.current = r;

      // 굴러가는 동안 숫자가 바뀐다. 멈출 때가 가까울수록 천천히
      const t0 = performance.now();
      const flicker = () => {
        if (r.done) return;
        dice.forEach(x => { x.num.textContent = 1 + Math.floor(Math.random() * 20); });
        const p = Math.min(1, (performance.now() - t0) / Math.max(1, ms));
        r.tick = setTimeout(flicker, 55 + 220 * p * p);
      };
      flicker();

      // 멈춘 순간 (끝까지 굴렀거나 건너뛰었을 때): 진짜 숫자 "딱", 결과와 소리
      const settle = () => {
        if (r.done || run.current !== r) return;
        r.done = true; clearTimeout(r.tick);
        dice.forEach((x, i) => {
          x.num.textContent = x.face;
          x.die.classList.add("dt-pop");
          if (faces.length > 1 && i !== used) x.die.classList.add("dt-drop");
          else if (d.crit) x.die.classList.add("dt-crit");
          else if (!ok) x.die.classList.add("dt-bad");
        });
        root.classList.remove("rolling"); root.classList.add("settled");
        text.innerHTML = resultHtml; text.classList.add("show");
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
      Promise.all(anims.map(a => a.finished)).then(settle, () => {});
      return done;
    },
    // 결과 글까지 사라질 때 끝나는 Promise (챕터 화면이 결과를 덮지 않게 기다릴 때)
    gone() {
      return run.current ? run.current.leftP : Promise.resolve();
    },
  }), []);

  return (
    <div id="dice" className="dice-throw hidden" ref={rootRef} onClick={skip} aria-live="polite">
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
