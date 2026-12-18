"""
Chinor Milliy taomlari — рабочая программа кафе для сотрудников.

Роли:
  admin   — меню, цены, фото, сотрудники, отчёты, долги (логин admin, пароль из ADMIN_PASSWORD)
  waiter  — официант: открывает стол, отправляет заказ на кухню, закрывает счёт
  kitchen — экран кухни: видит новые заказы со звуком, отмечает «Готово»

Переменные окружения:
  DATABASE_URL    — PostgreSQL (без неё — локальный файл menu.db)
  ADMIN_PASSWORD  — пароль админа
  SECRET_KEY      — необязательно
  TZ_OFFSET       — смещение часового пояса в часах (по умолчанию 5 — Ташкент)
"""
import os, time, hmac, hashlib, secrets, json, gzip, base64, threading, urllib.request, urllib.parse, urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Depends, UploadFile, File
from fastapi.responses import FileResponse, Response, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import (create_engine, Column, Integer, String, Text, Boolean, DateTime,
                        LargeBinary, ForeignKey, select, delete, func, inspect, text, or_)
from sqlalchemy.orm import declarative_base, sessionmaker, Session

# ---------- настройки ----------
DB_URL = os.getenv("DATABASE_URL", "sqlite:///./menu.db")
if DB_URL.startswith("postgres://"):
    DB_URL = DB_URL.replace("postgres://", "postgresql://", 1)
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")
SECRET_KEY = os.getenv("SECRET_KEY") or hashlib.sha256(
    ("chinor-menu|" + ADMIN_PASSWORD + "|" + DB_URL).encode()).hexdigest()
TZ = timezone(timedelta(hours=float(os.getenv("TZ_OFFSET", "5"))))
TOKEN_DAYS = 30
MAX_PHOTO = 3 * 1024 * 1024
STATIC = Path(__file__).parent / "static"

engine = create_engine(DB_URL, pool_pre_ping=True,
                       connect_args={"check_same_thread": False} if DB_URL.startswith("sqlite") else {})
SessionLocal = sessionmaker(bind=engine, autoflush=False)
Base = declarative_base()


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)  # храним в UTC без зоны


def iso(dt):
    return (dt.replace(tzinfo=timezone.utc).isoformat()) if dt else None


# ---------- таблицы ----------
class Category(Base):
    __tablename__ = "menu_categories"
    id = Column(Integer, primary_key=True)
    name = Column(String(100), nullable=False)
    note = Column(String(200), default="")
    sort = Column(Integer, default=0)


class Item(Base):
    __tablename__ = "menu_items"
    id = Column(Integer, primary_key=True)
    category_id = Column(Integer, ForeignKey("menu_categories.id", ondelete="CASCADE"), nullable=False)
    name = Column(String(150), nullable=False)
    description = Column(Text, default="")
    weight = Column(String(50), default="")
    price = Column(Integer, default=0)
    cost = Column(Integer, default=0)  # себестоимость
    open_price = Column(Boolean, default=False)  # цену вводит официант (рыба на вес и т.п.)
    tags = Column(String(100), default="")
    available = Column(Boolean, default=True)
    photo_id = Column(Integer, nullable=True)
    sort = Column(Integer, default=0)


class Photo(Base):
    __tablename__ = "menu_photos"
    id = Column(Integer, primary_key=True)
    data = Column(LargeBinary, nullable=False)
    content_type = Column(String(50), default="image/jpeg")


class Setting(Base):
    __tablename__ = "menu_settings"
    key = Column(String(50), primary_key=True)
    value = Column(Text, default="")


class User(Base):
    __tablename__ = "staff_users"
    id = Column(Integer, primary_key=True)
    login = Column(String(50), unique=True, nullable=False)
    name = Column(String(100), nullable=False)
    role = Column(String(20), default="waiter")  # waiter / kitchen
    pw_hash = Column(String(200), nullable=False)
    active = Column(Boolean, default=True)


class Order(Base):
    __tablename__ = "orders"
    id = Column(Integer, primary_key=True)
    table_no = Column(Integer, nullable=False)
    guests = Column(Integer, default=1)
    waiter_id = Column(Integer, nullable=True)
    waiter_name = Column(String(100), default="")
    status = Column(String(20), default="open")  # open / closed / cancelled
    note = Column(Text, default="")
    created_at = Column(DateTime, default=now)
    closed_at = Column(DateTime, nullable=True)
    closed_by = Column(String(100), default="")
    payment = Column(String(20), default="")  # cash / card / transfer / debt
    subtotal = Column(Integer, default=0)
    service = Column(Integer, default=0)
    total = Column(Integer, default=0)
    waiter_earn = Column(Integer, default=0)
    pay_cash = Column(Integer, default=0)
    pay_card = Column(Integer, default=0)
    pay_transfer = Column(Integer, default=0)
    pay_debt = Column(Integer, default=0)
    pay_comp = Column(Integer, default=0)  # греф — за счёт заведения, уходит в расходы
    comp_name = Column(String(150), default="")
    takeaway = Column(Boolean, default=False)  # с собой: без обслуживания и без % официанта
    debt_name = Column(String(150), default="")
    debt_phone = Column(String(50), default="")
    debt_paid = Column(Integer, default=0)
    debt_closed_at = Column(DateTime, nullable=True)


class OrderItem(Base):
    __tablename__ = "order_items"
    id = Column(Integer, primary_key=True)
    order_id = Column(Integer, ForeignKey("orders.id", ondelete="CASCADE"), nullable=False)
    ticket_id = Column(Integer, nullable=True)
    item_id = Column(Integer, nullable=True)
    name = Column(String(150), nullable=False)
    price = Column(Integer, default=0)
    cost = Column(Integer, default=0)  # себестоимость на момент заказа
    qty = Column(Integer, default=1)
    comment = Column(String(200), default="")


class Ticket(Base):
    __tablename__ = "kitchen_tickets"
    id = Column(Integer, primary_key=True)
    order_id = Column(Integer, ForeignKey("orders.id", ondelete="CASCADE"), nullable=False)
    table_no = Column(Integer, nullable=False)
    waiter_name = Column(String(100), default="")
    note = Column(Text, default="")
    status = Column(String(20), default="new")  # new / done / cancelled
    created_at = Column(DateTime, default=now)
    done_at = Column(DateTime, nullable=True)


class Employee(Base):
    __tablename__ = "employees"
    id = Column(Integer, primary_key=True)
    name = Column(String(100), nullable=False)
    position = Column(String(100), default="")
    kind = Column(String(20), default="salary")  # salary — оклад, percent — официант (10%)
    salary = Column(Integer, default=0)
    user_id = Column(Integer, nullable=True)  # логин официанта для расчёта 10%
    phone = Column(String(50), default="")
    active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=now)


class PayEntry(Base):
    __tablename__ = "pay_entries"
    id = Column(Integer, primary_key=True)
    employee_id = Column(Integer, ForeignKey("employees.id", ondelete="CASCADE"), nullable=False)
    day = Column(String(10), nullable=False)  # ГГГГ-ММ-ДД по местному времени
    amount = Column(Integer, nullable=False)
    kind = Column(String(20), default="advance")  # advance — аванс, salary — выдача зарплаты, bonus — премия, fine — штраф
    comment = Column(String(200), default="")
    created_at = Column(DateTime, default=now)


class Reservation(Base):
    __tablename__ = "reservations"
    id = Column(Integer, primary_key=True)
    table_no = Column(Integer, nullable=False)
    day = Column(String(10), nullable=False)        # ГГГГ-ММ-ДД
    time_from = Column(String(5), nullable=False)   # ЧЧ:ММ
    time_to = Column(String(5), nullable=False)
    name = Column(String(150), nullable=False)
    phone = Column(String(50), default="")
    guests = Column(Integer, default=1)
    prepay = Column(Integer, default=0)
    note = Column(String(300), default="")
    status = Column(String(20), default="active")   # active / arrived / cancelled
    created_by = Column(String(100), default="")
    created_at = Column(DateTime, default=now)


