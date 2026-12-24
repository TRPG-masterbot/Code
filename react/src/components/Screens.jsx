// 게임 전 화면 3개: 메인 메뉴, 캐릭터 선택, 전투 시험장 (기존 web/index.html 구조·클래스 그대로)
import { useEffect, useRef, useState } from "react";
import { portraitSrc, monsterSrc } from "../lib.js";

// 메인 메뉴. 배경은 물에 잠긴 종 영상 (같은 영상 두 개를 겹쳐 끝→처음이 녹아서 이어지게)
// active: 지금 보이는 화면인지, meta: 서버 정보(통합 버전이면 전투 시험장 숨김), soundOn: 소리 켜짐
// account: 로그인 상태 { enabled, name, saved_at } (로그인 기능이 없는 서버면 null)
export function Menu({ active, meta, soundOn, onGo, onHelp, onSound, onLoadGame, account, onContinue, onAccount, onLogout }) {
  const aRef = useRef(null), bRef = useRef(null);
  const [video, setVideo] = useState(false);   // 영상이 재생되기 시작하면 영상이 그림을 대신한다

  // 영상 반복: 앞 영상이 끝나기 FADE초 전에 뒤 영상을 처음부터 틀어 서서히 덮는다 (기존 index.html 스크립트 그대로)
  useEffect(() => {
    const FADE = 1.3;
    const A = aRef.current, B = bRef.current;
    [A, B].forEach(v => {
      v.muted = true; v.defaultMuted = true; v.volume = 0; v.playsInline = true; v.preload = "auto"; v.disablePictureInPicture = true;   // 소리 없음, loop는 쓰지 않는다
      v.setAttribute("muted", "");
    });
    let cur = A, z = 1;
    const timers = [];
    A.addEventListener("playing", () => setVideo(true), { once: true });
    A.classList.add("on"); A.play().catch(() => {});
    const loop = setInterval(() => {
      if (!cur.duration || cur.paused || cur.duration - cur.currentTime > FADE) return;
      const out = cur, inc = cur === A ? B : A; cur = inc;
      inc.currentTime = 0; inc.style.zIndex = ++z; inc.play().catch(() => {}); inc.classList.add("on");
      timers.push(setTimeout(() => { out.classList.remove("on"); out.pause(); }, FADE * 1000 + 200));   // 완전히 덮인 뒤에 치운다
    }, 100);
    return () => { clearInterval(loop); timers.forEach(clearTimeout); };
  }, []);

  const bae = !!(meta && meta.bae);   // 통합 노트북 서버: 전투 시험장은 숨긴다
  const cloud = !!(account && account.name && account.saved_at);   // 서버에 저장된 게임이 있으면 이어하기가 그걸 연다
  return (
    <section id="screen-menu" className={"screen menu-water" + (video ? " has-video" : "") + (active ? " active" : "")}>
      {/* 메뉴 배경 그림(우물 바닥의 종) + 움직임 층들. 장식 전용 */}
      <div className="menu-art" aria-hidden="true"><div className="art-stage">
        <div className="art-img"></div>
        <video className="art-video" src="assets/bg/menu_water.mp4" poster="assets/bg/menu_water.webp" aria-hidden="true" ref={aRef}></video>
        <video className="art-video" src="assets/bg/menu_water.mp4" poster="assets/bg/menu_water.webp" aria-hidden="true" ref={bRef}></video>
        <div className="art-water"></div><div className="art-fog"></div><div className="art-rays r1"></div><div className="art-rays r2"></div>
        <div className="art-glow"></div><div className="art-ripples"><i></i><i></i><i></i></div><div className="art-sheen"></div><div className="art-dust d1"></div><div className="art-dust d2"></div>
      </div><div className="art-shade"></div></div>
      <div className="menu-wrap">
        <img className="menu-bell" src="assets/icons/bell.svg" alt="" />
        <h1 className="title">잠긴 종</h1>
        <p className="subtitle">우물 아래 잠긴 종, 누군가 아직 종을 울리고 있다</p>
        <nav className="menu-buttons">
          <button className="btn primary" onClick={() => onGo("charselect")}>새 게임</button>
          {cloud
            ? <button className="btn" id="btn-continue" onClick={onContinue}>이어하기 <small>{account.name}님의 서버 저장</small></button>
            : <button className="btn" id="btn-continue" disabled={!meta?.save_available} onClick={onLoadGame}>이어하기 <small>저장 파일 열기</small></button>}
          {cloud && <button className="btn ghost" onClick={onLoadGame}>저장 파일 열기</button>}
          <button className={"btn" + (bae ? " hidden" : "")} onClick={() => onGo("arena")}>전투 시험장 <small>W6 전투 엔진</small></button>
          <button className="btn ghost" onClick={e => onHelp(e.currentTarget)}>처음이라면 · 게임 도움말</button>
          <button className="btn ghost" id="btn-sound-menu" onClick={onSound}>{soundOn ? "소리 끄기" : "소리 켜기"}</button>
        </nav>
        {account?.enabled && (account.name
          ? <div className="acct-row">{account.name}님 <button className="btn ghost small" onClick={onLogout}>로그아웃</button></div>
          : <div className="acct-row"><button className="btn ghost small" onClick={e => onAccount(e.currentTarget)}>로그인 · 가입 <small>서버에 저장하고 이어하기</small></button></div>)}
        <p className="menu-note" id="menu-note">{bae ? "SRD 5.2 기반 1인 텍스트 어드벤처 · 통합 버전 (게임 진행·입력·출력 연결)" : "SRD 5.2 기반 1인 텍스트 어드벤처"}</p>
      </div>
    </section>
  );
}

