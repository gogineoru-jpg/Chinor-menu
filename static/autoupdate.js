// Автообновление: когда на сервере новая версия программы, страница перезагружается сама,
// если в этот момент не открыто окно или выбор блюд.
(function () {
  let ver = null;
  function busy() {
    const open = id => { const e = document.getElementById(id); return e && !e.classList.contains("hide") && getComputedStyle(e).display !== "none"; };
    return open("dlg") || open("menuSheet") || open("modal") || open("sheet") ||
      (document.activeElement && /INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName));
  }
  async function check() {
    try {
      const r = await fetch("/health", { cache: "no-store" });
      const j = await r.json();
      if (ver === null) ver = j.version;
      else if (j.version && j.version !== ver && !busy()) {
        // кухня в обычном браузере после перезагрузки потребует нажать «Включить звук» — там не обновляем сами
        if (location.pathname.startsWith("/kitchen") && !window.ChinorNative) return;
        location.reload();
      }
    } catch (e) {}
  }
  check();
  setInterval(check, 60000);
})();