DEFAULT_SETTINGS = {
    "name": "Chinor Milliy taomlari",
    "subtitle": "Национальная узбекская кухня",
    "address": "",
    "phone": "",
    "hours": "",
    "service": "10",
    "tables": "15",
    "waiter_pct": "10",
    "single_fee": "2000",  # один гость за столом: обслуживание фиксированной суммой
    "newyear": "auto",  # auto — с 1 декабря по 15 января, 1 — всегда, 0 — выключено
    "footer": "",
}

SAMPLE = [
    ("Горячие блюда", "", [
        ("Плов ташкентский", "Рис девзира, баранина, жёлтая морковь", "400 г", 55000, "hit"),
        ("Лагман жареный", "Тянутая лапша, говядина, овощи", "380 г", 48000, ""),
        ("Шашлык из баранины", "Корейка на мангале", "200 г", 42000, "hit"),
        ("Манты", "5 штук", "350 г", 38000, ""),
    ]),
    ("Супы", "", [
        ("Шурпа", "Баранина, нут, овощи", "400 мл", 35000, ""),
        ("Мастава", "Рисовый суп с говядиной", "400 мл", 32000, ""),
    ]),
    ("Салаты", "", [
        ("Ачичук", "Помидоры, лук, острый перец", "250 г", 18000, "veg,hot"),
        ("Салат «Ташкент»", "Редька, говядина, яйцо", "250 г", 32000, ""),
    ]),
    ("Выпечка", "", [
        ("Лепёшка", "", "1 шт", 6000, ""),
        ("Самса", "", "1 шт", 12000, ""),
    ]),
    ("Напитки", "", [
        ("Чай зелёный", "Чайник", "800 мл", 8000, ""),
        ("Компот", "", "1 л", 20000, ""),
    ]),
]


def migrate():
    """Добавляет новые колонки в уже существующие таблицы."""
    ins = inspect(engine)
    cols = {c["name"] for c in ins.get_columns("orders")}
    with engine.begin() as con:
        for tbl in ("menu_items", "order_items"):
            if "cost" not in {c["name"] for c in ins.get_columns(tbl)}:
                con.execute(text(f"ALTER TABLE {tbl} ADD COLUMN cost INTEGER DEFAULT 0"))
        for col in ("waiter_earn", "pay_cash", "pay_card", "pay_transfer", "pay_debt", "pay_comp"):
            if col not in cols:
                con.execute(text(f"ALTER TABLE orders ADD COLUMN {col} INTEGER DEFAULT 0"))
        if "takeaway" not in cols:
            con.execute(text("ALTER TABLE orders ADD COLUMN takeaway BOOLEAN DEFAULT FALSE"))
        if "comp_name" not in cols:
            con.execute(text("ALTER TABLE orders ADD COLUMN comp_name VARCHAR(150) DEFAULT ''"))
        if "open_price" not in {c["name"] for c in ins.get_columns("menu_items")}:
            con.execute(text("ALTER TABLE menu_items ADD COLUMN open_price BOOLEAN DEFAULT FALSE"))


def load_menu(db):
    """Один раз заменяет всё меню на меню из menu_data.py (по MENU_VERSION)."""
    from menu_data import MENU_VERSION, MENU
    cur = db.get(Setting, "menu_version")
    if cur and cur.value == MENU_VERSION:
        return
    photo_ids = [i.photo_id for i in db.scalars(select(Item)) if i.photo_id]
    db.execute(delete(Item))
    db.execute(delete(Category))
    if photo_ids:
        db.execute(delete(Photo).where(Photo.id.in_(photo_ids)))
    for ci, (cname, note, items) in enumerate(MENU):
        c = Category(name=cname, note=note, sort=ci)
        db.add(c)
        db.flush()
        for ii, (n, p) in enumerate(items):
            db.add(Item(category_id=c.id, name=n, price=p, sort=ii))
    if cur:
        cur.value = MENU_VERSION
    else:
        db.add(Setting(key="menu_version", value=MENU_VERSION))
    db.commit()


def init_db():
    Base.metadata.create_all(engine)
    migrate()
    with SessionLocal() as db:
        for k, v in DEFAULT_SETTINGS.items():
            if db.get(Setting, k) is None:
                db.add(Setting(key=k, value=v))
        db.commit()
        load_menu(db)
        if db.get(Setting, "fish_open_v1") is None:
            # рыба на вес (толстолоб, сазан): цену вписывает официант
            for it in db.scalars(select(Item)):
                n = (it.name or "").lower()
                if "толстолоб" in n or "толсталоб" in n or "сазан" in n:
                    it.open_price = True
            db.add(Setting(key="fish_open_v1", value="1"))
            db.commit()
        if db.get(Setting, "fix_admin_earn") is None:
            db.execute(text("UPDATE orders SET waiter_earn = 0 WHERE waiter_id = 0 OR waiter_id IS NULL"))
            db.add(Setting(key="fix_admin_earn", value="1"))
            db.commit()


app = FastAPI(title="Chinor")
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.on_event("startup")
def _startup():
    init_db()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def setting(db, key, default=""):
    s = db.get(Setting, key)
    return s.value if s and s.value is not None else default


# ---------- пароли и вход ----------
def hash_pw(pw: str) -> str:
    salt = secrets.token_hex(8)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 120_000).hex()
    return f"{salt}${h}"


def check_pw(pw: str, stored: str) -> bool:
    try:
        salt, h = stored.split("$", 1)
        return hmac.compare_digest(h, hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 120_000).hex())
    except Exception:
        return False


def make_token(uid: int, role: str) -> str:
    exp = int(time.time()) + TOKEN_DAYS * 86400
    body = f"{uid}.{role}.{exp}"
    sig = hmac.new(SECRET_KEY.encode(), body.encode(), hashlib.sha256).hexdigest()
    return f"{body}.{sig}"


def read_token(token: str):
    try:
        uid, role, exp, sig = token.split(".")
        good = hmac.new(SECRET_KEY.encode(), f"{uid}.{role}.{exp}".encode(), hashlib.sha256).hexdigest()
        if hmac.compare_digest(sig, good) and int(exp) > time.time():
            return int(uid), role
    except Exception:
        pass
    return None


class Me:
    def __init__(self, uid, role, name):
        self.id, self.role, self.name = uid, role, name


def current(request: Request, db: Session = Depends(get_db)) -> Me:
    auth = request.headers.get("Authorization", "")
    t = read_token(auth[7:]) if auth.startswith("Bearer ") else None
    if not t:
        raise HTTPException(401, "Нужно войти")
    uid, role = t
    if role == "admin":
        return Me(0, "admin", "Админ")
    u = db.get(User, uid)
    if not u or not u.active or u.role != role:
        raise HTTPException(401, "Доступ закрыт")
    return Me(u.id, u.role, u.name)


def need(*roles):
    def dep(me: Me = Depends(current)):
        if me.role not in roles:
            raise HTTPException(403, "Нет доступа")
        return me
    return dep


admin_only = need("admin")
staff = need("admin", "waiter")
kitchen = need("admin", "kitchen", "waiter")

_attempts: dict = {}


class LoginIn(BaseModel):
    login: str
    password: str


@app.post("/api/login")
def login(data: LoginIn, request: Request, db: Session = Depends(get_db)):
    ip = request.client.host if request.client else "?"
    t0 = time.time()
    tries = [t for t in _attempts.get(ip, []) if t0 - t < 600]
    if len(tries) >= 10:
        raise HTTPException(429, "Слишком много попыток. Подождите 10 минут.")
    lg = data.login.strip().lower()
    if lg == "admin":
        if not ADMIN_PASSWORD:
            raise HTTPException(500, "На сервере не задан ADMIN_PASSWORD")
        if hmac.compare_digest(data.password, ADMIN_PASSWORD):
            _attempts.pop(ip, None)
            return {"token": make_token(0, "admin"), "role": "admin", "name": "Админ"}
    else:
        u = db.scalar(select(User).where(func.lower(User.login) == lg))
        if u and u.active and check_pw(data.password, u.pw_hash):
            _attempts.pop(ip, None)
            return {"token": make_token(u.id, u.role), "role": u.role, "name": u.name}
    tries.append(t0)
    _attempts[ip] = tries
    raise HTTPException(401, "Неверный логин или пароль")


