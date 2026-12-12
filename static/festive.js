// Новогоднее оформление: снег, гирлянда, ёлка на карте, поздравление.
// Включается из настроек админки (или автоматически с 1 декабря по 15 января).
(function () {
  const reduce = window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;
  const isKitchen = location.pathname.startsWith("/kitchen");

  function garland() {
    const g = document.createElement("div");
    g.className = "ny-garland";
    g.setAttribute("aria-hidden", "true");
    const colors = ["#ff4d4d", "#ffd23f", "#3ddc84", "#4dabff", "#ff7ad9"];
    let h = "";
    for (let i = 0; i < 40; i++) h += `<i style="--c:${colors[i % colors.length]};--d:${(i % 5) * 0.3}s"></i>`;
    g.innerHTML = h;
    document.body.appendChild(g);
  }

  function snow() {
    const c = document.createElement("canvas");
    c.className = "ny-snow";
    c.setAttribute("aria-hidden", "true");
    document.body.appendChild(c);
    const ctx = c.getContext("2d");
    let W = 0, H = 0, flakes = [];
    const N = isKitchen ? 28 : 45;
    function size() {
      const dpr = Math.min(2, window.devicePixelRatio || 1);
      W = innerWidth; H = innerHeight;
      c.width = W * dpr; c.height = H * dpr; c.style.width = W + "px"; c.style.height = H + "px";
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }
    size(); addEventListener("resize", size);
    for (let i = 0; i < N; i++) flakes.push({ x: Math.random() * W, y: Math.random() * H, r: 1.2 + Math.random() * 2.8, s: 0.3 + Math.random() * 0.9, w: Math.random() * 6.28 });
    function draw() {
      ctx.clearRect(0, 0, W, H);
      ctx.fillStyle = "rgba(255,255,255,.92)";
      ctx.shadowColor = "rgba(70,110,160,.75)"; ctx.shadowBlur = 4;
      for (const f of flakes) {
        ctx.beginPath(); ctx.arc(f.x, f.y, f.r, 0, 6.283); ctx.fill();
      }
    }
    if (reduce) { draw(); return; }
    let last = 0;
    function tick(t) {
      if (!document.hidden && t - last > 33) { // ~30 кадров в секунду — бережём батарею
        last = t;
        for (const f of flakes) {
          f.y += f.s; f.w += 0.02; f.x += Math.sin(f.w) * 0.4;
          if (f.y > H + 5) { f.y = -5; f.x = Math.random() * W; }
        }
        draw();
      }
      requestAnimationFrame(tick);
    }
    requestAnimationFrame(tick);
  }

  function start() {
    document.documentElement.classList.add("newyear");
    garland();
    snow();
    const ny = document.getElementById("ny");
    if (ny) ny.classList.remove("hide");
  }

  const st = document.createElement("style");
  st.textContent = `
.ny-snow{position:fixed;inset:0;z-index:9990;pointer-events:none}
.ny-garland{position:fixed;left:0;right:0;top:0;height:14px;z-index:9991;pointer-events:none;display:flex;justify-content:space-around;align-items:flex-start;
  background:radial-gradient(ellipse 50% 8px at 50% 0,transparent 6px,#1f4d12 6px 7.5px,transparent 8px) 0 -2px/5% 14px repeat-x}
.ny-garland i{width:8px;height:11px;border-radius:50% 50% 45% 45%;margin-top:3px;background:var(--c);box-shadow:0 0 8px 2px var(--c);animation:nyb 1.6s ease-in-out infinite;animation-delay:var(--d)}
@keyframes nyb{0%,100%{opacity:1}50%{opacity:.35;box-shadow:none}}
@media (prefers-reduced-motion:reduce){.ny-garland i{animation:none}}
.ny-tree{position:absolute;pointer-events:none;font-size:clamp(26px,8vw,46px);line-height:1;filter:drop-shadow(0 3px 4px #0004)}
`;
  document.head.appendChild(st);

  fetch("/api/theme", { cache: "no-store" }).then(r => r.json()).then(t => {
    window.NEWYEAR = !!t.newyear;
    if (!t.newyear) return;
    if (document.body) start(); else document.addEventListener("DOMContentLoaded", start);
  }).catch(() => {});
})();
