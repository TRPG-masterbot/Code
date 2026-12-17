// 게임 본 화면: 위 막대, 장소 그림, 전투 패널, 기록창, 대화 창, 선택지·입력, 오른쪽 상태창 (기존 web/index.html 구조·클래스 그대로)
// 여기는 받은 값을 그리기만 한다. 서버 호출·흐름은 App.jsx가 한다
import { Fragment, useEffect, useRef, useState } from "react";
import { CHOICE_KEYS, GROUP_LABEL, portraitSrc, monsterSrc, choiceHelp, friendlyLabel, monsterHealth } from "../lib.js";
import MiniMap from "./MiniMap.jsx";
import "./choices.css";
import "./dev.css";
import "./clues.css";

// 기다리는 동안 "GM이 장면을 쓰는 중… N초" (1초마다 갱신)
export function Thinking({ t0 }) {
  const [, setTick] = useState(0);
  useEffect(() => { const timer = setInterval(() => setTick(n => n + 1), 1000); return () => clearInterval(timer); }, []);
  return <i>GM이 장면을 쓰는 중… {Math.floor((Date.now() - t0) / 1000)}초</i>;
}

// **굵게**와 줄바꿈만 풀어 준다 (팀 서술 문장 표시용)
export function Rich({ text }) {
  return String(text).split("\n").map((line, i) => (
    <Fragment key={i}>{i > 0 ? <br /> : null}{line.split(/\*\*(.+?)\*\*/g).map((part, j) => j % 2 ? <b key={j}>{part}</b> : part)}</Fragment>
  ));
}

// 몬스터 체력 막대
function EnemyHp({ m }) {
  const health = monsterHealth(m);
  if (!health) return <div className="enemy-hp-unknown">체력 정보 없음</div>;
  return (
    <div className="enemy-hp" role="progressbar" aria-label={`${m.name} 체력`} aria-valuemin="0" aria-valuemax={health.maximum} aria-valuenow={health.current} aria-valuetext={`체력 ${health.current} / ${health.maximum}`}>
      <div className="enemy-hp-fill" style={{ width: `${health.percent}%` }}></div><span>HP {health.current} / {health.maximum}</span>
    </div>
  );
}

// 전투 패널 (전투 중일 때만)
function Combat({ cb }) {
  if (!cb) return <div id="combat-panel" className="combat-panel hidden"><div className="combat-head"><span className="combat-title" id="combat-title"></span><span id="combat-round"></span></div><div id="enemy-row" className="enemy-row"></div><div id="turn-order" className="turn-order"></div></div>;
  return (
    <div id="combat-panel" className="combat-panel">
      <div className="combat-head"><span className="combat-title" id="combat-title">⚔ {cb.name}</span><span id="combat-round">{cb.round}라운드</span></div>
      <div id="enemy-row" className="enemy-row">
        {cb.enemies.map(m => (
          <div key={m.id} className={"enemy " + (m.out ? "out" : "")} data-id={m.id}>
            <img src={monsterSrc(m.kind)} alt="" /><div className="n">{m.name}</div>
            <EnemyHp m={m} />
            <div className={"w " + (m.bloodied && !m.out ? "bloodied" : "")}>{m.wound} · AC {m.ac}</div>
            <div className="c">{m.conditions.join(", ")}</div>
          </div>
        ))}
      </div>
      <div id="turn-order" className="turn-order">순서: {cb.order.map((n, i) => <Fragment key={i}>{i > 0 ? " → " : ""}{i === cb.turn_index ? <b>{n}</b> : n}</Fragment>)}</div>
    </div>
  );
}