@app.get("/api/me")
def me_info(me: Me = Depends(current)):
    return {"id": me.id, "role": me.role, "name": me.name}


# ---------- меню ----------
def item_dict(i: Item):
    return {"id": i.id, "category_id": i.category_id, "name": i.name, "description": i.description or "",
            "weight": i.weight or "", "price": i.price or 0, "cost": i.cost or 0, "open_price": bool(i.open_price),
            "tags": [t for t in (i.tags or "").split(",") if t],
            "available": bool(i.available), "photo_id": i.photo_id, "sort": i.sort or 0}


@app.get("/api/menu")
def menu(db: Session = Depends(get_db), me: Me = Depends(current)):
    settings = {s.key: s.value for s in db.scalars(select(Setting))}
    cats = db.scalars(select(Category).order_by(Category.sort, Category.id)).all()
    items = db.scalars(select(Item).order_by(Item.sort, Item.id)).all()
    return JSONResponse({
        "settings": settings,
        "categories": [{"id": c.id, "name": c.name, "note": c.note or "", "sort": c.sort or 0} for c in cats],
        "items": [item_dict(i) if me.role == "admin" else {k: v for k, v in item_dict(i).items() if k != "cost"}
                  for i in items],
    }, headers={"Cache-Control": "no-store"})


@app.get("/img/{photo_id}")
def photo(photo_id: int, db: Session = Depends(get_db)):
    p = db.get(Photo, photo_id)
    if not p:
        raise HTTPException(404)
    return Response(p.data, media_type=p.content_type,
                    headers={"Cache-Control": "public, max-age=31536000, immutable"})


@app.put("/api/admin/settings", dependencies=[Depends(admin_only)])
def save_settings(data: dict, db: Session = Depends(get_db)):
    for k, v in data.items():
        if k not in DEFAULT_SETTINGS:
            continue
        s = db.get(Setting, k)
        if s is None:
            db.add(Setting(key=k, value=str(v)[:500]))
        else:
            s.value = str(v)[:500]
    db.commit()
    return {"ok": True}


class CatIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    note: str = ""
    sort: int = 0


@app.post("/api/admin/categories", dependencies=[Depends(admin_only)])
def add_cat(data: CatIn, db: Session = Depends(get_db)):
    c = Category(**data.model_dump())
    db.add(c)
    db.commit()
    return {"id": c.id}


@app.put("/api/admin/categories/{cid}", dependencies=[Depends(admin_only)])
def edit_cat(cid: int, data: CatIn, db: Session = Depends(get_db)):
    c = db.get(Category, cid)
    if not c:
        raise HTTPException(404)
    for k, v in data.model_dump().items():
        setattr(c, k, v)
    db.commit()
    return {"ok": True}


@app.delete("/api/admin/categories/{cid}", dependencies=[Depends(admin_only)])
def del_cat(cid: int, db: Session = Depends(get_db)):
    c = db.get(Category, cid)
    if not c:
        raise HTTPException(404)
    if db.scalar(select(func.count(Item.id)).where(Item.category_id == cid)):
        raise HTTPException(400, "Сначала удалите или перенесите блюда из этой категории")
    db.delete(c)
    db.commit()
    return {"ok": True}


class ItemIn(BaseModel):
    category_id: int
    name: str = Field(min_length=1, max_length=150)
    description: str = ""
    weight: str = ""
    price: int = Field(ge=0)
    cost: int = Field(default=0, ge=0)
    open_price: bool = False
    tags: list[str] = []
    available: bool = True
    photo_id: int | None = None
    sort: int = 0


def _apply(i: Item, data: ItemIn, db: Session):
    if not db.get(Category, data.category_id):
        raise HTTPException(400, "Категория не найдена")
    old_photo = i.photo_id
    d = data.model_dump()
    d["tags"] = ",".join(t for t in data.tags if t in ("hit", "veg", "hot", "new"))
    for k, v in d.items():
        setattr(i, k, v)
    if old_photo and old_photo != i.photo_id:
        db.execute(delete(Photo).where(Photo.id == old_photo))


@app.post("/api/admin/items", dependencies=[Depends(admin_only)])
def add_item(data: ItemIn, db: Session = Depends(get_db)):
    i = Item()
    _apply(i, data, db)
    db.add(i)
    db.commit()
    return item_dict(i)


@app.put("/api/admin/items/{iid}", dependencies=[Depends(admin_only)])
def edit_item(iid: int, data: ItemIn, db: Session = Depends(get_db)):
    i = db.get(Item, iid)
    if not i:
        raise HTTPException(404)
    _apply(i, data, db)
    db.commit()
    return item_dict(i)


class PatchIn(BaseModel):
    price: int | None = Field(default=None, ge=0)
    cost: int | None = Field(default=None, ge=0)
    available: bool | None = None
    open_price: bool | None = None


@app.patch("/api/admin/items/{iid}", dependencies=[Depends(admin_only)])
def patch_item(iid: int, data: PatchIn, db: Session = Depends(get_db)):
    i = db.get(Item, iid)
    if not i:
        raise HTTPException(404)
    if data.price is not None:
        i.price = data.price
    if data.cost is not None:
        i.cost = data.cost
    if data.available is not None:
        i.available = data.available
    if data.open_price is not None:
        i.open_price = data.open_price
    db.commit()
    return item_dict(i)


@app.delete("/api/admin/items/{iid}", dependencies=[Depends(admin_only)])
def del_item(iid: int, db: Session = Depends(get_db)):
    i = db.get(Item, iid)
    if not i:
        raise HTTPException(404)
    if i.photo_id:
        db.execute(delete(Photo).where(Photo.id == i.photo_id))
    db.delete(i)
    db.commit()
    return {"ok": True}


@app.post("/api/admin/photo", dependencies=[Depends(admin_only)])
async def upload_photo(file: UploadFile = File(...), db: Session = Depends(get_db)):
    if file.content_type not in ("image/jpeg", "image/png", "image/webp"):
        raise HTTPException(400, "Нужна картинка JPG, PNG или WebP")
    data = await file.read()
    if len(data) > MAX_PHOTO:
        raise HTTPException(400, "Фото больше 3 МБ")
    p = Photo(data=data, content_type=file.content_type)
    db.add(p)
    db.commit()
    return {"id": p.id}


# ---------- сотрудники ----------
class UserIn(BaseModel):
    login: str = Field(min_length=2, max_length=50, pattern=r"^[A-Za-z0-9_.-]+$")
    name: str = Field(min_length=1, max_length=100)
    role: str = Field(pattern=r"^(waiter|kitchen)$")
    password: str = ""
    active: bool = True


def user_dict(u: User):
    return {"id": u.id, "login": u.login, "name": u.name, "role": u.role, "active": u.active}


@app.get("/api/admin/users", dependencies=[Depends(admin_only)])
def users(db: Session = Depends(get_db)):
    return [user_dict(u) for u in db.scalars(select(User).order_by(User.role, User.name))]


@app.post("/api/admin/users", dependencies=[Depends(admin_only)])
def add_user(data: UserIn, db: Session = Depends(get_db)):
    if data.login.lower() == "admin":
        raise HTTPException(400, "Логин admin занят")
    if len(data.password) < 4:
        raise HTTPException(400, "Пароль — минимум 4 символа")
    if db.scalar(select(User).where(func.lower(User.login) == data.login.lower())):
        raise HTTPException(400, "Такой логин уже есть")
    u = User(login=data.login, name=data.name, role=data.role, active=data.active, pw_hash=hash_pw(data.password))
    db.add(u)
    db.commit()
    return user_dict(u)


@app.put("/api/admin/users/{uid}", dependencies=[Depends(admin_only)])
def edit_user(uid: int, data: UserIn, db: Session = Depends(get_db)):
    u = db.get(User, uid)
    if not u:
        raise HTTPException(404)
    other = db.scalar(select(User).where(func.lower(User.login) == data.login.lower(), User.id != uid))
    if other or data.login.lower() == "admin":
        raise HTTPException(400, "Такой логин уже есть")
    u.login, u.name, u.role, u.active = data.login, data.name, data.role, data.active
    if data.password:
        if len(data.password) < 4:
            raise HTTPException(400, "Пароль — минимум 4 символа")
        u.pw_hash = hash_pw(data.password)
    db.commit()
    return user_dict(u)


