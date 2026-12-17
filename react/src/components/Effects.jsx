// 화면 연출 3가지: 주사위, 챕터 전환, 결말. 게임 상태는 건드리지 않는 장식이다
// 타이밍·애니메이션은 기존 web/app.js 코드를 그대로 옮겼다 (CSS 애니메이션을 다시 시작시키려면 DOM을 직접 다뤄야 해서 ref로 처리)
import { useEffect, useImperativeHandle, useRef } from "react";
import { DICE_ROLL_MS, CHAPTER_MS, CHAPTER_BG, bgUrl } from "../lib.js";

const Sound = window.Sound;

// 주사위 연출. 숫자는 엔진이 굴린 값(ev.data)을 그대로 보여 준다 — 여기서 다시 굴리지 않는다
// 부모가 ref.current.show(ev)로 부른다
export function Dice({ ref }) {
  const boxRef = useRef(null), dieRef = useRef(null), numRef = useRef(null), textRef = useRef(null);
  const timers = useRef({});

  useImperativeHandle(ref, () => ({
    // 굴림 연출: 굴러가는 동안 숫자가 빠르게 바뀌다가, 멈추면서 진짜 결과와 소리가 나온다
    show(ev) {
      const d = ev.data, box = boxRef.current, die = dieRef.current, num = numRef.current, t = timers.current;
      const roll = d.roll ?? (d.rolls ? d.rolls[0] : "?");
      const ok = d.success ?? d.hit;
      const res = d.crit ? ["치명타!", "crit"] : ok ? [d.hit !== undefined ? "명중" : "성공", "ok"] : [d.hit !== undefined ? "빗나감" : "실패", "bad"];
      const target = d.dc != null ? `DC ${d.dc}` : d.ac != null ? `AC ${d.ac}` : "";
      const rolls = d.rolls && d.rolls.length > 1 ? ` <span class="muted">(${d.rolls.join(", ")} 중)</span>` : "";
      const mod = d.mod != null ? d.mod : (typeof roll === "number" && d.total != null ? d.total - roll : null);  // 표시만 (계산은 엔진 결과)
      const resultHtml = `<div class="res ${res[1]}">${res[0]}</div>d20 ${roll}${rolls}${mod != null ? ` ${mod >= 0 ? "+" : ""}${mod}` : ""} = <b>${d.total}</b> ${target ? "vs " + target : ""}`;

      clearTimeout(t.hide); clearTimeout(t.settle); clearInterval(t.spin);
      textRef.current.innerHTML = `<div class="res rolling-txt">굴리는 중…</div>`;
      box.classList.remove("hidden");
      die.classList.remove("settled", "crit", "bad"); die.classList.remove("rolling"); void die.offsetWidth; die.classList.add("rolling");
      Sound.sfx("dice");
      t.spin = setInterval(() => { num.textContent = 1 + Math.floor(Math.random() * 20); }, 70);
      t.settle = setTimeout(() => {
        clearInterval(t.spin); num.textContent = roll;
        die.classList.add("settled"); if (d.crit) die.classList.add("crit"); else if (!ok) die.classList.add("bad");
        textRef.current.innerHTML = resultHtml;
        Sound.sfx(d.crit ? "crit" : ok ? (d.hit !== undefined ? "hit" : "success") : (d.hit !== undefined ? "miss" : "fail"));
        t.hide = setTimeout(() => box.classList.add("hidden"), 2400);
      }, DICE_ROLL_MS);
    },
  }), []);

  return (
    <div id="dice" className="dice hidden" ref={boxRef}>
      <div className="die" ref={dieRef}><img src="assets/icons/d20.svg" alt="" /><span id="die-num" ref={numRef}></span></div>
      <div className="dice-text" id="dice-text" ref={textRef}></div>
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