// 선택지. 전투 중에는 행동·보너스 행동 묶음 제목을 두고, 그 밖에는 제목 없이 한 줄로 이어 붙인다
// groups: [[구역, [선택지…]], …] (화면 순서), 키는 보이는 순서대로 1~9 다음 a~z (CHOICE_KEYS)
// 이동 선택지는 한 줄 아래로 내려 다른 행동과 나눈다 (전투 중에는 묶음 제목이 이미 나눈다)
// 구입 선택지(shop)는 맨 뒤의 따로 된 '판매 목록' 칸에 모으고 접을 수 있다 (GROUP_ORDER에서 shop이 마지막이라 키 순서도 같다)
function Choices({ groups, combat, onChoose }) {
  const [shopOpen, setShopOpen] = useState(true);
  let n = 0;
  // 선택지 버튼 하나. 키는 화면 순서대로 붙는다
  const button = (g, c) => {
    const k = CHOICE_KEYS[n++];
    const help = choiceHelp(c);
    return (
      <button key={g + n} className={"choice " + g} title={help || undefined} onClick={() => onChoose(c)}>
        {k ? <span className="k">{k}</span> : null}
        <span>{friendlyLabel(c.label)}{c.check ? <span className="chk">{c.check}</span> : null}{help ? <span className="choice-explain">{help}</span> : null}</span>
      </button>
    );
  };
  const main = groups.filter(([g]) => g !== "shop");
  const shop = groups.find(([g]) => g === "shop");
  return (
    <div id="choices" className={"choices" + (combat ? "" : " flat")}>
      {main.map(([g, list], i) => [
        combat ? <div key={g + "-label"} className="choice-group-label">{GROUP_LABEL[g]}</div> : null,
        !combat && g === "move" && i > 0 ? <div key="move-break" className="choice-break" /> : null,
        ...list.map(c => button(g, c)),
      ])}
      {shop ? (
        <div key="shop-box" className="shop-box">
          <button className="shop-head" onClick={() => setShopOpen(open => !open)}>
            <span>판매 목록 <span className="muted">({shop[1].length})</span></span><span className="muted">{shopOpen ? "접기 ▴" : "펼치기 ▾"}</span>
          </button>
          {shopOpen ? <div className="shop-list">{shop[1].map(c => button("shop", c))}</div> : null}
        </div>
      ) : null}
    </div>
  );
}

// 상태창 탭 4개 내용
function Stats({ s }) {
  const hero = s.hero;
  return (
    <>
      <div className="abil">{hero.abilities.map(a => <div key={a.ko}>{a.ko}<b>{a.score}</b>{a.mod >= 0 ? "+" : ""}{a.mod}</div>)}</div>
      <h4>상태 이상</h4><div className="chips">{hero.conditions.length ? hero.conditions.map(c => <span key={c} className="chip">{c}</span>) : <span className="muted">없음</span>}{hero.inspiration ? <span className="chip good">영웅적 영감</span> : null}</div>
      {hero.death_saves ? <><h4>죽음 구원</h4>성공 {hero.death_saves.success} / 실패 {hero.death_saves.fail}</> : null}
      <h4>체력 주사위</h4>{hero.hd}
      <h4>직업 자원</h4>{hero.resources.length ? hero.resources.map((text, i) => <Fragment key={i}>{i > 0 ? <br /> : null}{friendlyLabel(text)}</Fragment>) : <span className="muted">없음</span>}
      {hero.resources.some(text => /second wind|second_wind|세컨드 윈드|재기의 바람|숨 고르기/i.test(text)) ? <p className="resource-help">숨 고르기는 10면 주사위 1개 + 전사 레벨만큼 체력을 회복합니다. 자세한 사용법은 게임 도움말에서 확인하세요.</p> : null}
    </>
  );
}
function Items({ s }) {
  return (
    <>
      <h4>소지금</h4>{s.gold}<h4>소지품</h4>
      {s.inventory.length ? s.inventory.map((i, k) => <div key={k} className="item-row"><span>{i.name}{i.quest ? <> <span className="q">중요</span></> : null}</span><span>×{i.count}</span></div>) : <span className="muted">아직 아무것도 없다.</span>}
    </>
  );
}
function Clues({ s }) {
  const groups = { clue: "단서", rumor: "소문", npc: "만난 인물" };
  return Object.entries(groups).map(([k, name]) => {
    const list = s.clues.filter(c => c.kind === k);
    return [
      <h4 key={k}>{name} ({list.length})</h4>,
      list.length ? list.map((c, i) => <div key={k + i} className={"clue" + (c.ending ? " ending" : "")}><div className="h"><span>{c.ending ? <span className="end-tag">결말 단서</span> : null}{c.label}</span><span>{c.room}</span></div><p>{c.text}</p></div>) : <span key={k + "-"} className="muted">-</span>,
    ];
  });
}
function Progress({ s }) {
  return (
    <>
      <h4>현재</h4>장면 {s.scene} · {s.scene_title}{s.scene_status === "skeleton" ? <> <span className="muted">(골격만 구현)</span></> : null}<br />{s.room_name}
      <h4>진행 상황</h4>{s.progress.length ? <ul className="progress-list">{s.progress.map((p, i) => <li key={i}>{p}</li>)}</ul> : <span className="muted">아직 없음</span>}
      <h4>가 본 곳 ({s.visited.length})</h4>{s.visited.join(" · ")}
      <h4>체크포인트</h4>{s.checkpoint}
    </>
  );
}