@app.delete("/api/admin/users/{uid}", dependencies=[Depends(admin_only)])
def del_user(uid: int, db: Session = Depends(get_db)):
    u = db.get(User, uid)
    if not u:
        raise HTTPException(404)
    db.delete(u)
    db.commit()
    return {"ok": True}


# ---------- заказы ----------
def order_items(db, oid):
    return db.scalars(select(OrderItem).where(OrderItem.order_id == oid).order_by(OrderItem.id)).all()


TAKEAWAY_BASE = 900  # номера 901, 902… — заказы с собой


def single_fee(db):
    """Обслуживание для стола с одним гостем — фиксированная сумма вместо процента."""
    try:
        return max(0, int(float(setting(db, "single_fee", "2000") or 0)))
    except ValueError:
        return 0


def calc(db, o: Order):
    sub = sum(i.price * i.qty for i in order_items(db, o.id))
    if o.takeaway or not sub:
        svc = 0
    elif (o.guests or 1) == 1:
        svc = single_fee(db)
    else:
        svc = round(sub * float(setting(db, "service", "0") or 0) / 100)
    return sub, svc, sub + svc


def parts(o: Order):
    """Как оплачен счёт: {'cash':…, 'card':…, 'transfer':…, 'debt':…}."""
    p = {"cash": o.pay_cash or 0, "card": o.pay_card or 0, "transfer": o.pay_transfer or 0, "debt": o.pay_debt or 0,
         "comp": o.pay_comp or 0}
    if not any(p.values()) and o.payment in p and o.status == "closed":
        p[o.payment] = o.total  # старые заказы, закрытые одной оплатой
    return p


def debt_amount(o: Order):
    return parts(o)["debt"]


def order_dict(db, o: Order, full=True):
    sub, svc, tot = calc(db, o) if o.status == "open" else (o.subtotal, o.service, o.total)
    d = {"id": o.id, "table_no": o.table_no, "guests": o.guests, "waiter_name": o.waiter_name, "waiter_id": o.waiter_id, "takeaway": bool(o.takeaway),
         "status": o.status, "note": o.note or "", "created_at": iso(o.created_at), "closed_at": iso(o.closed_at),
         "payment": o.payment, "subtotal": sub, "service": svc, "total": tot,
         "debt_name": o.debt_name, "debt_phone": o.debt_phone, "debt_paid": o.debt_paid or 0,
         "closed_by": o.closed_by, "waiter_earn": o.waiter_earn or 0, "parts": parts(o), "comp_name": o.comp_name or ""}
    if full:
        d["items"] = [{"id": i.id, "item_id": i.item_id, "name": i.name, "price": i.price, "qty": i.qty,
                       "comment": i.comment, "ticket_id": i.ticket_id} for i in order_items(db, o.id)]
        d["tickets"] = [{"id": t.id, "status": t.status, "created_at": iso(t.created_at), "done_at": iso(t.done_at)}
                        for t in db.scalars(select(Ticket).where(Ticket.order_id == o.id).order_by(Ticket.id))]
    return d


@app.get("/api/tables")
def tables(db: Session = Depends(get_db), me: Me = Depends(staff)):
    n = int(setting(db, "tables", "15") or 15)
    opened = db.scalars(select(Order).where(Order.status == "open")).all()
    by_table = {}
    for o in opened:
        sub, svc, tot = calc(db, o)
        tk = db.scalars(select(Ticket).where(Ticket.order_id == o.id)).all()
        by_table[o.table_no] = {"order_id": o.id, "guests": o.guests, "total": tot, "waiter_name": o.waiter_name,
                                "waiter_id": o.waiter_id or 0, "takeaway": bool(o.takeaway),
                                "created_at": iso(o.created_at),
                                "cooking": sum(1 for t in tk if t.status == "new"),
                                "ready": sum(1 for t in tk if t.status == "done")}
    today = local_today()
    res = {}
    for r in db.scalars(select(Reservation).where(Reservation.day == today, Reservation.status == "active")
                        .order_by(Reservation.time_from)):
        res.setdefault(str(r.table_no), []).append(res_dict(r))
    return {"count": n, "open": {str(k): v for k, v in by_table.items()}, "res": res,
            "now": datetime.now(TZ).strftime("%H:%M")}


class OpenIn(BaseModel):
    table_no: int = Field(default=0, ge=0, le=999)
    guests: int = Field(default=1, ge=1, le=200)
    takeaway: bool = False


@app.post("/api/orders")
def open_order(data: OpenIn, db: Session = Depends(get_db), me: Me = Depends(staff)):
    if data.takeaway:
        busy = set(db.scalars(select(Order.table_no).where(Order.status == "open", Order.table_no > TAKEAWAY_BASE)))
        no = next(n for n in range(TAKEAWAY_BASE + 1, 1000) if n not in busy)
        o = Order(table_no=no, guests=data.guests, waiter_id=me.id, waiter_name=me.name, takeaway=True)
        db.add(o)
        db.commit()
        return order_dict(db, o)
    if not 1 <= data.table_no <= TAKEAWAY_BASE:
        raise HTTPException(400, "Выберите стол")
    ex = db.scalar(select(Order).where(Order.status == "open", Order.table_no == data.table_no))
    if ex:
        return order_dict(db, ex)
    o = Order(table_no=data.table_no, guests=data.guests, waiter_id=me.id, waiter_name=me.name)
    db.add(o)
    db.commit()
    return order_dict(db, o)


@app.get("/api/orders/{oid}")
def get_order(oid: int, db: Session = Depends(get_db), me: Me = Depends(staff)):
    o = db.get(Order, oid)
    if not o:
        raise HTTPException(404, "Заказ не найден")
    return order_dict(db, o)


class OrderPatch(BaseModel):
    guests: int | None = Field(default=None, ge=1, le=200)
    table_no: int | None = Field(default=None, ge=1, le=500)
    note: str | None = None
    takeaway: bool | None = None


@app.patch("/api/orders/{oid}")
def patch_order(oid: int, data: OrderPatch, db: Session = Depends(get_db), me: Me = Depends(staff)):
    o = db.get(Order, oid)
    if not o or o.status != "open":
        raise HTTPException(400, "Заказ уже закрыт")
    if data.table_no and data.table_no != o.table_no:
        if db.scalar(select(Order).where(Order.status == "open", Order.table_no == data.table_no)):
            raise HTTPException(400, "Этот стол уже занят")
        o.table_no = data.table_no
        for t in db.scalars(select(Ticket).where(Ticket.order_id == o.id)):
            t.table_no = data.table_no
    if data.guests:
        o.guests = data.guests
    if data.takeaway is not None:
        o.takeaway = data.takeaway
    if data.note is not None:
        o.note = data.note[:500]
    db.commit()
    return order_dict(db, o)


class SendLine(BaseModel):
    item_id: int
    qty: int = Field(ge=1, le=100)
    comment: str = ""
    price: int | None = Field(default=None, ge=1, le=100_000_000)  # для блюд с ручной ценой


class SendIn(BaseModel):
    lines: list[SendLine] = Field(min_length=1)
    note: str = ""


@app.post("/api/orders/{oid}/send")
def send_to_kitchen(oid: int, data: SendIn, db: Session = Depends(get_db), me: Me = Depends(staff)):
    o = db.get(Order, oid)
    if not o or o.status != "open":
        raise HTTPException(400, "Заказ уже закрыт")
    t = Ticket(order_id=o.id, table_no=o.table_no, waiter_name=me.name, note=data.note[:300])
    db.add(t)
    db.flush()
    for ln in data.lines:
        it = db.get(Item, ln.item_id)
        if not it:
            raise HTTPException(400, "Блюдо не найдено")
        price, cost = it.price, it.cost or 0
        if it.open_price:
            if not ln.price:
                raise HTTPException(400, f"Впишите цену для «{it.name}»")
            # себестоимость пересчитываем пропорционально цене (себестоимость в меню — за ту же единицу, что и цена)
            cost = round((it.cost or 0) * ln.price / it.price) if it.price else 0
            price = ln.price
        db.add(OrderItem(order_id=o.id, ticket_id=t.id, item_id=it.id, name=it.name, price=price,
                         cost=cost, qty=ln.qty, comment=ln.comment[:200]))
    db.commit()
    return order_dict(db, o)


