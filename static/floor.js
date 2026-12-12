// Схема зала Chinor. Координаты в условных единицах поля 100 × 150.
// no — номер стола в базе (не менять у существующих!), name — как показывать.
window.FLOOR = {
  w: 100, h: 150,
  rooms: [
    { name: "Зал", x: 38, y: 0, w: 62, h: 90, kind: "hall" },
    { name: "Кухня", x: 2, y: 60, w: 34, h: 44, kind: "kitchen" },
    { name: "Коридор", x: 36, y: 90, w: 5, h: 60, kind: "corridor" }
  ],
  doors: [
    { x: 78, y: 0, w: 10, h: 1.6 }
  ],
  tables: [
    { no: 1,  name: "Большой стол", short: "1",  seats: 12, x: 42, y: 4,   w: 18, h: 36, kind: "long" },
    { no: 2,  name: "Стол 2",       short: "2",  seats: 6,  x: 40, y: 46,  w: 23, h: 12 },
    { no: 3,  name: "Стол 3",       short: "3",  seats: 6,  x: 40, y: 61,  w: 23, h: 12 },
    { no: 4,  name: "Стол 4",       short: "4",  seats: 6,  x: 40, y: 76,  w: 23, h: 12 },
    { no: 5,  name: "Стол 5",       short: "5",  seats: 6,  x: 75, y: 4,   w: 23, h: 13 },
    { no: 6,  name: "Стол 6",       short: "6",  seats: 6,  x: 75, y: 20,  w: 23, h: 13 },
    { no: 7,  name: "Стол 7",       short: "7",  seats: 6,  x: 75, y: 36,  w: 23, h: 13 },
    { no: 8,  name: "Стол 8",       short: "8",  seats: 6,  x: 75, y: 52,  w: 23, h: 13 },
    { no: 9,  name: "Стол 9",       short: "9",  seats: 6,  x: 75, y: 68,  w: 23, h: 13 },
    { no: 10, name: "Кабинка 1",    short: "К1", seats: 6,  x: 43, y: 93,  w: 33, h: 27, kind: "cabin" },
    { no: 11, name: "Кабинка 2",    short: "К2", seats: 6,  x: 43, y: 122, w: 33, h: 27, kind: "cabin" },
    { no: 12, name: "VIP-кабинка",  short: "VIP", seats: 8, x: 2,  y: 107, w: 33, h: 42, kind: "vip" }
  ]
};
window.tableName = function (no) {
  if (Number(no) > 900) return "С собой №" + (Number(no) - 900);
  const t = (window.FLOOR.tables || []).find(x => x.no === Number(no));
  return t ? t.name : "Стол " + no;
};