// 위 막대의 복사 버튼: 서버에서 글을 받아 클립보드에 넣는다. 막히면 .txt 파일로 내려받는다
function CopyButton({ id, title, label, url, fileName, unit, sid }) {
  const [text, setText] = useState(null);       // 잠깐 바뀌는 글 (1.8초 뒤 원래대로)
  const timer = useRef(null);
  function flashText(value) { clearTimeout(timer.current); setText(value); timer.current = setTimeout(() => setText(null), 1800); }
  async function copy() {
    if (!sid) { flashText("게임 시작 전"); return; }
    try {
      const r = await fetch(url + "?sid=" + encodeURIComponent(sid)).then(async x => { const j = await x.json(); if (!x.ok) throw new Error(j.error || x.statusText); return j; });
      if (!r.text) { flashText("복사할 내용 없음"); return; }
      try { await navigator.clipboard.writeText(r.text); flashText("복사됨 (" + r.count + unit + ")"); }
      catch (e) {
        const a = document.createElement("a");
        a.href = URL.createObjectURL(new Blob([r.text], { type: "text/plain;charset=utf-8" }));
        a.download = fileName; document.body.appendChild(a); a.click(); a.remove();
        flashText("파일로 저장됨");
      }
    } catch (e) { flashText("실패: " + e.message); }
  }
  return <button className="btn ghost small" id={id} title={title} onClick={copy}>{text ?? label}</button>;
}

