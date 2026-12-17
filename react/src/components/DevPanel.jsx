// 개발자 도구 (톱니바퀴): 개발자 모드, 대화·진단 복사, 주사위 그림 미리보기, 챕터 이동, 시험 전투, 엔딩·단서, NPC와 바로 대화, 체크포인트 저장·되돌리기
// 게임 상태를 바꾸는 조작(대화·저장·되돌리기)은 서버가 개발자 모드일 때만 받는다. 주사위 미리보기는 그림만 띄운다
import { useImperativeHandle, useRef, useState } from "react";
import { api } from "../lib.js";

// 주사위 미리보기용 가짜 판정 결과 (엔진을 거치지 않음, 게임 상태 그대로). text는 판정 틀 제목에 쓰인다
// quick: 전투 중처럼 누르지 않고 바로 짧게 굴림
const DICE = [
  ["성공", "브란의 근력(운동) 판정", { roll: 15, mod: 3, total: 18, dc: 15, success: true }],
  ["실패", "브란의 지혜(통찰) 판정", { roll: 6, mod: 0, total: 6, dc: 15, success: false }],
  ["이점 성공", "브란의 민첩(은신) 판정", { roll: 17, rolls: [17, 4], mod: 2, total: 19, dc: 15, success: true }],
  ["불리점 실패", "브란의 매력(설득) 판정", { roll: 5, rolls: [14, 5], mod: 1, total: 6, dc: 15, success: false }],
  // 대성공·대실패: 능력 판정에는 규칙상 없다 (20도 DC 미만이면 실패) → 판정은 20·1이 나온 모양만 본다
  ["대성공 (판정 20)", "브란의 근력(운동) 판정", { roll: 20, mod: 3, total: 23, dc: 15, success: true }],
  ["대실패 (판정 1)", "브란의 근력(운동) 판정", { roll: 1, mod: 3, total: 4, dc: 15, success: false }],
  ["치명타", "브란의 롱소드 공격", { roll: 20, mod: 5, total: 25, ac: 13, hit: true, crit: true }, true],
  ["대실패 (공격 1)", "브란의 롱소드 공격", { roll: 1, mod: 5, total: 6, ac: 13, hit: false }, true],   // 공격의 1은 무조건 빗나감
  ["명중", "브란의 롱소드 공격", { roll: 12, mod: 5, total: 17, ac: 13, hit: true }, true],
  ["빗나감", "브란의 롱소드 공격", { roll: 3, mod: 5, total: 8, ac: 13, hit: false }, true],
];

// 대화·진단 복사 버튼. 클립보드가 막히면 파일로 내려받는다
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

