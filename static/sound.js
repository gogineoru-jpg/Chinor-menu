// Громкий сигнал для кухни и официантов.
// Громкость достигается частотой 2–3,5 кГц (лучше всего слышна и лучше всего играет на динамиках телефонов),
// жёстким ограничителем (звук на пределе без хрипа в тишине) и долгими повторами.
(function () {
  let ctx = null;
  function get() {
    try {
      ctx = ctx || new (window.AudioContext || window.webkitAudioContext)();
      if (ctx.state === "suspended") ctx.resume();
    } catch (e) {}
    return ctx;
  }
  function unlock() {
    const c = get(); if (!c) return;
    try { const b = c.createBuffer(1, 1, 22050), s = c.createBufferSource(); s.buffer = b; s.connect(c.destination); s.start(0); } catch (e) {}
  }
  ["touchend", "click", "keydown"].forEach(ev => document.addEventListener(ev, unlock, { passive: true }));

  function chain(c) {
    // перегруз + ограничитель: сигнал на максимальном уровне
    const shaper = c.createWaveShaper(), n = 1024, curve = new Float32Array(n);
    for (let i = 0; i < n; i++) { const x = i * 2 / n - 1; curve[i] = Math.tanh(4 * x); }
    shaper.curve = curve;
    const comp = c.createDynamicsCompressor();
    comp.threshold.value = -6; comp.knee.value = 0; comp.ratio.value = 20; comp.attack.value = 0.001; comp.release.value = 0.05;
    const out = c.createGain(); out.gain.value = 1;
    shaper.connect(comp); comp.connect(out); out.connect(c.destination);
    return shaper;
  }
  // сирена: быстрые взлёты 1,8 → 3,4 кГц
  function siren(c, dst, at, dur) {
    const o = c.createOscillator(), g = c.createGain();
    o.type = "sawtooth";
    const step = 0.25;
    for (let t = 0; t < dur; t += step) {
      o.frequency.setValueAtTime(1800, at + t);
      o.frequency.linearRampToValueAtTime(3400, at + t + step * 0.9);
    }
    g.gain.setValueAtTime(0.0001, at); g.gain.exponentialRampToValueAtTime(1, at + 0.02);
    g.gain.setValueAtTime(1, at + dur - 0.03); g.gain.exponentialRampToValueAtTime(0.0001, at + dur);
    o.connect(g); g.connect(dst); o.start(at); o.stop(at + dur + 0.02);
  }
  // звонок: три резких удара
  function bell(c, dst, at) {
    [0, 0.17, 0.34].forEach((d, i) => {
      const o = c.createOscillator(), g = c.createGain(), t = at + d;
      o.type = "square"; o.frequency.setValueAtTime([2093, 2637, 3136][i], t);
      g.gain.setValueAtTime(0.0001, t); g.gain.exponentialRampToValueAtTime(1, t + 0.008); g.gain.exponentialRampToValueAtTime(0.0001, t + 0.15);
      o.connect(g); g.connect(dst); o.start(t); o.stop(t + 0.16);
    });
  }
  window.LoudSound = {
    unlock,
    // kind: "kitchen" — новый заказ (сирена + звонки), "ready" — заказ готов (звонки)
    play(kind) {
      const c = get(); if (!c) return;
      try {
        const dst = chain(c), t0 = c.currentTime + 0.02;
        if (kind === "kitchen") {
          siren(c, dst, t0, 1.5); bell(c, dst, t0 + 1.6); bell(c, dst, t0 + 2.2); siren(c, dst, t0 + 2.9, 1.0);
        } else {
          bell(c, dst, t0); bell(c, dst, t0 + 0.6); siren(c, dst, t0 + 1.2, 0.75); bell(c, dst, t0 + 2.1); bell(c, dst, t0 + 2.7);
        }
      } catch (e) {}
      if (navigator.vibrate) navigator.vibrate([400, 120, 400, 120, 400, 120, 400]);
    }
  };
})();
