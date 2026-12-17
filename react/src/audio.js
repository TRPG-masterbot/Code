/* 「잠긴 종」 사운드 — 모두 Web Audio로 실시간 합성한다 (외부 음원 파일 없음, 저작권 문제 없음).
 *  배경: menu(메인 메뉴·긴장), town(마을 밤), dungeon(지하 갱도), combat(전투)
 *  효과음: click, dice, hit, miss, crit, success, fail, heal, gameover, page
 *  모티프: 원본 시나리오의 종 박자 "세 번, 쉬고, 세 번" [원본 scn-v8-rumor-pattern]
 *  밖으로 내보내는 것은 window.Sound 하나: enable(on) · wanted() · music(이름) · sfx(이름) (app.js가 부른다)
 *  소리 켜기 설정은 localStorage "bell-sound"에 저장. 브라우저 정책 때문에 첫 클릭 전에는 소리가 나지 않는다.
 */
(function () {
  let ctx = null, master = null, musicBus = null, sfxBus = null;
  let current = null, currentName = "", enabled = false;

  function init() {
    if (ctx) return;
    ctx = new (window.AudioContext || window.webkitAudioContext)();
    master = ctx.createGain(); master.gain.value = 0.8; master.connect(ctx.destination);
    musicBus = ctx.createGain(); musicBus.gain.value = 0.55; musicBus.connect(master);
    sfxBus = ctx.createGain(); sfxBus.gain.value = 0.7; sfxBus.connect(master);
  }

  function noiseBuffer(sec) {
    const b = ctx.createBuffer(1, ctx.sampleRate * sec, ctx.sampleRate), d = b.getChannelData(0);
    for (let i = 0; i < d.length; i++) d[i] = Math.random() * 2 - 1;
    return b;
  }

  function env(g, t, a, peak, dec) {
    g.gain.cancelScheduledValues(t);
    g.gain.setValueAtTime(0.0001, t);
    g.gain.exponentialRampToValueAtTime(peak, t + a);
    g.gain.exponentialRampToValueAtTime(0.0001, t + a + dec);
  }

  // 종: 비정수배 배음을 겹친 합성 (멀리서 울리는 소리)
  function bell(out, t, freq, vol, damp) {
    [[1, 1], [2.0, .5], [2.76, .35], [5.4, .18], [0.5, .4]].forEach(([r, a]) => {
      const o = ctx.createOscillator(), g = ctx.createGain();
      o.type = "sine"; o.frequency.value = freq * r;
      o.connect(g); g.connect(out);
      env(g, t, 0.01, vol * a, damp * (r < 1 ? 1.4 : 1 / Math.sqrt(r)));
      o.start(t); o.stop(t + damp * 1.6 + 0.1);
    });
  }

  // 배경음 한 곡(town / dungeon / combat)을 만든다. 돌려주는 start()/stop()으로 서서히 켜고 끈다.
  function makeScene(name) {
    const out = ctx.createGain(); out.gain.value = 0.0001; out.connect(musicBus);
    const nodes = [], timers = [];
    const lp = ctx.createBiquadFilter(); lp.type = "lowpass"; lp.frequency.value = name === "combat" ? 900 : name === "menu" ? 650 : 500; lp.connect(out);
    const add = n => (nodes.push(n), n);

    // 드론 패드
    // menu: D2·A2·B♭2·F3 — A와 B♭이 반음으로 부딪혀 긴장을 만든다
    const roots = { town: [110, 164.8, 220.5], dungeon: [55, 82.4, 110.2], combat: [73.4, 110, 146.8], menu: [73.4, 110, 116.5, 174.6] }[name];
    roots.forEach((f, i) => {
      const o = add(ctx.createOscillator()), g = ctx.createGain();
      o.type = name === "combat" || name === "menu" ? "sawtooth" : "triangle"; o.frequency.value = f; o.detune.value = (i - 1) * 7;
      g.gain.value = { combat: 0.05, menu: 0.04 }[name] || 0.08; o.connect(g); g.connect(lp); o.start();
      const l = add(ctx.createOscillator()), lg = ctx.createGain();
      l.frequency.value = 0.05 + i * 0.03; lg.gain.value = 0.04; l.connect(lg); lg.connect(g.gain); l.start();
    });
    // menu: 필터가 숨 쉬듯 천천히 열렸다 닫힘 (330~970Hz)
    if (name === "menu") { const sw = add(ctx.createOscillator()), sg = ctx.createGain(); sw.frequency.value = 0.06; sg.gain.value = 320; sw.connect(sg); sg.connect(lp.frequency); sw.start(); }
    // 바람 / 동굴 울림
    const n = add(ctx.createBufferSource()); n.buffer = noiseBuffer(4); n.loop = true;
    const bp = ctx.createBiquadFilter(); bp.type = "bandpass"; bp.frequency.value = name === "dungeon" ? 180 : 420; bp.Q.value = 0.7;
    const ng = ctx.createGain(); ng.gain.value = name === "town" ? 0.06 : 0.09;
    n.connect(bp); bp.connect(ng); ng.connect(out); n.start();
    const wl = add(ctx.createOscillator()), wg = ctx.createGain(); wl.frequency.value = 0.08; wg.gain.value = 0.04; wl.connect(wg); wg.connect(ng.gain); wl.start();

    // 먼 종소리: 세 번, 쉬고, 세 번
    const bellBus = ctx.createGain(); bellBus.gain.value = name === "combat" ? 0.0 : 0.5;
    const blp = ctx.createBiquadFilter(); blp.type = "lowpass"; blp.frequency.value = name === "dungeon" ? 700 : 1200;
    bellBus.connect(blp); blp.connect(out);
    function bellPattern() {
      if (ctx.state !== "running") return;          // 아직 첫 클릭 전이면 건너뜀 (멈춘 시계에 몰아서 울리지 않게)
      const t = ctx.currentTime + 0.1, base = name === "dungeon" ? 196 : name === "menu" ? 146.8 : 233;
      [0, 1.1, 2.2, 4.6, 5.7, 6.8].forEach(dt => bell(bellBus, t + dt, base, name === "menu" ? 0.16 : 0.12, 3.2));
    }
    if (name !== "combat") { timers.push(setTimeout(bellPattern, 2500)); timers.push(setInterval(bellPattern, name === "menu" ? 18000 : 26000)); }

    // 메인 메뉴 전용: 심장박동 같은 저음 두 번 + 8초 동안 차오르는 상승음 (긴장감)
    if (name === "menu") {
      const thump = (t, vol) => {
        const o = ctx.createOscillator(), g = ctx.createGain();
        o.frequency.setValueAtTime(85, t); o.frequency.exponentialRampToValueAtTime(38, t + 0.22);
        o.connect(g); g.connect(out); env(g, t, 0.006, vol, 0.3); o.start(t); o.stop(t + 0.4);
      };
      timers.push(setInterval(() => { if (ctx.state !== "running") return; const t = ctx.currentTime + 0.05; thump(t, 0.42); thump(t + 0.24, 0.26); }, 1250));
      const riser = () => {
        if (ctx.state !== "running") return;
        const t = ctx.currentTime + 0.05, o = ctx.createOscillator(), f = ctx.createBiquadFilter(), g = ctx.createGain();
        o.type = "sawtooth"; o.frequency.setValueAtTime(146.8, t); o.frequency.exponentialRampToValueAtTime(233, t + 9);
        f.type = "lowpass"; f.frequency.setValueAtTime(400, t); f.frequency.exponentialRampToValueAtTime(1400, t + 9);
        o.connect(f); f.connect(g); g.connect(out); env(g, t, 8, 0.05, 2); o.start(t); o.stop(t + 10.5);
      };
      timers.push(setTimeout(riser, 4000)); timers.push(setInterval(riser, 22000));
    }

    // 물방울 (던전) — 사용자 피드백: 높은 '뾱' 소리가 거슬림 → 낮고 둥근 소리로, 훨씬 작고 드물게 (W7)
    if (name === "dungeon") {
      const dripLp = ctx.createBiquadFilter(); dripLp.type = "lowpass"; dripLp.frequency.value = 900; dripLp.Q.value = 0.3;
      const dripBus = ctx.createGain(); dripBus.gain.value = 0.35; dripLp.connect(dripBus); dripBus.connect(out);
      timers.push(setInterval(() => {
        if (ctx.state !== "running" || Math.random() < 0.7) return;           // 평균 10초에 한 번 정도
        const t = ctx.currentTime, o = ctx.createOscillator(), g = ctx.createGain();
        o.type = "sine";
        o.frequency.setValueAtTime(520 + Math.random() * 160, t); o.frequency.exponentialRampToValueAtTime(260, t + 0.25);
        o.connect(g); g.connect(dripLp); env(g, t, 0.02, 0.04, 0.6); o.start(t); o.stop(t + 0.9);
      }, 3000));
    }

    // 북 (전투)
    if (name === "combat") {
      let step = 0;
      timers.push(setInterval(() => {
        if (ctx.state !== "running") return;
        const t = ctx.currentTime, accent = step % 4 === 0, s = step++ % 8;
        if ([0, 3, 4, 6].includes(s)) {
          const o = ctx.createOscillator(), g = ctx.createGain();
          o.frequency.setValueAtTime(accent ? 120 : 95, t); o.frequency.exponentialRampToValueAtTime(42, t + 0.25);
          o.connect(g); g.connect(out); env(g, t, 0.005, accent ? 0.5 : 0.3, 0.35); o.start(t); o.stop(t + 0.5);
        }
      }, 300));
    }

    return {
      out, start() { out.gain.setTargetAtTime(1, ctx.currentTime, 1.2); },
      kick() { if (name !== "combat") timers.push(setTimeout(bellPattern, 2500)); },   // 첫 클릭으로 소리가 풀린 직후 종소리부터 시작
      stop() {
        out.gain.setTargetAtTime(0.0001, ctx.currentTime, 0.8);
        timers.forEach(x => { clearTimeout(x); clearInterval(x); });
        setTimeout(() => { nodes.forEach(nd => { try { nd.stop(); } catch (e) { } }); out.disconnect(); }, 3500);
      }
    };
  }

  const SFX = {
    click(t) { tone(t, 880, 0.04, "square", 0.05); },
    page(t) { noise(t, 0.15, 2600, 0.06); },
    // 주사위 굴림(약 2초): 던지는 "휙" → 바닥에 닿아 튕기는 "딱" 다섯 번(화면의 튕김 시각과 맞춤) → 그 사이사이 데구르르 구르는 잔 소리가 점점 성기고 약해진다
    dice(t) { rollSound(t, 2.0); },
    dicetray(t) { noise(t, 0.2, 1500, 0.1, true); noise(t + 0.25, 1.8, 420, 0.1); for (let i = 0; i < 30; i++) noise(t + 0.3 + i * 0.055 + Math.random() * 0.03, 0.025, 3000 + Math.random() * 2500, 0.07 * (1 - i / 34)); },   // 던지는 소리 + 구르는 소리
    wall(t) { noise(t, 0.07, 1700, 0.32); tone(t, 150, 0.14, "sine", 0.45, 70); },   // 떨어지거나 벽에 부딪히는 "쿵"
    dicefast(t) { rollSound(t, 0.65); },   // 전투 중 짧은 굴림
    hit(t) { noise(t, 0.12, 900, 0.35); tone(t, 90, 0.25, "sine", 0.45, 40); },
    crit(t) {   // 치명타: 명중 위에 팡파르를 한 옥타브 높게 한 번 더
      SFX.hit(t); SFX.success(t + 0.05);
      [1047, 1319, 1568, 2093].forEach((f, i) => { tone(t + 0.55 + i * 0.07, f, 0.9, "triangle", 0.13); });
      bell(sfxBus, t + 0.6, 2093, 0.16, 2); bell(sfxBus, t + 0.65, 1568, 0.14, 2);
    },
    miss(t) { noise(t, 0.22, 1800, 0.12, true); },
    // 성공: 쿵(충격) → 위로 치솟는 화음 → 종 울림과 반짝이는 소리 → 마지막 화음이 길게 남는다 (약 1.5초)
    success(t) {
      tone(t, 110, 0.45, "sine", 0.55, 48); noise(t, 0.4, 1500, 0.22, true);              // 쿵 + 번쩍
      [523, 659, 784, 1047, 1319].forEach((f, i) => {                                         // 도 미 솔 도 미: 올라가는 아르페지오
        const at = t + 0.07 + i * 0.075;
        tone(at, f, 0.7, "triangle", 0.17); tone(at, f * 2, 0.55, "sine", 0.05);
      });
      [523, 659, 784].forEach(f => tone(t + 0.5, f, 1.1, "triangle", 0.1));                   // 끝 화음
      bell(sfxBus, t + 0.4, 1047, 0.2, 2.5); bell(sfxBus, t + 0.47, 1568, 0.14, 2.5);
      for (let i = 0; i < 12; i++) tone(t + 0.35 + i * 0.05 + Math.random() * 0.03, 2400 + Math.random() * 2200, 0.14, "sine", 0.05);   // 반짝반짝
    },
    // 실패: 아래로 꺾이는 두 음(풀 죽은 소리) + 둔탁하게 떨어지는 "툭" + 낮은 종이 한 번 울림
    fail(t) {
      tone(t, 330, 0.22, "sawtooth", 0.1, 260);
      tone(t + 0.2, 247, 0.5, "sawtooth", 0.11, 150);
      noise(t + 0.2, 0.12, 500, 0.2);
      tone(t + 0.22, 90, 0.35, "sine", 0.4, 55);
      bell(sfxBus, t + 0.25, 147, 0.12, 4);
    },
    heal(t) { [784, 988, 1175, 1568].forEach((f, i) => tone(t + i * 0.07, f, 0.5, "sine", 0.07)); },
    gameover(t) { bell(sfxBus, t, 98, 0.35, 5); bell(sfxBus, t + 1.8, 92, 0.3, 5); },
    bell(t) { bell(sfxBus, t, 233, 0.2, 3); },
    // 챕터 전환: 낮은 종이 멀리서 한 번 울리고, 안개 같은 바람 소리가 천천히 커졌다 사라진다
    chapter(t) {
      noise(t, 2.8, 500, 0.07, true);
      bell(sfxBus, t + 0.9, 117, 0.3, 4);
      bell(sfxBus, t + 0.92, 176, 0.1, 4);
    },
    // 플레이어가 맞았을 때: 묵직한 타격음 + 스치는 소리 + 짧은 신음 (남/여 목소리)
    hurt_m(t) { impact(t); grunt(t + 0.03, "m", 0.28); },
    hurt_f(t) { impact(t); grunt(t + 0.03, "f", 0.28); },
    // 추락: 0.45초 동안 바람을 가르며 떨어지다 쿵 + 신음 (화면 효과도 이 시간에 맞춰 늦게 시작한다)
    fall_m(t) { fall(t); grunt(t + 0.5, "m", 0.45); },
    fall_f(t) { fall(t); grunt(t + 0.5, "f", 0.45); },
  };
  function impact(t) { noise(t, 0.08, 2200, 0.26); noise(t, 0.16, 700, 0.3); tone(t, 125, 0.22, "sine", 0.55, 45); }
  function fall(t) {
    noise(t, 0.45, 1800, 0.2, true); tone(t, 320, 0.45, "sine", 0.05, 80);          // 떨어지는 바람 소리
    tone(t + 0.45, 70, 0.55, "sine", 0.75, 28); noise(t + 0.45, 0.22, 500, 0.4); noise(t + 0.45, 0.07, 2600, 0.2);   // 쿵
  }
  // 짧은 신음 합성: 톱니파(성대) → 모음 공명 필터 3개(입) + 숨소리. 남성은 낮고 굵게, 여성은 높고 가볍게.
  function grunt(t, who, dur) {
    const m = who === "m", f0 = m ? 118 : 232, fs = m ? 1 : 1.32, vol = m ? 0.5 : 0.42;
    const o = ctx.createOscillator(); o.type = "sawtooth";
    o.frequency.setValueAtTime(f0 * 1.18, t); o.frequency.exponentialRampToValueAtTime(f0 * 0.78, t + dur);
    const vib = ctx.createOscillator(), vg = ctx.createGain(); vib.frequency.value = 38; vg.gain.value = f0 * 0.025; vib.connect(vg); vg.connect(o.frequency);   // 떨림
    const mix = ctx.createGain(); env(mix, t, 0.025, vol, dur);
    [[480, 1.0, 7], [960, 0.55, 9], [2450, 0.2, 11]].forEach(([f, a, q]) => {              // "으윽"에 가까운 모음
      const bp = ctx.createBiquadFilter(); bp.type = "bandpass"; bp.frequency.value = f * fs; bp.Q.value = q;
      const g = ctx.createGain(); g.gain.value = a; o.connect(bp); bp.connect(g); g.connect(mix);
    });
    mix.connect(sfxBus);
    const br = ctx.createBufferSource(); br.buffer = noiseBuffer(dur + 0.05);                   // 숨소리
    const bf = ctx.createBiquadFilter(); bf.type = "bandpass"; bf.frequency.value = 1400 * fs; bf.Q.value = 0.8;
    const bg = ctx.createGain(); br.connect(bf); bf.connect(bg); bg.connect(sfxBus); env(bg, t, 0.01, 0.07, dur * 0.8);
    o.start(t); vib.start(t); br.start(t); o.stop(t + dur + 0.1); vib.stop(t + dur + 0.1); br.stop(t + dur + 0.1);
  }
  function tone(t, f, dur, type, vol, toF) {
    const o = ctx.createOscillator(), g = ctx.createGain();
    o.type = type; o.frequency.setValueAtTime(f, t); if (toF) o.frequency.exponentialRampToValueAtTime(toF, t + dur);
    o.connect(g); g.connect(sfxBus); env(g, t, 0.005, vol, dur); o.start(t); o.stop(t + dur + 0.05);
  }
  // 주사위 구르는 소리. len = 굴러가는 시간(초). 튕김 시각은 화면 연출(Effects.jsx LAND)과 같은 비율
  function rollSound(t, len, lands = [0.34, 0.56, 0.72, 0.84, 0.93]) {
    noise(t, 0.16 * Math.min(1, len), 1400, 0.09, true);                       // 던지는 순간 공기 가르는 소리
    lands.forEach((p, i) => {                         // 바닥에 닿는 "딱"
      const v = 0.34 * Math.pow(0.62, i), at = t + p * len;
      noise(at, 0.05, 2400 + Math.random() * 1200, v);
      tone(at, 520 - i * 50, 0.06, "sine", v * 0.7, 260);                      // 나무 바닥을 치는 낮은 울림
      tone(at, 1800 + Math.random() * 500, 0.02, "square", v * 0.12);
    });
    // 구르는 동안 잔 부딪힘: 처음엔 촘촘하다가 멈출수록 성기고 작아진다
    for (let x = 0.12; x < 0.97;) {
      const p = (x - 0.12) / 0.85, v = 0.09 * Math.pow(1 - p, 1.4) + 0.01;
      noise(t + x * len, 0.025, 3000 + Math.random() * 2500, v);
      x += (0.018 + 0.07 * p * p) * (0.6 + Math.random() * 0.8);
    }
  }
  function noise(t, dur, freq, vol, sweep) {
    const s = ctx.createBufferSource(); s.buffer = noiseBuffer(Math.max(dur, 0.05) + 0.05);
    const f = ctx.createBiquadFilter(); f.type = "bandpass"; f.frequency.setValueAtTime(freq, t); f.Q.value = 1.2;
    if (sweep) f.frequency.exponentialRampToValueAtTime(freq / 4, t + dur);
    const g = ctx.createGain(); s.connect(f); f.connect(g); g.connect(sfxBus); env(g, t, 0.003, vol, dur); s.start(t); s.stop(t + dur + 0.05);
  }

  window.Sound = {
    get enabled() { return enabled; },
    enable(on) {
      enabled = on;
      try { localStorage.setItem("bell-sound", on ? "1" : "0"); } catch (e) { }
      if (on) { init(); ctx.resume(); if (currentName) { const n = currentName; currentName = ""; this.music(n); } }
      else if (current) { current.stop(); current = null; }
    },
    // 기본은 켜짐. 사용자가 직접 껐을 때("0")만 꺼진 채로 시작한다.
    wanted() { try { return localStorage.getItem("bell-sound") !== "0"; } catch (e) { return true; } },
    // 브라우저가 자동재생을 막고 있으면 첫 클릭·키 입력 때 소리를 푼다
    unlock() {
      if (!enabled || !ctx || ctx.state === "running") return;
      ctx.resume().then(() => { if (current && current.kick) current.kick(); }).catch(() => { });
    },
    music(name) {
      if (name === currentName && current) return;
      currentName = name;
      if (!enabled || !ctx) return;
      if (current) current.stop();
      current = name ? makeScene(name) : null;
      if (current) current.start();
    },
    sfx(name) { if (!enabled || !ctx || !SFX[name]) return; SFX[name](ctx.currentTime + 0.01); },
  };
})();
