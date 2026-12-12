// Печать счёта на Bluetooth-принтер 58 мм (ESC/POS) через приложение Chinor для Android.
// Счёт рисуется картинкой: так кириллица и узбекские буквы печатаются на любом принтере.
(function () {
  const W = 384; // 58 мм при 203 dpi
  const LOGO = new Image();
  LOGO.src = "/static/logo.jpg?v=3";

  const money = n => Number(n || 0).toLocaleString("ru-RU").replace(/ /g, " ");
  const T = s => (window.T ? window.T(s) : s);

  function wrap(ctx, text, maxW) {
    const words = String(text).split(" "), lines = [];
    let cur = "";
    for (const w of words) {
      const t = cur ? cur + " " + w : w;
      if (ctx.measureText(t).width > maxW && cur) { lines.push(cur); cur = w; } else cur = t;
    }
    if (cur) lines.push(cur);
    return lines;
  }

  // Рисует счёт. o — заказ из /api/orders/{id}, s — настройки кафе.
  function render(o, s) {
    const c = document.createElement("canvas");
    c.width = W; c.height = 3000;
    const x = c.getContext("2d");
    x.fillStyle = "#fff"; x.fillRect(0, 0, W, c.height);
    x.fillStyle = "#000"; x.textBaseline = "top";
    const F = (sz, b) => (x.font = `${b ? "bold " : ""}${sz}px Arial, sans-serif`);
    let y = 6, logoBox = null;

    if (LOGO.complete && LOGO.naturalWidth) {
      // обрезаем белые поля вокруг логотипа
      const nw = LOGO.naturalWidth, nh = LOGO.naturalHeight, t = document.createElement("canvas");
      t.width = nw; t.height = nh;
      const tc = t.getContext("2d"); tc.drawImage(LOGO, 0, 0);
      const d = tc.getImageData(0, 0, nw, nh).data;
      let top = 0, bot = nh - 1;
      const rowInk = r => { for (let i = 0; i < nw; i += 3) { const k = (r * nw + i) * 4; if (d[k] + d[k + 1] + d[k + 2] < 600) return true; } return false; };
      while (top < nh - 1 && !rowInk(top)) top++;
      while (bot > top && !rowInk(bot)) bot--;
      const sh = bot - top + 1, lw = 330, lh = Math.round(lw * sh / nw * 1.15);
      x.drawImage(LOGO, nw * 0.04, top, nw * 0.92, sh, (W - lw) / 2, y + 4, lw, lh);
      logoBox = [y, y + lh + 8];
      y += lh + 14;
    }
    const center = (t, sz, b) => { F(sz, b); for (const ln of wrap(x, t, W - 8)) { x.fillText(ln, (W - x.measureText(ln).width) / 2, y); y += sz + 4; } };
    const row = (l, r, sz, b) => {
      F(sz, b);
      const rw = x.measureText(r).width, lines = wrap(x, l, W - rw - 12);
      lines.forEach((ln, i) => { x.fillText(ln, 0, y); if (i === lines.length - 1) x.fillText(r, W - rw, y); y += sz + 5; });
    };
    const line = (dash) => { y += 4; x.fillRect(0, y, W, dash ? 1 : 2); if (dash) { x.fillStyle = "#fff"; for (let i = 0; i < W; i += 8) x.fillRect(i + 4, y, 4, 1); x.fillStyle = "#000"; } y += 8; };

    if (s.address) center(s.address, 18);
    if (s.phone) center(s.phone, 18);
    line();
    center(T("СЧЁТ") + " · " + (window.tableName ? window.tableName(o.table_no) : o.table_no), 26, true);
    F(18);
    const d = new Date();
    row(d.toLocaleDateString("ru-RU") + " " + d.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" }), "№ " + o.id, 18);
    row(T("Официант") + ": " + (o.waiter_name || ""), o.table_no > 900 ? "" : T("Гостей") + ": " + o.guests, 18);
    line(true);

    // одинаковые блюда из разных подач складываем
    const items = {};
    for (const l of o.items) {
      const k = l.name + "|" + l.price;
      items[k] = items[k] || { name: l.name, price: l.price, qty: 0 };
      items[k].qty += l.qty;
    }
    for (const it of Object.values(items)) {
      row(it.name, money(it.qty * it.price), 21, true);
      F(17); x.fillText(`${it.qty} × ${money(it.price)}`, 8, y); y += 23;
    }
    line(true);
    row(T("Блюда"), money(o.subtotal), 20);
    if (o.service) row(T("Обслуживание"), money(o.service), 20);
    if (o.takeaway) row(T("С собой"), "", 18);
    line();
    row(T("ИТОГО"), money(o.total) + " " + T("сум"), 30, true);
    if (o.status === "closed" && o.parts) {
      const P = { cash: "Наличные", card: "Терминал", transfer: "Перевод", debt: "В долг", comp: "Греф" };
      for (const [k, v] of Object.entries(o.parts)) if (v > 0) row(T(P[k]), money(v), 18);
    }
    line(true);
    center("Rahmat! Спасибо!", 22, true);
    center(T("Ждём вас снова"), 18);
    y += 10;

    // в чёрно-белое: логотип с растром, текст — порогом
    const h = Math.ceil(y);
    const img = x.getImageData(0, 0, W, h), p = img.data;
    const g = new Float32Array(W * h);
    for (let i = 0; i < W * h; i++) g[i] = p[i * 4] * 0.299 + p[i * 4 + 1] * 0.587 + p[i * 4 + 2] * 0.114;
    const bits = new Uint8Array(W * h);
    for (let yy = 0; yy < h; yy++) for (let xx = 0; xx < W; xx++) {
      const i = yy * W + xx, inLogo = logoBox && yy >= logoBox[0] && yy < logoBox[1];
      const v = g[i], nv = inLogo ? (v < 128 ? 0 : 255) : (v < 160 ? 0 : 255);
      bits[i] = nv === 0 ? 1 : 0;
      if (inLogo) { // Флойд — Стейнберг
        const e = v - nv;
        if (xx + 1 < W) g[i + 1] += e * 7 / 16;
        if (yy + 1 < h) { if (xx > 0) g[i + W - 1] += e * 3 / 16; g[i + W] += e * 5 / 16; if (xx + 1 < W) g[i + W + 1] += e / 16; }
      }
    }
    const prev = document.createElement("canvas");
    prev.width = W; prev.height = h;
    const pc = prev.getContext("2d"), pd = pc.createImageData(W, h);
    for (let i = 0; i < W * h; i++) { const v = bits[i] ? 0 : 255; pd.data[i * 4] = pd.data[i * 4 + 1] = pd.data[i * 4 + 2] = v; pd.data[i * 4 + 3] = 255; }
    pc.putImageData(pd, 0, 0);
    return { bits, h, preview: prev };
  }

  // Картинка → команды ESC/POS (GS v 0 полосами по 48 строк — подходит даже принтерам с маленьким буфером)
  function escpos(bits, h) {
    const bw = W / 8, out = [0x1B, 0x40];
    for (let y0 = 0; y0 < h; y0 += 48) {
      const bh = Math.min(48, h - y0);
      out.push(0x1D, 0x76, 0x30, 0x00, bw & 255, bw >> 8, bh & 255, bh >> 8);
      for (let y = y0; y < y0 + bh; y++) for (let b = 0; b < bw; b++) {
        let v = 0;
        for (let k = 0; k < 8; k++) if (bits[y * W + b * 8 + k]) v |= 0x80 >> k;
        out.push(v);
      }
    }
    out.push(0x1B, 0x64, 0x04); // прогон бумаги
    return new Uint8Array(out);
  }

  function b64(u8) {
    let s = "";
    for (let i = 0; i < u8.length; i += 0x8000) s += String.fromCharCode.apply(null, u8.subarray(i, i + 0x8000));
    return btoa(s);
  }

  window.ChinorPrint = {
    render,
    bytes(o, s) { const r = render(o, s); return escpos(r.bits, r.h); },
    send(address, o, s) {
      const data = b64(this.bytes(o, s));
      window.ChinorNative.printRaw(address, data);
    }
  };
})();