// 패널 본체. 부모가 ref.current.open(누른 버튼)으로 연다
// 모달(showModal)이 아닌 보통 창(show) + 뒤 가림막: 주사위 연출(z-index 30)이 패널(25) 위에서 굴러가게 하려고
// v: { sid, dev, story, combat }, on: { toggleDev, dice(데이터), battle(몬스터, 마릿수), engine(win|heal), grant(조건), go(방), chapter(번호), talk(이름), save(이름), restore(id) } — on 함수는 서버 응답을 그린 뒤 끝난다
export default function DevPanel({ ref, v, on }) {
  const dialog = useRef(null), opener = useRef(null);
  const [info, setInfo] = useState(null);       // { checkpoints, npcs } 또는 { error }
  const [label, setLabel] = useState("");
  const [shown, setShown] = useState(false);    // 열림 (뒤 가림막 표시용)
  const [monster, setMonster] = useState("");   // 시험 전투: 고른 몬스터 id (비어 있으면 목록 첫 번째)
  const [count, setCount] = useState(1);

  // 체크포인트·NPC 목록 다시 받기 (개발자 모드가 꺼져 있으면 서버가 거절 → 안내만)
  async function reload() {
    if (!v.sid || !v.story) { setInfo({ error: "이야기 모드 게임에서만 씁니다." }); return; }
    try {
      const [base, ends] = await Promise.all([api("/api/dev/info", { sid: v.sid }), api("/api/dev/endings", { sid: v.sid })]);
      setInfo({ ...base, ...ends });
    }
    catch (err) { setInfo({ error: err.message }); }
  }

  useImperativeHandle(ref, () => ({
    open(button) {
      opener.current = button; reload();
      if (!dialog.current.open) { dialog.current.show(); setShown(true); }
      dialog.current.querySelector("button").focus();
    },
    get isOpen() { return !!(dialog.current && dialog.current.open); },
  }));

  // 닫은 뒤 실행 (주사위·대화 연출이 패널에 가리지 않게)
  function close() { if (dialog.current.open) dialog.current.close(); }
  function closed() { setShown(false); if (opener.current && opener.current.isConnected) opener.current.focus(); }
  // Esc로 닫기 (보통 창은 브라우저가 Esc를 처리하지 않는다). 다른 키는 게임 단축키로 번지지 않게 막는다
  function keys(e) { e.stopPropagation(); if (e.key === "Escape") close(); }
  async function after(fn) { close(); await fn(); }

  // 개발자 모드 켜기/끄기 후 목록 갱신
  async function toggle() { await on.toggleDev(); reload(); }

  // 엔딩 조건 획득 후 목록 갱신 (패널은 열어 둔다)
  async function grant(key) { await on.grant(key); reload(); }

  // 엔딩 조건 키 → 사람이 읽는 이름 (단서 카드 첫 줄 > 그 조건을 세우는 행동 > 키)
  function nameOf(key) {
    const c = (info.conditions || []).find(x => x.key === key);
    if (!c) return key;
    return (c.cards[0] && c.cards[0].title) || c.actions[0] || c.name;
  }

  // 지금 저장 후 목록 갱신 (패널은 열어 둔다)
  async function save() { await on.save(label.trim()); setLabel(""); reload(); }

  const ready = info && !info.error;
  return (
    <>
    {shown ? <div className="dev-backdrop" onClick={close}></div> : null}
    <dialog id="dev-dialog" className="help-dialog dev-panel" aria-labelledby="dev-title" ref={dialog} onClose={closed} onKeyDown={keys}>
      <div className="help-head"><h2 id="dev-title">개발자 도구</h2><button className="btn ghost small" type="button" onClick={close}>닫기</button></div>

      <section>
        <h3>모드</h3>
        <div className="dev-row">
          <button className={"btn small" + (v.dev ? " primary" : " ghost")} id="btn-dev" onClick={toggle}>개발자 모드: {v.dev ? "켜짐" : "꺼짐"}</button>
          <span className="dev-note">켜면 근거 카드·서술 시간 표시, HP 안 줄어듦, 판정·공격 항상 성공, 모든 선택지</span>
        </div>
      </section>

      <section>
        <h3>기록 복사</h3>
        <div className="dev-row">
          <CopyButton id="btn-copy" title="지금까지의 대화를 글로 복사 (문제를 팀에 전달할 때)" label="대화 복사" url="/api/transcript" fileName="대화기록.txt" unit="개" sid={v.sid} />
          <CopyButton id="btn-diag" title="대화와 턴별 진단(시간·근거 카드·검사 결과)을 함께 복사" label="진단 복사" url="/api/diagnostics" fileName="진단기록.txt" unit="턴" sid={v.sid} />
          <span className="dev-note">되돌리기 전에 진단 복사를 먼저 (되돌리면 진단 기록도 그 시점으로 돌아감)</span>
        </div>
      </section>

      <section>
        <h3>주사위 미리보기 <small>패널 위에서 굴림 · 그림만, 게임 상태는 안 바뀜 · 컴퓨터의 '애니메이션 줄이기'와 상관없이 끝까지 굴림</small></h3>
        <div className="dev-row">
          {DICE.map(([name, text, data, quick]) => <button key={name} className="btn ghost small" title={quick ? "전투 굴림 (바로 짧게)" : "판정 굴림 (주사위를 눌러 굴림)"} onClick={() => on.dice({ kind: "check", text: text + ": 미리보기", data }, !!quick)}>{name}{quick ? <small> · 전투</small> : null}</button>)}
        </div>
      </section>

      <section>
        <h3>챕터 이동 <small>1장부터 그 장까지 넘는 길의 조건(출구·이동 조건)을 데이터에서 읽어 채운 뒤 시작 방으로</small></h3>
        {ready ? <ol className="dev-list">
          {info.chapters.map(c => (
            <li key={c.scene} className={c.current ? "manual" : ""}>
              <span>{c.current ? "▶ " : ""}{c.scene}장 · {c.title} <small>· {c.room_name}{c.needs.length ? " · 채움: " + c.needs.join(", ") : ""}</small></span>
              <button className="btn ghost small" disabled={v.combat} onClick={() => after(() => on.chapter(c.scene))}>이동</button>
            </li>
          ))}
        </ol> : <p className="dev-note">{info ? info.error : "불러오는 중…"}</p>}
      </section>

      <section>
        <h3>시험 전투 <small>몬스터 → 마릿수를 골라 지금 장소에서 바로 전투 (조우 조건 건너뜀)</small></h3>
        {ready ? <>
          <div className="dev-row">
            <select className="dev-input" value={monster || (info.monsters[0] || {}).id || ""} onChange={e => setMonster(e.target.value)}>
              {info.monsters.map(m => <option key={m.id} value={m.id}>{m.name} · HP {m.hp} · AC {m.ac} · CR {m.cr}</option>)}
            </select>
            <select className="dev-count" value={count} onChange={e => setCount(Number(e.target.value))}>
              {[1, 2, 3, 4, 5, 6, 7, 8].map(n => <option key={n} value={n}>{n}마리</option>)}
            </select>
            <button className="btn small primary" disabled={v.combat}
              onClick={() => after(() => on.battle(monster || info.monsters[0].id, count))}>전투 시작</button>
          </div>
          <div className="dev-row dev-gap">
            <button className="btn ghost small" disabled={!v.combat} onClick={() => after(() => on.engine("win"))}>전투 즉시 승리</button>
            <button className="btn ghost small" onClick={() => after(() => on.engine("heal"))}>HP·자원 완전 회복</button>
            <span className="dev-note">{v.combat ? "전투 중: 이동·대화 전에 즉시 승리로 끝내세요" : "쓰러졌거나 자원이 바닥나면 먼저 완전 회복"}</span>
          </div>
        </> : <p className="dev-note">{info ? info.error : "불러오는 중…"}</p>}
      </section>

      <section>
        <h3>엔딩 · 단서 <small>엔딩 조건을 데이터에서 자동으로 찾음 · 획득하면 상태와 이어진 단서 카드가 바로 생김</small></h3>
        {ready ? <>
          <ol className="dev-list dev-ends">
            {info.endings.map(e => (
              <li key={e.id} className={e.ok ? "ok" : ""}>
                <span>
                  {e.done ? "✔ " : e.ok ? "● " : "○ "}{e.label} <small>· {e.room_name}</small>
                  {e.missing.length ? <small className="dev-miss"><br />빠진 조건: {e.missing.map(nameOf).join(" / ")}</small> : null}
                </span>
                <button className="btn ghost small" disabled={v.combat} onClick={() => after(() => on.go(e.room))}>그 장소로</button>
              </li>
            ))}
          </ol>
          <ol className="dev-list">
            {info.conditions.map(c => (
              <li key={c.key} className={c.have ? "manual" : ""}>
                <span>{c.have ? "✔ " : ""}{nameOf(c.key)} <small>· {c.key}</small></span>
                <button className="btn ghost small" disabled={c.have} onClick={() => grant(c.key)}>{c.have ? "있음" : "획득"}</button>
              </li>
            ))}
          </ol>
        </> : <p className="dev-note">{info ? info.error : "불러오는 중…"}</p>}
      </section>

      <section>
        <h3>NPC와 바로 대화 <small>그 NPC가 있는 곳으로 이동 후 말 걸기</small></h3>
        {ready ? <div className="dev-row">
          {info.npcs.map(n => <button key={n.name} className="btn ghost small" title={n.room_name} onClick={() => after(() => on.talk(n.name))}>{n.name} <small>· {n.room_name}</small></button>)}
        </div> : <p className="dev-note">{info ? info.error : "불러오는 중…"}</p>}
      </section>

      <section>
        <h3>체크포인트 <small>자동 저장 최근 20개 + 직접 저장 10개, 서버를 다시 켜면 사라짐</small></h3>
        {ready ? <>
          <div className="dev-row">
            <input className="dev-input" value={label} maxLength={60} placeholder="이름 (예: 보스 직전, 비우면 장소 이름)"
              onChange={e => setLabel(e.target.value)} onKeyDown={e => { if (e.key === "Enter") save(); }} />
            <button className="btn small primary" onClick={save}>지금 저장</button>
          </div>
          <ol className="dev-list">
            {info.checkpoints.map(c => (
              <li key={c.id} className={c.manual ? "manual" : ""}>
                <span>{c.manual ? "★ " : ""}{c.label}</span>
                <button className="btn ghost small" onClick={() => after(() => on.restore(c.id))}>되돌리기</button>
              </li>
            ))}
          </ol>
        </> : <p className="dev-note">{info ? info.error : "불러오는 중…"}</p>}
      </section>
    </dialog>
    </>
  );
}