@app.delete("/api/orders/{oid}/items/{line_id}")
def remove_line(oid: int, line_id: int, db: Session = Depends(get_db), me: Me = Depends(staff)):
    if me.role != "admin":
        raise HTTPException(403, "Удалять блюда из заказа может только админ")
    o = db.get(Order, oid)
    ln = db.get(OrderItem, line_id)
    if not o or o.status != "open" or not ln or ln.order_id != oid:
        raise HTTPException(400, "Нельзя удалить")
    if ln.qty > 1:
        ln.qty -= 1
    else:
        db.delete(ln)
    db.commit()
    return order_dict(db, o)


class CloseIn(BaseModel):
    comp: bool = False
    comp_name: str = ""
    cash: int = Field(default=0, ge=0)
    card: int = Field(default=0, ge=0)
    transfer: int = Field(default=0, ge=0)
    debt_name: str = ""
    debt_phone: str = ""


@app.post("/api/orders/{oid}/close")
def close_order(oid: int, data: CloseIn, db: Session = Depends(get_db), me: Me = Depends(staff)):
    o = db.get(Order, oid)
    if not o or o.status != "open":
        raise HTTPException(400, "Заказ уже закрыт")
    if me.role != "admin" and o.waiter_id != me.id:
        raise HTTPException(403, "Закрыть счёт может только официант этого стола или админ")
    if not order_items(db, o.id):
        raise HTTPException(400, "В заказе нет блюд — его можно только отменить")
    sub, svc, tot = calc(db, o)
    if data.comp:
        if me.role != "admin":
            raise HTTPException(403, "Греф может закрыть только админ")
        if not data.comp_name.strip():
            raise HTTPException(400, "Укажите, кому был греф")
        o.subtotal, o.service, o.total = sub, 0, sub
        o.waiter_earn = 0
        o.pay_cash = o.pay_card = o.pay_transfer = o.pay_debt = 0
        o.pay_comp, o.comp_name = sub, data.comp_name.strip()[:150]
        o.payment, o.status, o.closed_at, o.closed_by = "comp", "closed", now(), me.name
        for t in db.scalars(select(Ticket).where(Ticket.order_id == o.id, Ticket.status == "new")):
            t.status, t.done_at = "done", now()
        db.commit()
        return order_dict(db, o)
    paid = data.cash + data.card + data.transfer
    if paid > tot:
        raise HTTPException(400, "Сумма оплат больше счёта")
    debt = tot - paid
    if debt > 0 and not data.debt_name.strip():
        raise HTTPException(400, "Укажите, на кого записать долг")
    o.subtotal, o.service, o.total = sub, svc, tot
    # админ — не официант: за столы, которые открыл админ, процент не начисляется
    if not o.waiter_id or o.takeaway:
        o.waiter_earn = 0
    elif (o.guests or 1) == 1:
        o.waiter_earn = svc  # один гость: официант получает фиксированную плату за обслуживание, а не процент
    else:
        o.waiter_earn = round(sub * float(setting(db, "waiter_pct", "10") or 0) / 100)
    o.pay_cash, o.pay_card, o.pay_transfer, o.pay_debt = data.cash, data.card, data.transfer, debt
    used = [k for k, v in (("cash", data.cash), ("card", data.card), ("transfer", data.transfer), ("debt", debt)) if v > 0]
    o.payment = used[0] if len(used) == 1 else "mixed"
    o.status = "closed"
    o.closed_at = now()
    o.closed_by = me.name
    if debt > 0:
        o.debt_name, o.debt_phone = data.debt_name.strip()[:150], data.debt_phone.strip()[:50]
    for t in db.scalars(select(Ticket).where(Ticket.order_id == o.id, Ticket.status == "new")):
        t.status, t.done_at = "done", now()
    db.commit()
    return order_dict(db, o)


@app.post("/api/orders/{oid}/cancel")
def cancel_order(oid: int, db: Session = Depends(get_db), me: Me = Depends(staff)):
    o = db.get(Order, oid)
    if not o or o.status != "open":
        raise HTTPException(400, "Заказ уже закрыт")
    if order_items(db, o.id) and me.role != "admin":
        raise HTTPException(403, "Заказ с блюдами может отменить только админ")
    if me.role != "admin" and o.waiter_id != me.id:
        raise HTTPException(403, "Это стол другого официанта")
    o.status, o.closed_at, o.closed_by = "cancelled", now(), me.name
    for t in db.scalars(select(Ticket).where(Ticket.order_id == o.id, Ticket.status == "new")):
        t.status = "cancelled"
    db.commit()
    return {"ok": True}


@app.get("/api/orders")
def list_orders(day: str = "", db: Session = Depends(get_db), me: Me = Depends(staff)):
    start, end = day_range(day or local_today(), day or local_today())
    q = select(Order).where(Order.created_at >= start, Order.created_at < end).order_by(Order.id.desc())
    return [order_dict(db, o, full=True) for o in db.scalars(q)]


@app.get("/api/my/today")
def my_today(db: Session = Depends(get_db), me: Me = Depends(staff)):
    start, end = day_range(local_today(), local_today())
    q = select(Order).where(Order.status == "closed", Order.closed_at >= start, Order.closed_at < end)
    if me.role == "waiter":
        q = q.where(Order.waiter_id == me.id)
    os_ = db.scalars(q).all()
    return {"orders": len(os_), "guests": sum(o.guests or 0 for o in os_), "total": sum(o.total for o in os_),
            "earn": sum(o.waiter_earn or 0 for o in os_), "pct": setting(db, "waiter_pct", "10")}


# ---------- кухня ----------
@app.get("/api/kitchen")
def kitchen_list(db: Session = Depends(get_db), me: Me = Depends(kitchen)):
    since = now() - timedelta(minutes=40)
    q = select(Ticket).where((Ticket.status == "new") | ((Ticket.status == "done") & (Ticket.done_at >= since)))
    out = []
    for t in db.scalars(q.order_by(Ticket.id)):
        lines = db.scalars(select(OrderItem).where(OrderItem.ticket_id == t.id).order_by(OrderItem.id)).all()
        o = db.get(Order, t.order_id)
        out.append({"id": t.id, "table_no": t.table_no, "waiter_name": t.waiter_name, "note": t.note,
                    "status": t.status, "created_at": iso(t.created_at), "done_at": iso(t.done_at),
                    "guests": o.guests if o else None, "takeaway": bool(o.takeaway) if o else False,
                    "lines": [{"name": l.name, "qty": l.qty, "comment": l.comment} for l in lines]})
    return {"server_time": iso(now()), "tickets": out}


@app.post("/api/kitchen/{tid}/done")
def ticket_done(tid: int, db: Session = Depends(get_db), me: Me = Depends(kitchen)):
    t = db.get(Ticket, tid)
    if not t:
        raise HTTPException(404)
    t.status, t.done_at = "done", now()
    db.commit()
    return {"ok": True}


@app.post("/api/kitchen/{tid}/undo")
def ticket_undo(tid: int, db: Session = Depends(get_db), me: Me = Depends(kitchen)):
    t = db.get(Ticket, tid)
    if not t:
        raise HTTPException(404)
    t.status, t.done_at = "new", None
    db.commit()
    return {"ok": True}


# ---------- удаление заказов (только админ) ----------
def _delete_orders(db, ids):
    if not ids:
        return 0
    db.execute(delete(OrderItem).where(OrderItem.order_id.in_(ids)))
    db.execute(delete(Ticket).where(Ticket.order_id.in_(ids)))
    db.execute(delete(Order).where(Order.id.in_(ids)))
    db.commit()
    return len(ids)


