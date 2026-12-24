// 턴 결과 그리기: 서버 응답 하나를 기록창·대화 창·상태창·선택지·결과 창에 반영한다
// App이 가진 상태·도우미를 x로 받아 그 위에서 도는 함수들을 돌려준다 (함수 본문은 App에 있던 그대로)
import { BG, SUGGEST_AFTER, api, bgUrl } from "./lib.js";
import { endingSequence } from "./ending.js";
import { Rich, Thinking } from "./components/Game.jsx";

const Sound = window.Sound;
const VOICE = { bran: "m", harin: "f", seo: "m", maren: "f" };   // 맞을 때 비명 목소리 (남 m / 여 f)

// App의 상태·도우미(x)로 턴 결과 함수들을 만든다. App이 그릴 때마다 새로 만들어 최신 상태를 본다
export function turns(x) {
  const { g, item, addEntry, appendTo, replaceIn, removeFrom, scrollLog, flash, showDialogue, hideDialogue, modal, show, setBg,
    setData, setPlace, setTalk, setPlaceholder, setEntries, setEnding, arenaAgain, diceRef, chapterRef, fxRef, gameRef } = x;

  // 시나리오 RAG가 찾아 준 카드와 따로 받는 서술을 기록창에 보여 준다 (서버가 free.cards·rag_id를 줄 때만)
  // 서술을 기다리는 동안에도 선택지·자유 입력은 그대로 쓸 수 있다 (busy를 잡지 않음). 근거 카드와 시간은 개발자 보기에서만
  function showScenarioCards(f, sid, entryId = null, onFail = null) {
    const cards = f.cards;
    let id = entryId;
    const append = (...its) => { if (id == null) id = addEntry([]); appendTo(id, ...its); };
    const cardsBox = () => {
      if (!g.dev || !cards || !cards.length) return;
      append(item("ev say muted", <b>근거로 쓴 카드</b>));
      for (const c of cards) {
        const snippet = c.text.length > 70 ? c.text.slice(0, 70) + "…" : c.text;
        append(item("ev say muted", <>{c.label}{c.room ? " · " + c.room : ""} (유사도 {c.sim})<br />{snippet}</>));
      }
    };
    if (!f.rag_id) {                              // 서술을 만들지 않는 경우
      if (onFail) onFail();
      cardsBox(); if (id != null) scrollLog();
      return;
    }
    const box = item("ev say muted", <Thinking t0={Date.now()} />);
    append(box); scrollLog();
    api("/api/rag_narrate", { sid, rag_id: f.rag_id }).then(r => {
      if (r.narration) {
        replaceIn(id, box.k, { ...box, cls: "ev say", node: <>{r.narration}{g.dev ? <div className="muted" style={{ fontSize: ".8em" }}>{r.seconds}초 · 시도 {r.tries}번</div> : null}</> });
        if (onFail) append(item("ev say muted", <small>게임 상태는 바뀌지 않았습니다. 진행하려면 아래 선택지를 고르세요.</small>));
      } else {                                    // 서술 실패: 플레이어에게는 "처리할 수 없음"과 선택지를, 원인은 개발자 보기에서만
        removeFrom(id, box.k);
        if (onFail) onFail();
        if (!onFail || g.dev) append(item("ev say muted", <i>서술을 만들지 못했습니다 ({r.error || "알 수 없는 오류"}).</i>));
      }
      cardsBox(); scrollLog();
    }).catch(err => { replaceIn(id, box.k, { ...box, node: <i>서술 요청 실패: {err.message}</i> }); if (onFail) onFail(); });
  }

  /* ---------------------------------------------------------------- 결과 그리기 */
  // 한 행동에 나온 판정을 차례로 굴린다 (함정 구원 → 근력 판정처럼). 마지막 판정이 멈추면 끝나는 Promise.
  // 앞의 판정은 결과를 보여 준 뒤 다음으로: 전투 중엔 잠깐(0.5초)만, 판정 틀은 결과가 사라지거나 화면을 누르면
  async function rollAll(checks, fight) {
    for (let i = 0; i < checks.length; i++) {
      await diceRef.current.show(checks[i], fight);
      const last = i === checks.length - 1;
      if (last) break;
      if (fight) await new Promise(done => setTimeout(done, 500));
      else await diceRef.current.gone();
    }
  }

  // 서버 응답 하나를 화면에 반영: 플레이어 행동 → (주사위가 있으면 굴림) → 결과 글·대화 창·상태창·선택지 → 결과 창 판단
  // 주사위가 있으면 결과(기록창 글, HP, 선택지)는 주사위가 멈춘 뒤에 보인다 — 미리 들키지 않게.
  // label = 기록창 맨 위에 보일 플레이어 행동. 결과가 다 보인 순간 끝나는 Promise를 돌려준다
  function render(r, label, entryId = null) {     // entryId: 플레이어 행동 줄을 이미 올려 둔 묶음 (있으면 label로 새로 만들지 않고 거기에 결과를 붙인다)
    const prev = r.restored_messages ? null : g.data;
    g.data = r.state; g.mode = r.mode;
    const items = [], talks = [];
    const checks = [];
    let sfx = [], heroHurt = 0, fell = false;       // heroHurt: 이번 응답에서 플레이어가 받은 피해 횟수, fell: 추락 여부
    const struck = [];                              // 맞은 몬스터
    for (const ev of r.events) {
      const node = eventItem(ev);
      if (node) items.push(node);
      if (ev.kind === "check" && (ev.data.roll || ev.data.total != null)) checks.push(ev);
      if (ev.data && ev.data.fall_ft) fell = true;
      if (ev.kind === "damage") {
        if (ev.data.target) { sfx.push("hit"); struck.push(ev.data.target); }
        else heroHurt++;                             // 몬스터가 대상이 아니면 플레이어가 맞은 것
      }
      if (ev.kind === "status" && /회복/.test(ev.text)) sfx.push("heal");
      if (ev.kind === "card" && ev.speaker) talks.push(() => showDialogue(ev.speaker, ev.speaker_name, ev.text.replace(/^\[[^\]]+\]\s*/, "")));
      if (ev.kind === "say" && ev.speaker) talks.push(() => showDialogue(ev.speaker, ev.speaker_name, ev.text.replace(/\*\*/g, "")));
      if (ev.kind === "move") talks.push(hideDialogue);
    }
    if (r.narration) items.push(item("ev narr", r.narration));

    // 플레이어 행동은 바로 기록창에 (결과는 아래 reveal에서 같은 묶음 뒤에 붙인다)
    const id = entryId ?? (label ? addEntry([item("you", label)]) : null);
    if (label && entryId == null) scrollLog();

    // 결과 보여 주기: 기록창 글, 대화 창, 상태창·선택지, 결과 창
    const reveal = () => {
      talks.forEach(f => f());
      if (items.length) {
        if (id != null) appendTo(id, ...items);
        else addEntry(items);
        scrollLog();
      }
      if (r.notice) flash(r.notice);                // 모델 연결 실패 등
      renderState(r.state);
      afterTurn(prev, r);
      pollSuggestions(r);
    };
    // 맞는 연출(몬스터 흔들림·화면 흔들림)
    const hits = delay => {
      struck.forEach(hitEnemy);
      if (heroHurt || fell) setTimeout(() => heroHit(fell), delay);
    };

    // 개발자 모드면 주사위 연출 없이 바로 결과 (굴린 값은 기록창 🎲 줄에 그대로 남는다). 패널의 주사위 미리보기는 따로 굴린다
    if (checks.length && !g.dev) {                  // 주사위가 멈추면 (건너뛰면 그만큼 빨리) 결과
      const fight = !!((prev && prev.combat) || (r.state && r.state.combat));   // 전투 중엔 작고 짧게 (턴마다 굴리니까)
      // 장면이 바뀌거나 끝나는 판정이면 결과를 본 뒤(사라지거나 한 번 더 누른 뒤)에 챕터·결말·게임 오버 화면을 띄운다
      const big = !!(prev && r.state && (r.state.scene > prev.scene || r.state.ended));
      return rollAll(checks, fight)
        .then(() => big ? diceRef.current.gone() : null)
        .then(() => { reveal(); hits(fight ? 200 : 500); });
    }
    reveal();
    sfx.forEach((s, i) => setTimeout(() => Sound.sfx(s), i * 120));
    hits(120);
    return Promise.resolve();
  }

  // 이벤트 종류(kind)별 기록창 모양. 종류 목록은 game/events.py Event.kind 주석 참고
  function eventItem(ev) {
    if (ev.silent) return null;                   // 주사위·효과음용 사건: 글은 이미 다른 사건으로 나갔다
    const t = String(ev.text ?? "");
    switch (ev.kind) {
      case "narr": return item("ev narr", <Rich text={t} />);
      case "move": return item("ev move", t.replace(/^==\s*|\s*==$/g, ""));
      case "scene": return item("ev scene", t.replace(/=+/g, "").trim());
      case "card": {
        const body = t.replace(/^\[[^\]]+\]\s*/, "");
        if (ev.card_kind === "desc") return item("ev desc", body);
        const lbl = ev.card_kind === "clue" ? "단서 획득" : ev.card_kind === "rumor" ? "소문" : ev.card_kind === "npc" ? (ev.speaker_name || "인물") : (ev.label || "");
        const owner = (t.match(/^\[[^\]]+\]\s*\(([^)]+)\)/) || [])[1];
        return item("ev card-box " + (ev.card_kind || ""), <><div className="lbl">{lbl}{owner ? " · " + owner : ""}</div>{body.replace(/^\([^)]+\)\s*/, "")}</>);
      }
      case "say":
        if (ev.speaker_name) return item("ev speech", <><span className="who">{ev.speaker_name}</span><Rich text={t} /></>);
        return item("ev say", <Rich text={t} />);
      case "check": {
        const ok = ev.data.success ?? ev.data.hit;
        return item("ev check" + (ok === true ? " ok" : ok === false ? " bad" : ""), "🎲 " + t);
      }
      case "end": return item("ev end", t);
      default: return item("ev " + ev.kind, t);
    }
  }

  // 플레이어가 맞았을 때: 화면 가장자리가 붉게 번쩍이고 화면이 흔들린다. 추락은 더 길고 무겁다 (장식 전용)
  function heroHit(fall) {
    const fx = fxRef.current, scr = gameRef.current;
    if (!fx || !scr) return;
    const who = VOICE[g.data && g.data.hero && g.data.hero.id] || "m";
    Sound.sfx((fall ? "fall_" : "hurt_") + who);
    setTimeout(() => {                                 // 추락은 바람 소리가 끝나고 쿵 하는 순간(0.45초 뒤)에 화면이 터진다
      fx.className = ""; scr.classList.remove("shake", "shake-fall"); void fx.offsetWidth;
      fx.classList.add(fall ? "fall" : "hit"); scr.classList.add(fall ? "shake-fall" : "shake");
      setTimeout(() => { fx.className = ""; scr.classList.remove("shake", "shake-fall"); }, fall ? 1700 : 900);
    }, fall ? 450 : 0);
  }

  // 몬스터가 맞았을 때 그 카드를 흔든다 (장식 전용)
  function hitEnemy(id) {
    setTimeout(() => { const n = document.querySelector(`.enemy[data-id="${CSS.escape(id)}"]`); if (n) { n.classList.remove("hit"); void n.offsetWidth; n.classList.add("hit"); } }, 50);
  }

  /* ---------------------------------------------------------------- 상태 */
  // state로 상단 장소·배경·음악, 상태창, 전투 패널, 선택지, 추천을 다시 그린다
  function renderState(s) {
    setData(s);
    const place = s.combat ? (s.scene >= 2 && BG[s.room] ? BG[s.room] : "cloister_entry") : (BG[s.room] || "cloister_entry");
    setBg(place);                                  // 뒷배경
    setPlace(p => p.name === place ? { ...p, label: s.room_name } : { name: place, url: bgUrl(place), label: s.room_name });   // 텍스트 박스 위 장소 그림
    Sound.music(s.combat ? "combat" : s.scene >= 2 ? "dungeon" : "town");
    if (s.room === g.stayRoom) g.stay++;          // 같은 장소에서 몇 번째 행동인지 (추천 줄을 언제 보일지)
    else { g.stayRoom = s.room; g.stay = 0; }
    renderTalkBar(s);
  }

  // 추천 칸. 서버가 people·suggestions를 줄 때, 그리고 한 장소에서 SUGGEST_AFTER번 넘게 행동했을 때만 보인다
  function renderTalkBar(s) {
    setTalk(g.stay >= SUGGEST_AFTER ? s : null);
    if (!Array.isArray(s.people)) return;
    setPlaceholder(s.npc ? `${s.npc}에게 할 말이나 행동을 입력하세요` : "하고 싶은 말이나 행동을 입력하세요 (예: 우물을 살펴본다)");
  }

  // 추천은 본문보다 늦게 만들어진다. 한 턴 뒤 몇 번만 /api/state로 다시 읽어 추천 칸만 바꾼다 (다른 입력이 시작되면 멈춘다)
  function pollSuggestions(r) {
    clearTimeout(g.suggestTimer);
    if (!r.state?.recommendations_pending || r.state.ended) return;
    const sid = g.sid, state = r.state;
    const current = () => g.sid === sid && g.data === state && g.screen === "game";
    let tries = 0;
    const tick = async () => {
      if (!current() || ++tries > 8) return;
      if (!g.busy) {
        try {
          const x = await api("/api/state?sid=" + encodeURIComponent(sid));
          if (!current() || g.busy) return;
          if (!x.busy) {
            if (x.state?.revision !== state.revision) return;
            if (!x.state.recommendations_pending) {
              renderTalkBar(x.state);
              return;
            }
          }
        } catch { return; }
      }
      g.suggestTimer = setTimeout(tick, 2500);
    };
    g.suggestTimer = setTimeout(tick, 2500);
  }

  /* ---------------------------------------------------------------- 결과 창 */
  // 행동 뒤 결과 창을 띄울지 정한다: 게임 오버 / 전투 시험장 결과 / 장면 완료 / 골격만 있는 장면 안내 / 장면이 바뀌면 챕터 화면
  function afterTurn(prev, r) {
    const s = r.state;
    if (s.ended === "game_over" && g.mode === "arena") {
      Sound.sfx("gameover");
      return modal("패배", `${s.hero.name}이(가) 쓰러졌다. (전투 시험장 — 이야기 진행에는 영향 없음)`, [
        ["같은 전투 다시", arenaAgain, "primary"],
        ["전투 시험장으로", () => show("arena")], ["메인 메뉴", () => show("menu")]], "gameover");
    }
    if (s.ended === "game_over") {
      Sound.sfx("gameover");
      return modal("게임 오버", `${s.hero.name}의 모험이 여기서 끝났다.\n체크포인트: ${s.checkpoint}`, [
        ["체크포인트에서 다시 시작", async () => { const x = await api("/api/restart", { sid: g.sid, dev: g.dev }); if (x.sid) g.sid = x.sid; setEntries([]); render(x, "다시 시작"); }, "primary"],
        ["메인 메뉴", () => show("menu")]], "gameover");
    }
    const ended = r.events.find(e => e.kind === "combat" && e.data && e.data.outcome);
    if (g.mode === "arena" && ended) {
      const names = { victory: "승리", retreat: "물러남", avoid: "전투 회피", peace: "적대 해제" };
      return modal(names[ended.data.outcome] || "전투 종료", `${ended.data.rounds}라운드 · 남은 HP ${s.hero.hp}/${s.hero.max_hp}`, [
        ["같은 전투 다시", arenaAgain, "primary"],
        ["전투 시험장으로", () => show("arena")], ["메인 메뉴", () => show("menu")]]);
    }
    // 장면 완료는 "sceneN_complete", 캠페인 결말은 "campaign_toll|drain|flee"로 온다
    const finale = !!(s.ended && s.ended.startsWith("campaign_"));
    if (g.mode === "story" && s.ended && (s.ended.endsWith("_complete") || finale)) {
      Sound.sfx("bell");
      const end = r.events.find(e => e.kind === "end");
      if (s.scene >= 6 || finale) {   // 마지막 장면: 결말 연출
        const seq = endingSequence(s, end ? end.text : "");
        if (seq) { g.chapter = true; return setEnding({ seq, n: Date.now() }); }
        return modal("결말", (end ? end.text : "") + "\n\n「잠긴 종」의 이야기는 여기서 끝납니다. 다른 선택을 하면 다른 결말을 볼 수 있습니다.", [
          ["새 게임", () => show("menu"), "primary"], ["메인 메뉴", () => show("menu")]]);
      }
      return modal(`장면 ${s.scene} 완료`, (end ? end.text : "") + `\n\n${s.hero.name} · HP ${s.hero.hp}/${s.hero.max_hp} · 소지금 ${s.gold}\n(다음 장면은 아직 구현되지 않았습니다. 메뉴에서 직접 저장할 수 있습니다.)`, [
        ["메인 메뉴", () => show("menu"), "primary"]]);
    }
    if (g.mode === "story" && s.scene_status === "skeleton" && g.shownScene2 !== s.scene) {
      g.shownScene2 = s.scene;   // 골격만 있는 장면에 들어왔을 때만 안내
      Sound.sfx("bell");
      modal(`장면 ${s.scene} · ${s.scene_title}`, "이 장면은 아직 방 이동만 구현되어 있습니다.", [
        ["계속 둘러보기", null, "primary"], ["메인 메뉴", () => show("menu")]]);
    } else if (prev && s.scene > prev.scene) {
      chapterRef.current.show(s.scene, s.scene_title);   // 장면(챕터) 전환 화면
    }
  }

  return { showScenarioCards, render, eventItem, renderState };
}