// 캐릭터 카드 한 장 (초상, 이름, HP·AC, 능력치, 기술·무기·주문)
function CharCard({ c, selected, onPick }) {
  return (
    <button className={"char-card" + (selected ? " selected" : "")} onClick={onPick}>
      <div className="portrait"><img src={portraitSrc(c.id)} alt="" /></div>
      <h3>{c.name}</h3><div className="cls">{c.cls_ko} · {c.species} · {c.background}</div>
      <div className="mini"><span>HP <b>{c.hp}</b></span><span>AC <b>{c.ac}</b></span>{c.darkvision ? <span>암시야 <b>{c.darkvision}ft</b></span> : null}</div>
      <div className="abil">{c.abilities.map(a => <div key={a.ko}>{a.ko}<b>{a.score}</b>{a.mod >= 0 ? "+" : ""}{a.mod}</div>)}</div>
      <div className="line">기술: {c.skills.join(", ")}</div>
      <div className="line">무기: {c.weapons.join(", ")}{c.spells.length ? <><br />주문: {c.spells.join(", ")}</> : null}</div>
    </button>
  );
}

// 캐릭터 선택 화면. pick: 고른 캐릭터 id, seed: 주사위 시드 입력값
export function CharSelect({ active, meta, pick, seed, onPick, onSeed, onStart, onGo }) {
  return (
    <section id="screen-charselect" className={"screen" + (active ? " active" : "")}>
      <header className="screen-head"><button className="btn ghost small" onClick={() => onGo("menu")}>← 메뉴</button><h2>모험가를 고르세요</h2><span></span></header>
      <div id="char-list" className="char-list">
        {(meta ? meta.characters : []).map(c => <CharCard key={c.id} c={c} selected={pick === c.id} onPick={() => onPick(c.id)} />)}
      </div>
      <div className="charselect-foot">
        <label className="seed">주사위 시드 <input id="seed-input" type="number" placeholder="무작위" value={seed} onChange={e => onSeed(e.target.value)} /></label>
        <button className="btn primary" id="btn-start" disabled={!pick} onClick={onStart}>이 모험가로 시작</button>
      </div>
    </section>
  );
}

// 전투 시험장 (통합 버전 서버에서는 메뉴에서 숨겨진다). enc: 고른 조우, hero: 고른 캐릭터, potions: 시작 물약 수
export function Arena({ active, meta, enc, hero, potions, onEnc, onHero, onPotions, onStart, onGo }) {
  return (
    <section id="screen-arena" className={"screen" + (active ? " active" : "")}>
      <header className="screen-head"><button className="btn ghost small" onClick={() => onGo("menu")}>← 메뉴</button><h2>전투 시험장</h2><span className="tag">장면 연결 전 W6 조우 시험</span></header>
      <div className="arena-body">
        <div><h3>조우</h3><div id="enc-list" className="enc-list">
          {(meta ? meta.encounters : []).map(e => (
            <button key={e.id} className={"enc" + (enc === e.id ? " selected" : "")} onClick={() => onEnc(e.id)}>
              <img src={monsterSrc(e.monsters[0].kind)} alt="" /><div><div className="t">{e.name}</div>
              <div className="s">장면 {e.scene} · {e.level}레벨 · {e.monsters.map(m => `${m.name}×${m.count}`).join(", ")}</div></div>
            </button>
          ))}
        </div></div>
        <div><h3>모험가</h3><div id="arena-chars" className="arena-chars">
          {(meta ? meta.characters : []).map(c => (
            <button key={c.id} className={hero === c.id ? "selected" : ""} onClick={() => onHero(c.id)}>
              <img src={portraitSrc(c.id)} alt="" />{c.name} <small className="muted">{c.cls_ko}</small>
            </button>
          ))}
        </div>
          <label className="seed">시작 물약 <input id="arena-potions" type="number" min="0" max="5" value={potions} onChange={e => onPotions(e.target.value)} /></label>
          <p className="hint">레벨은 원본 장면 레벨에 맞춰 자동으로 올라갑니다.</p>
          <button className="btn primary" id="btn-arena-start" disabled={!enc} onClick={onStart}>전투 시작</button></div>
      </div>
    </section>
  );
}