@app.delete("/api/admin/orders/{oid}", dependencies=[Depends(admin_only)])
def admin_delete_order(oid: int, db: Session = Depends(get_db)):
    if not db.get(Order, oid):
        raise HTTPException(404, "Заказ не найден")
    _delete_orders(db, [oid])
    return {"ok": True}


@app.post("/api/admin/orders/{oid}/reopen", dependencies=[Depends(admin_only)])
def admin_reopen_order(oid: int, db: Session = Depends(get_db)):
    """Открыть закрытый (или отменённый) заказ заново, чтобы админ мог его исправить и закрыть ещё раз."""
    o = db.get(Order, oid)
    if not o:
        raise HTTPException(404, "Заказ не найден")
    if o.status == "open":
        return order_dict(db, o)
    if (o.debt_paid or 0) > 0:
        raise HTTPException(400, "По этому чеку уже принята оплата долга — сначала разберитесь с долгом")
    busy = db.scalar(select(Order).where(Order.status == "open", Order.table_no == o.table_no, Order.id != o.id))
    if busy:
        if o.table_no > TAKEAWAY_BASE:
            used = set(db.scalars(select(Order.table_no).where(Order.status == "open", Order.table_no > TAKEAWAY_BASE)))
            o.table_no = next(n for n in range(TAKEAWAY_BASE + 1, 1000) if n not in used)
        else:
            raise HTTPException(400, "Этот стол сейчас занят — закройте или пересадите текущий заказ")
    o.status = "open"
    o.closed_at = None
    o.closed_by = ""
    o.payment = ""
    o.pay_cash = o.pay_card = o.pay_transfer = o.pay_debt = o.pay_comp = 0
    o.debt_name = o.debt_phone = o.comp_name = ""
    o.debt_closed_at = None
    o.waiter_earn = 0
    db.commit()
    return order_dict(db, o)


class WipeIn(BaseModel):
    confirm: str


@app.post("/api/admin/orders/wipe", dependencies=[Depends(admin_only)])
def admin_wipe_orders(data: WipeIn, db: Session = Depends(get_db)):
    if data.confirm.strip().upper() not in ("УДАЛИТЬ", "O'CHIRISH", "OCHIRISH"):
        raise HTTPException(400, "Для подтверждения впишите слово УДАЛИТЬ")
    ids = list(db.scalars(select(Order.id)))
    return {"ok": True, "deleted": _delete_orders(db, ids)}


# ---------- отчёты и долги ----------
def local_today():
    return datetime.now(TZ).strftime("%Y-%m-%d")


def day_range(d_from: str, d_to: str):
    try:
        a = datetime.strptime(d_from, "%Y-%m-%d")
        b = datetime.strptime(d_to, "%Y-%m-%d") + timedelta(days=1)
    except ValueError:
        raise HTTPException(400, "Дата в формате ГГГГ-ММ-ДД")
    off = TZ.utcoffset(None)
    return a - off, b - off  # переводим местные сутки в UTC


@app.get("/api/admin/report", dependencies=[Depends(admin_only)])
def report(date_from: str = "", date_to: str = "", db: Session = Depends(get_db)):
    d1, d2 = date_from or local_today(), date_to or date_from or local_today()
    start, end = day_range(d1, d2)
    closed = db.scalars(select(Order).where(Order.status == "closed", Order.closed_at >= start,
                                            Order.closed_at < end)).all()
    cancelled = db.scalar(select(func.count(Order.id)).where(Order.status == "cancelled",
                                                             Order.closed_at >= start, Order.closed_at < end))
    pay = {"cash": 0, "card": 0, "transfer": 0, "debt": 0, "comp": 0}
    comps = []
    cost_paid = cost_comp = 0
    no_cost = set()
    waiters, items, days, wdays = {}, {}, {}, {}
    off = TZ.utcoffset(None)
    for o in closed:
        for k, v in parts(o).items():
            pay[k] += v
        if o.payment == "comp":
            comps.append({"id": o.id, "date": iso(o.closed_at), "name": o.comp_name, "amount": o.pay_comp or o.total,
                          "table_no": o.table_no, "by": o.closed_by, "waiter_name": o.waiter_name})
            for ln in order_items(db, o.id):
                it = items.setdefault(ln.name, {"name": ln.name, "qty": 0, "sum": 0, "cost": 0, "comp_qty": 0})
                it["qty"] += ln.qty
                it["comp_qty"] += ln.qty
                it["cost"] += ln.qty * (ln.cost or 0)
                cost_comp += ln.qty * (ln.cost or 0)
            continue
        w = waiters.setdefault(o.waiter_name or "—", {"name": o.waiter_name or "—", "orders": 0, "guests": 0, "total": 0, "earn": 0})
        w["orders"] += 1
        w["guests"] += o.guests or 0
        w["total"] += o.total
        w["earn"] += o.waiter_earn or 0
        dk = (o.closed_at + off).strftime("%Y-%m-%d")
        wd = wdays.setdefault((dk, o.waiter_name or "—"), {"day": dk, "name": o.waiter_name or "—", "orders": 0, "guests": 0, "total": 0, "earn": 0})
        wd["orders"] += 1
        wd["guests"] += o.guests or 0
        wd["total"] += o.total
        wd["earn"] += o.waiter_earn or 0
        dd = days.setdefault(dk, {"day": dk, "orders": 0, "guests": 0, "total": 0})
        dd["orders"] += 1
        dd["guests"] += o.guests or 0
        dd["total"] += o.total
        for ln in order_items(db, o.id):
            k = ln.name
            it = items.setdefault(k, {"name": k, "qty": 0, "sum": 0, "cost": 0, "comp_qty": 0})
            it["qty"] += ln.qty
            it["sum"] += ln.qty * ln.price
            it["cost"] += ln.qty * (ln.cost or 0)
            cost_paid += ln.qty * (ln.cost or 0)
            if not ln.cost:
                no_cost.add(ln.name)
    paid_orders = [o for o in closed if o.payment != "comp"]
    total = sum(o.total for o in paid_orders)
    open_now = db.scalar(select(func.count(Order.id)).where(Order.status == "open"))
    return {
        "from": d1, "to": d2,
        "orders": len(paid_orders), "cancelled": cancelled or 0, "open_now": open_now or 0,
        "guests": sum(o.guests or 0 for o in closed),
        "total": total, "service": sum(o.service for o in paid_orders),
        "avg": round(total / len(paid_orders)) if paid_orders else 0,
        "comps": comps, "comp_total": sum(c["amount"] for c in comps),
        "food": sum(o.subtotal for o in paid_orders),
        "cost_paid": cost_paid, "cost_comp": cost_comp,
        "profit": sum(o.subtotal for o in paid_orders) - cost_paid - cost_comp,
        "no_cost": sorted(no_cost),
        "payments": pay,
        "items": sorted(({**v, "profit": v["sum"] - v["cost"]} for v in items.values()), key=lambda x: (-x["qty"], x["name"])),
        "waiters": sorted(waiters.values(), key=lambda x: -x["total"]),
        "days": sorted(days.values(), key=lambda x: x["day"]),
        "waiter_days": sorted(wdays.values(), key=lambda x: (x["day"], x["name"]), reverse=True),
        "waiters_earn": sum(o.waiter_earn or 0 for o in closed),
        "waiter_pct": setting(db, "waiter_pct", "10"),
        "orders_list": [order_dict(db, o, full=True) for o in sorted(closed, key=lambda x: x.closed_at, reverse=True)],
    }


@app.get("/api/debts")
def debts(show: str = "open", db: Session = Depends(get_db), me: Me = Depends(staff)):
    q = select(Order).where(Order.status == "closed", or_(Order.payment == "debt", Order.pay_debt > 0)).order_by(Order.closed_at.desc())
    out = []
    for o in db.scalars(q):
        d = debt_amount(o)
        left = d - (o.debt_paid or 0)
        if d <= 0 or (show == "open" and left <= 0):
            continue
        out.append({"id": o.id, "name": o.debt_name, "phone": o.debt_phone, "total": d, "bill": o.total,
                    "paid": o.debt_paid or 0, "left": max(0, left), "table_no": o.table_no,
                    "waiter_name": o.waiter_name, "closed_by": o.closed_by,
                    "date": iso(o.closed_at), "paid_at": iso(o.debt_closed_at)})
    return out