// 게임 화면 전체. v: App이 넘겨주는 표시용 값 묶음, on: 버튼 동작 묶음
export default function Game({ v, on, screenRef }) {
  const s = v.data;
  const logRef = useRef(null);

  // 기록창 맨 아래로 (새 글이 붙을 때만 App이 scroll 값을 올린다)
  useEffect(() => {
    const l = logRef.current;
    requestAnimationFrame(() => { l.scrollTop = l.scrollHeight; });
  }, [v.scroll]);

  const hero = s ? s.hero : null;
  const hpWidth = hero ? `${Math.max(0, Math.min(100, hero.hp / Math.max(1, hero.max_hp) * 100))}%` : undefined;
  const retry = s && Number.isInteger(s.retry_turn_id) && s.retry_turn_id > 0;
  const talk = v.talk;
  const showSuggest = !!(talk && Array.isArray(talk.people) && talk.suggestions && talk.suggestions.length);

  return (
    <section id="screen-game" className={"screen" + (v.active ? " active" : "") + (v.dev ? " dev-on" : "")} ref={screenRef}>
      {/* 개발자 모드 표시: 화면 테두리 + 맨 위 띠 (켜져 있는 걸 놓치지 않게) */}
      {v.dev ? <div className="dev-banner">개발자 모드 · HP 안 줄어듦 · 판정·공격 항상 성공</div> : null}
      <header className="topbar">
        <div className="loc">
          <div className="scene-name" id="scene-name">{s ? (s.combat ? `전투 · ${s.combat.name}` : `장면 ${s.scene} · ${s.scene_title}`) : ""}</div>
          <div className="room-name" id="room-name">{s ? s.room_name : ""}</div>
        </div>
        <div className="meta"><span id="clock">{s ? `경과 ${Math.floor(s.minutes / 60)}시간 ${s.minutes % 60}분` : ""}</span><span id="checkpoint">{s ? `체크포인트: ${s.checkpoint}` : ""}</span></div>
        <div className="top-actions">
          <button className="btn ghost small" onClick={e => on.help(e.currentTarget)}>게임 도움말</button>
          <button className="btn ghost small" id="btn-bg" title="뒷배경 그림 켜기/끄기 (글이 읽기 어려울 때)" onClick={on.toggleBg}>배경: {v.noBg ? "꺼짐" : "켜짐"}</button>
          <CopyButton id="btn-copy" title="지금까지의 대화를 글로 복사 (문제를 팀에 전달할 때)" label="대화 복사" url="/api/transcript" fileName="대화기록.txt" unit="개" sid={v.sid} />
          <CopyButton id="btn-diag" title="대화와 턴별 진단(시간·근거 카드·검사 결과)을 함께 복사 (문제를 BAE에 전달할 때)" label="진단 복사" url="/api/diagnostics" fileName="진단기록.txt" unit="턴" sid={v.sid} />
          <button className="btn ghost small" id="btn-dev" title="근거 카드·서술 시간 등 개발용 정보 표시 + 엔딩 시험용(HP 안 줄어듦, 판정·공격 항상 성공, 모든 선택지)" onClick={on.toggleDev}>개발자 보기: {v.dev ? "켜짐" : "꺼짐"}</button>
          <button className={"icon-btn" + (v.soundOn ? "" : " off")} id="btn-sound" title="소리" onClick={on.toggleSound}><img src="assets/icons/sound.svg" alt="소리" /></button>
          <button className="icon-btn" id="btn-panel" title="상태창" onClick={on.togglePanel}><img src="assets/icons/sheet.svg" alt="상태창" /></button>
          <button className="icon-btn" id="btn-menu" title="메뉴" onClick={on.menu}><img src="assets/icons/menu.svg" alt="메뉴" /></button>
        </div>
      </header>

      <main className="game-main">
        <div className="center">
          {/* 텍스트 박스 위에 고정된 장소 그림 칸. 장소가 바뀔 때만 그림이 바뀌며 swap 연출이 다시 돈다 (key로 새로 그림) */}
          <div key={v.place.name} id="place-view" className={"place-view" + (v.place.name ? " swap" : "")} aria-live="polite"
            style={v.place.name ? { backgroundImage: `url(${v.place.url})` } : undefined}>
            <span className="pv-name" id="pv-name">{v.place.label}</span>
          </div>
          <Combat cb={s ? s.combat : null} />
          <div id="log" className="log" aria-live="polite" ref={logRef}>
            {v.entries.map(e => (
              <div key={e.id} className="entry">{e.items.map(it => <div key={it.k} className={it.cls}>{it.node}</div>)}</div>
            ))}
          </div>
          <div id="dialogue" className={"dialogue" + (v.dialogue ? "" : " hidden")}>
            <img id="dlg-portrait" alt="" src={v.dialogue ? portraitSrc(v.dialogue.who) : undefined} />
            <div><div className="dlg-name" id="dlg-name">{v.dialogue ? v.dialogue.name : ""}</div><div className="dlg-text" id="dlg-text">{v.dialogue ? v.dialogue.text : ""}</div></div>
            <button className="dlg-close" id="dlg-close" title="닫기" onClick={on.hideDialogue}>×</button>
          </div>
          <div id="response-retry" className={"response-retry" + (retry ? "" : " hidden")} role="status">
            <span>질문은 남아 있습니다. 게임 행동을 반복하지 않고 답변만 다시 받습니다.</span>
            <button className="btn small" id="btn-retry" type="button" disabled={v.busy} onClick={() => on.retry(retry ? s.retry_turn_id : null)}>답변 다시 받기</button>
          </div>
          <div className="action-area">
            <Choices groups={v.groups} combat={!!(s && s.combat)} onChoose={on.choose} />
            <div id="talk-bar" className="chip-row hidden"></div>
            <div id="suggest" className={"chip-row" + (showSuggest ? "" : " hidden")}>
              {showSuggest ? <><span className="muted">추천</span>{talk.suggestions.map((x, i) => <button key={i} className={"chip-btn sug " + x.kind} onClick={() => on.suggest(x)}>{x.label}</button>)}</> : null}
            </div>
            <form id="free-form" className={"free-form" + (s && s.combat ? " hidden" : "")} autoComplete="off" onSubmit={on.free}>
              <input id="free-input" placeholder={v.placeholder} value={v.freeText} onChange={e => on.freeText(e.target.value)} />
              <button className="btn small" type="submit">행동</button>
            </form>
          </div>
        </div>

        <aside id="sheet" className={"sheet" + (v.sheetOpen ? " open" : "")}>
          <div className="hero-card">
            <img id="hero-portrait" alt="" src={hero ? portraitSrc(hero.id) : undefined} />
            <div className="hero-id"><div className="hero-name" id="hero-name">{hero ? hero.name : ""}</div><div className="hero-class" id="hero-class">{hero ? `${hero.cls_ko} ${hero.level}레벨 · ${hero.species}` : ""}</div></div>
          </div>
          <div className="hpbar"><div className="hpfill" id="hp-fill" style={{ width: hpWidth }}></div><span id="hp-text">{hero ? `HP ${hero.hp} / ${hero.max_hp}` : ""}</span></div>
          <div className="quick">
            <div><b id="ac">{hero ? hero.ac : "-"}</b><span title="AC: 공격이 명중하려면 도달해야 할 방어 수치">방어도 (AC)</span></div>
            <div><b id="hd">{hero ? hero.hd.split(" ")[0] : "-"}</b><span title="짧은 휴식 때 사용해 체력을 회복하는 주사위">회복 주사위</span></div>
            <div><b id="gold">{s ? s.gold : "-"}</b><span>소지금</span></div>
          </div>
          <nav className="tabs">
            {[["stats", "능력"], ["items", "소지품"], ["clues", "단서"], ["progress", "진행"], ["map", "지도"]].map(([k, name]) => (
              <button key={k} className={"tab" + (v.tab === k ? " active" : "")} data-tab={k} onClick={() => on.tab(k)}>{name}</button>
            ))}
          </nav>
          <div className={"tab-body" + (v.tab === "stats" ? " active" : "")} id="tab-stats">{s ? <Stats s={s} /> : null}</div>
          <div className={"tab-body" + (v.tab === "items" ? " active" : "")} id="tab-items">{s ? <Items s={s} /> : null}</div>
          <div className={"tab-body" + (v.tab === "clues" ? " active" : "")} id="tab-clues">{s ? <Clues s={s} /> : null}</div>
          <div className={"tab-body" + (v.tab === "progress" ? " active" : "")} id="tab-progress">{s ? <Progress s={s} /> : null}</div>
          <div className={"tab-body" + (v.tab === "map" ? " active" : "")} id="tab-map"><MiniMap s={s} /></div>
        </aside>
      </main>
    </section>
  );
}
