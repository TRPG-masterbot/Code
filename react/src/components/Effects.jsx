// 화면 연출: 챕터 전환, 결말 (주사위는 Dice.jsx). 게임 상태는 건드리지 않는 장식이다
// 챕터·결말 타이밍은 기존 web/app.js 코드를 그대로 옮겼다 (CSS 애니메이션을 다시 시작시키려면 DOM을 직접 다뤄야 해서 ref로 처리)
import { useEffect, useImperativeHandle, useRef } from "react";
import { CHAPTER_MS, CHAPTER_BG, bgUrl } from "../lib.js";

const Sound = window.Sound;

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