class PayIn(BaseModel):
    amount: int = Field(gt=0)


@app.post("/api/admin/debts/{oid}/pay", dependencies=[Depends(admin_only)])
def pay_debt(oid: int, data: PayIn, db: Session = Depends(get_db)):
    o = db.get(Order, oid)
    d = debt_amount(o) if o else 0
    if not o or d <= 0:
        raise HTTPException(404)
    o.debt_paid = min(d, (o.debt_paid or 0) + data.amount)
    if o.debt_paid >= d:
        o.debt_closed_at = now()
    db.commit()
    return {"ok": True, "left": d - o.debt_paid}


# ---------- зарплата ----------
class EmpIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    position: str = ""
    kind: str = Field(pattern=r"^(salary|percent)$")
    salary: int = Field(default=0, ge=0)
    user_id: int | None = None
    phone: str = ""
    active: bool = True


class EntryIn(BaseModel):
    employee_id: int
    day: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    amount: int = Field(gt=0)
    kind: str = Field(pattern=r"^(advance|salary|bonus|fine)$")
    comment: str = ""


def emp_dict(e: Employee):
    return {"id": e.id, "name": e.name, "position": e.position, "kind": e.kind, "salary": e.salary or 0,
            "user_id": e.user_id, "phone": e.phone, "active": e.active}


@app.get("/api/admin/payroll", dependencies=[Depends(admin_only)])
def payroll(month: str = "", db: Session = Depends(get_db)):
    month = month or local_today()[:7]
    try:
        y, m = map(int, month.split("-"))
    except ValueError:
        raise HTTPException(400, "Месяц в формате ГГГГ-ММ")
    first = f"{y:04d}-{m:02d}-01"
    nm = f"{y + (m == 12):04d}-{(m % 12) + 1:02d}-01"
    last = (datetime.strptime(nm, "%Y-%m-%d") - timedelta(days=1)).strftime("%Y-%m-%d")
    start, end = day_range(first, last)
    out = []
    for e in db.scalars(select(Employee).order_by(Employee.active.desc(), Employee.name)):
        entries = db.scalars(select(PayEntry).where(PayEntry.employee_id == e.id, PayEntry.day >= first,
                                                    PayEntry.day <= last).order_by(PayEntry.day, PayEntry.id)).all()
        if e.kind == "percent" and e.user_id:
            earned = db.scalar(select(func.coalesce(func.sum(Order.waiter_earn), 0)).where(
                Order.status == "closed", Order.waiter_id == e.user_id,
                Order.closed_at >= start, Order.closed_at < end)) or 0
        else:
            earned = e.salary or 0
        if not e.active and not entries:
            continue
        s = {k: sum(x.amount for x in entries if x.kind == k) for k in ("advance", "salary", "bonus", "fine")}
        accrued = earned + s["bonus"] - s["fine"]
        given = s["advance"] + s["salary"]
        out.append({**emp_dict(e), "earned": earned, "accrued": accrued, "advance": s["advance"],
                    "paid_salary": s["salary"], "bonus": s["bonus"], "fine": s["fine"], "given": given,
                    "left": accrued - given,
                    "entries": [{"id": x.id, "day": x.day, "amount": x.amount, "kind": x.kind, "comment": x.comment}
                                for x in entries]})
    return {"month": f"{y:04d}-{m:02d}", "employees": out,
            "total": {k: sum(e[k] for e in out) for k in ("accrued", "advance", "given", "left")}}


@app.get("/api/admin/employees", dependencies=[Depends(admin_only)])
def employees(db: Session = Depends(get_db)):
    return [emp_dict(e) for e in db.scalars(select(Employee).order_by(Employee.name))]


@app.post("/api/admin/employees", dependencies=[Depends(admin_only)])
def add_emp(data: EmpIn, db: Session = Depends(get_db)):
    e = Employee(**data.model_dump())
    db.add(e)
    db.commit()
    return emp_dict(e)


@app.put("/api/admin/employees/{eid}", dependencies=[Depends(admin_only)])
def edit_emp(eid: int, data: EmpIn, db: Session = Depends(get_db)):
    e = db.get(Employee, eid)
    if not e:
        raise HTTPException(404)
    for k, v in data.model_dump().items():
        setattr(e, k, v)
    db.commit()
    return emp_dict(e)


@app.delete("/api/admin/employees/{eid}", dependencies=[Depends(admin_only)])
def del_emp(eid: int, db: Session = Depends(get_db)):
    e = db.get(Employee, eid)
    if not e:
        raise HTTPException(404)
    db.execute(delete(PayEntry).where(PayEntry.employee_id == eid))
    db.delete(e)
    db.commit()
    return {"ok": True}


@app.post("/api/admin/payroll/entries", dependencies=[Depends(admin_only)])
def add_entry(data: EntryIn, db: Session = Depends(get_db)):
    if not db.get(Employee, data.employee_id):
        raise HTTPException(404, "Сотрудник не найден")
    x = PayEntry(**{**data.model_dump(), "comment": data.comment[:200]})
    db.add(x)
    db.commit()
    return {"id": x.id}


@app.delete("/api/admin/payroll/entries/{xid}", dependencies=[Depends(admin_only)])
def del_entry(xid: int, db: Session = Depends(get_db)):
    x = db.get(PayEntry, xid)
    if not x:
        raise HTTPException(404)
    db.delete(x)
    db.commit()
    return {"ok": True}


# ---------- бронирование ----------
TIME_RE = r"^([01]\d|2[0-3]):[0-5]\d$"


class ResIn(BaseModel):
    table_no: int = Field(ge=1, le=500)
    day: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    time_from: str = Field(pattern=TIME_RE)
    time_to: str = Field(pattern=TIME_RE)
    name: str = Field(min_length=1, max_length=150)
    phone: str = ""
    guests: int = Field(default=1, ge=1, le=500)
    prepay: int = Field(default=0, ge=0)
    note: str = ""


def res_dict(r: Reservation):
    return {"id": r.id, "table_no": r.table_no, "day": r.day, "time_from": r.time_from, "time_to": r.time_to,
            "name": r.name, "phone": r.phone, "guests": r.guests, "prepay": r.prepay or 0, "note": r.note,
            "status": r.status, "created_by": r.created_by}


def _mins(t):
    h, m = t.split(":")
    return int(h) * 60 + int(m)


def _check_res(db, data: ResIn, skip_id=None):
    a, b = _mins(data.time_from), _mins(data.time_to)
    if b <= a:
        b += 24 * 60  # до утра следующего дня
    q = select(Reservation).where(Reservation.table_no == data.table_no, Reservation.day == data.day,
                                  Reservation.status != "cancelled")
    for r in db.scalars(q):
        if r.id == skip_id:
            continue
        c, d = _mins(r.time_from), _mins(r.time_to)
        if d <= c:
            d += 24 * 60
        if a < d and c < b:
            raise HTTPException(400, f"Этот стол уже забронирован: {r.time_from}–{r.time_to}, {r.name}")


@app.get("/api/reservations")
def reservations(date_from: str = "", date_to: str = "", db: Session = Depends(get_db), me: Me = Depends(staff)):
    d1 = date_from or local_today()
    d2 = date_to or d1
    q = select(Reservation).where(Reservation.day >= d1, Reservation.day <= d2).order_by(
        Reservation.day, Reservation.time_from, Reservation.table_no)
    return [res_dict(r) for r in db.scalars(q)]


@app.post("/api/reservations")
def add_res(data: ResIn, db: Session = Depends(get_db), me: Me = Depends(staff)):
    _check_res(db, data)
    r = Reservation(**{**data.model_dump(), "name": data.name.strip(), "note": data.note[:300]}, created_by=me.name)
    db.add(r)
    db.commit()
    return res_dict(r)


@app.put("/api/reservations/{rid}")
def edit_res(rid: int, data: ResIn, db: Session = Depends(get_db), me: Me = Depends(staff)):
    r = db.get(Reservation, rid)
    if not r:
        raise HTTPException(404, "Бронь не найдена")
    _check_res(db, data, skip_id=rid)
    for k, v in data.model_dump().items():
        setattr(r, k, v)
    db.commit()
    return res_dict(r)


class ResStatus(BaseModel):
    status: str = Field(pattern=r"^(active|arrived|cancelled)$")


@app.post("/api/reservations/{rid}/status")
def res_status(rid: int, data: ResStatus, db: Session = Depends(get_db), me: Me = Depends(staff)):
    r = db.get(Reservation, rid)
    if not r:
        raise HTTPException(404, "Бронь не найдена")
    r.status = data.status
    db.commit()
    return res_dict(r)


@app.delete("/api/reservations/{rid}", dependencies=[Depends(admin_only)])
def del_res(rid: int, db: Session = Depends(get_db)):
    r = db.get(Reservation, rid)
    if not r:
        raise HTTPException(404, "Бронь не найдена")
    db.delete(r)
    db.commit()
    return {"ok": True}


# ---------- бэкап на Яндекс.Диск ----------
YA_TOKEN = os.getenv("YANDEX_DISK_TOKEN", "").strip()
YA_DIR = "disk:/Chinor-backup"
KEEP_DAYS = 30
BACKUP_HOUR = 3  # 03:00 по Ташкенту
_backup_lock = threading.Lock()


def export_all() -> bytes:
    """Все таблицы в один JSON, сжатый gzip."""
    out = {"app": "chinor", "version": 1, "created": datetime.now(TZ).isoformat(), "tables": {}}
    with engine.connect() as con:
        for t in Base.metadata.sorted_tables:
            rows = []
            for r in con.execute(t.select()).mappings():
                d = {}
                for k, v in r.items():
                    if isinstance(v, datetime):
                        v = v.isoformat()
                    elif isinstance(v, (bytes, bytearray, memoryview)):
                        v = {"b64": base64.b64encode(bytes(v)).decode()}
                    d[k] = v
                rows.append(d)
            out["tables"][t.name] = rows
    return gzip.compress(json.dumps(out, ensure_ascii=False).encode("utf-8"))


def _ya(method, path, params=None, data=None, headers=None, timeout=60):
    url = "https://cloud-api.yandex.net/v1/disk/" + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    h = {"Authorization": "OAuth " + YA_TOKEN, "Accept": "application/json"}
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read()
            return r.status, (json.loads(body) if body else {})
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except Exception:
            return e.code, {}


def _save_status(ok: bool, msg: str):
    with SessionLocal() as db:
        for k, v in (("backup_last", datetime.now(TZ).strftime("%Y-%m-%d %H:%M")), ("backup_ok", "1" if ok else "0"),
                     ("backup_msg", msg[:300])):
            st = db.get(Setting, k)
            if st:
                st.value = v
            else:
                db.add(Setting(key=k, value=v))
        if ok:
            day = datetime.now(TZ).strftime("%Y-%m-%d")
            st = db.get(Setting, "backup_day")
            if st:
                st.value = day
            else:
                db.add(Setting(key="backup_day", value=day))
        db.commit()


def run_backup():
    """Сделать бэкап и отправить на Яндекс.Диск. Возвращает (ok, сообщение)."""
    if not YA_TOKEN:
        return False, "Не задан YANDEX_DISK_TOKEN в настройках Render"
    if not _backup_lock.acquire(blocking=False):
        return False, "Бэкап уже выполняется"
    try:
        data = export_all()
        _ya("PUT", "resources", {"path": YA_DIR})  # папка (если уже есть — 409, это нормально)
        name = "chinor-" + datetime.now(TZ).strftime("%Y-%m-%d_%H-%M") + ".json.gz"
        code, j = _ya("GET", "resources/upload", {"path": f"{YA_DIR}/{name}", "overwrite": "true"})
        if code != 200 or "href" not in j:
            raise RuntimeError(j.get("message") or j.get("description") or f"Яндекс ответил {code}")
        up = urllib.request.Request(j["href"], data=data, method=j.get("method", "PUT"))
        with urllib.request.urlopen(up, timeout=120) as r:
            if r.status not in (200, 201, 202):
                raise RuntimeError(f"Загрузка не удалась: {r.status}")
        # удалить копии старше KEEP_DAYS
        code, lst = _ya("GET", "resources", {"path": YA_DIR, "limit": 500, "fields": "_embedded.items.name,_embedded.items.created"})
        cutoff = datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)
        for it in (lst.get("_embedded", {}) or {}).get("items", []):
            try:
                created = datetime.fromisoformat(it["created"].replace("Z", "+00:00"))
                if created < cutoff and it["name"].startswith("chinor-"):
                    _ya("DELETE", "resources", {"path": f"{YA_DIR}/{it['name']}", "permanently": "true"})
            except Exception:
                pass
        msg = f"{name} · {round(len(data) / 1024)} КБ"
        _save_status(True, msg)
        return True, msg
    except Exception as e:
        msg = str(e) or e.__class__.__name__
        _save_status(False, msg)
        return False, msg
    finally:
        _backup_lock.release()


def _backup_loop():
    while True:
        try:
            now_l = datetime.now(TZ)
            if YA_TOKEN and now_l.hour >= BACKUP_HOUR:
                with SessionLocal() as db:
                    done = setting(db, "backup_day", "")
                if done != now_l.strftime("%Y-%m-%d"):
                    run_backup()
        except Exception:
            pass
        time.sleep(600)


@app.on_event("startup")
def _start_backup_thread():
    threading.Thread(target=_backup_loop, daemon=True).start()


@app.get("/api/admin/backup", dependencies=[Depends(admin_only)])
def backup_status(db: Session = Depends(get_db)):
    return {"configured": bool(YA_TOKEN), "last": setting(db, "backup_last", ""), "ok": setting(db, "backup_ok", "") == "1",
            "msg": setting(db, "backup_msg", ""), "keep_days": KEEP_DAYS, "hour": BACKUP_HOUR}


@app.post("/api/admin/backup", dependencies=[Depends(admin_only)])
def backup_now():
    ok, msg = run_backup()
    if not ok:
        raise HTTPException(400, msg)
    return {"ok": True, "msg": msg}


@app.get("/api/admin/backup/download", dependencies=[Depends(admin_only)])
def backup_download():
    name = "chinor-" + datetime.now(TZ).strftime("%Y-%m-%d_%H-%M") + ".json.gz"
    return Response(export_all(), media_type="application/gzip",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ---------- страницы ----------
def page(name):
    return FileResponse(STATIC / name, headers={"Cache-Control": "no-cache"})


@app.get("/")
def index():
    return page("login.html")


@app.get("/waiter")
def waiter_page():
    return page("waiter.html")


@app.get("/kitchen")
def kitchen_page():
    return page("kitchen.html")


@app.get("/admin")
def admin_page():
    return page("admin.html")


@app.get("/manifest.json")
def manifest():
    return JSONResponse({"name": "Chinor", "short_name": "Chinor", "start_url": "/", "display": "standalone",
                         "background_color": "#ffffff", "theme_color": "#3a8a1c",
                         "icons": [{"src": "/static/logo.jpg", "sizes": "1000x750", "type": "image/jpeg"}]})


@app.get("/api/theme")
def theme(db: Session = Depends(get_db)):
    v = setting(db, "newyear", "auto")
    if v == "auto":
        d = datetime.now(TZ)
        on = d.month == 12 or (d.month == 1 and d.day <= 15)
    else:
        on = v == "1"
    return JSONResponse({"newyear": on}, headers={"Cache-Control": "no-store"})


APP_VERSION = (os.getenv("RENDER_GIT_COMMIT") or str(int(time.time())))[:12]


@app.get("/health")
def health():
    return JSONResponse({"ok": True, "db": "postgres" if DB_URL.startswith("postgresql") else "sqlite", "version": APP_VERSION},
                        headers={"Cache-Control": "no-store"})
