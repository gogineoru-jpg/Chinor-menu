"""
Онлайн-меню кафе + админка.
FastAPI, база через SQLAlchemy (PostgreSQL на Render или SQLite локально).
Фото блюд хранятся прямо в базе, поэтому не пропадают при перезапуске Render.

Переменные окружения:
  DATABASE_URL    — строка подключения к PostgreSQL (если нет — локальный файл menu.db)
  ADMIN_PASSWORD  — пароль для входа в админку (обязательно задать!)
  SECRET_KEY      — необязательно; если не задан, вычисляется из пароля и адреса базы
"""
import os, time, hmac, hashlib
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Depends, UploadFile, File
from fastapi.responses import FileResponse, Response, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import (create_engine, Column, Integer, String, Text, Boolean,
                        LargeBinary, ForeignKey, select, delete, func)
from sqlalchemy.orm import declarative_base, sessionmaker, Session

# ---------- настройки ----------
DB_URL = os.getenv("DATABASE_URL", "sqlite:///./menu.db")
if DB_URL.startswith("postgres://"):
    DB_URL = DB_URL.replace("postgres://", "postgresql://", 1)
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")
SECRET_KEY = os.getenv("SECRET_KEY") or hashlib.sha256(
    ("chinor-menu|" + ADMIN_PASSWORD + "|" + DB_URL).encode()).hexdigest()
TOKEN_HOURS = 24 * 7
MAX_PHOTO = 3 * 1024 * 1024  # 3 МБ
STATIC = Path(__file__).parent / "static"

engine = create_engine(DB_URL, pool_pre_ping=True,
                       connect_args={"check_same_thread": False} if DB_URL.startswith("sqlite") else {})
SessionLocal = sessionmaker(bind=engine, autoflush=False)
Base = declarative_base()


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
    tags = Column(String(100), default="")          # "hit,veg,hot"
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


DEFAULT_SETTINGS = {
    "name": "Chinor Milliy taomlari",
    "subtitle": "Национальная узбекская кухня, свежий хлеб из тандыра",
    "address": "Ташкент, ул. Примерная, 12",
    "phone": "+998 90 123-45-67",
    "hours": "09:00–23:00",
    "service": "10",
    "footer": "Цены указаны в сумах. Об аллергиях сообщите официанту.",
}

SAMPLE = [
    ("Горячие блюда", "Готовим в казане и на мангале", [
        ("Плов ташкентский", "Рис девзира, баранина, жёлтая морковь, перепелиное яйцо, казы", "400 г", 55000, "hit"),
        ("Лагман жареный", "Тянутая лапша, говядина, болгарский перец, яйцо", "380 г", 48000, ""),
        ("Шашлык из баранины", "Корейка на мангале, лук с барбарисом", "200 г", 42000, "hit"),
        ("Манты с тыквой", "5 штук, сметана", "350 г", 38000, "veg"),
    ]),
    ("Супы", "Подаём с лепёшкой", [
        ("Шурпа", "Баранина, нут, овощи, зелень", "400 мл", 35000, ""),
        ("Мастава", "Рисовый суп с говядиной и катыком", "400 мл", 32000, ""),
    ]),
    ("Салаты", "", [
        ("Ачичук", "Помидоры, лук, острый перец, райхон", "250 г", 18000, "veg,hot"),
        ("Салат «Ташкент»", "Редька, говядина, яйцо, жареный лук", "250 г", 32000, "hit"),
    ]),
    ("Выпечка", "Из тандыра", [
        ("Лепёшка тандырная", "С кунжутом и чернушкой", "1 шт", 6000, "veg"),
        ("Самса с бараниной", "Слоёное тесто, лук", "1 шт", 12000, "hit"),
    ]),
    ("Напитки", "", [
        ("Чай зелёный", "Чайник", "800 мл", 8000, ""),
        ("Компот домашний", "Сухофрукты", "1 л", 20000, ""),
    ]),
    ("Десерты", "", [
        ("Чак-чак", "С мёдом и грецким орехом", "150 г", 18000, ""),
        ("Пахлава", "Слоёная, с фисташкой", "2 шт", 24000, "hit"),
    ]),
]


def init_db():
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        for k, v in DEFAULT_SETTINGS.items():
            if db.get(Setting, k) is None:
                db.add(Setting(key=k, value=v))
        if db.scalar(select(func.count(Category.id))) == 0:
            for ci, (cname, note, items) in enumerate(SAMPLE):
                c = Category(name=cname, note=note, sort=ci)
                db.add(c)
                db.flush()
                for ii, (n, d, w, p, t) in enumerate(items):
                    db.add(Item(category_id=c.id, name=n, description=d, weight=w, price=p, tags=t, sort=ii))
        db.commit()


app = FastAPI(title="Cafe menu")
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


# ---------- вход админа ----------
def make_token() -> str:
    exp = str(int(time.time()) + TOKEN_HOURS * 3600)
    sig = hmac.new(SECRET_KEY.encode(), exp.encode(), hashlib.sha256).hexdigest()
    return f"{exp}.{sig}"


def check_token(token: str) -> bool:
    try:
        exp, sig = token.split(".", 1)
        good = hmac.new(SECRET_KEY.encode(), exp.encode(), hashlib.sha256).hexdigest()
        return hmac.compare_digest(sig, good) and int(exp) > time.time()
    except Exception:
        return False


def require_admin(request: Request):
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer ") or not check_token(auth[7:]):
        raise HTTPException(401, "Нужно войти заново")


_attempts: dict = {}


class LoginIn(BaseModel):
    password: str


@app.post("/api/login")
def login(data: LoginIn, request: Request):
    ip = request.client.host if request.client else "?"
    now = time.time()
    tries = [t for t in _attempts.get(ip, []) if now - t < 600]
    if len(tries) >= 8:
        raise HTTPException(429, "Слишком много попыток. Подождите 10 минут.")
    if not ADMIN_PASSWORD:
        raise HTTPException(500, "На сервере не задан ADMIN_PASSWORD")
    if not hmac.compare_digest(data.password, ADMIN_PASSWORD):
        tries.append(now)
        _attempts[ip] = tries
        raise HTTPException(401, "Неверный пароль")
    _attempts.pop(ip, None)
    return {"token": make_token()}


# ---------- публичное меню ----------
def item_dict(i: Item):
    return {"id": i.id, "category_id": i.category_id, "name": i.name, "description": i.description or "",
            "weight": i.weight or "", "price": i.price or 0,
            "tags": [t for t in (i.tags or "").split(",") if t],
            "available": bool(i.available), "photo_id": i.photo_id, "sort": i.sort or 0}


def full_menu(db: Session, only_available_cats=False):
    settings = {s.key: s.value for s in db.scalars(select(Setting))}
    cats = db.scalars(select(Category).order_by(Category.sort, Category.id)).all()
    items = db.scalars(select(Item).order_by(Item.sort, Item.id)).all()
    return {
        "settings": settings,
        "categories": [{"id": c.id, "name": c.name, "note": c.note or "", "sort": c.sort or 0} for c in cats],
        "items": [item_dict(i) for i in items],
    }


@app.get("/api/menu")
def public_menu(db: Session = Depends(get_db)):
    data = full_menu(db)
    return JSONResponse(data, headers={"Cache-Control": "no-cache"})


@app.get("/img/{photo_id}")
def photo(photo_id: int, db: Session = Depends(get_db)):
    p = db.get(Photo, photo_id)
    if not p:
        raise HTTPException(404)
    # у каждой новой фотографии новый id, поэтому можно кэшировать надолго
    return Response(p.data, media_type=p.content_type,
                    headers={"Cache-Control": "public, max-age=31536000, immutable"})


# ---------- админ: настройки ----------
@app.put("/api/admin/settings", dependencies=[Depends(require_admin)])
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


# ---------- админ: категории ----------
class CatIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    note: str = ""
    sort: int = 0


@app.post("/api/admin/categories", dependencies=[Depends(require_admin)])
def add_cat(data: CatIn, db: Session = Depends(get_db)):
    c = Category(**data.model_dump())
    db.add(c)
    db.commit()
    return {"id": c.id}


@app.put("/api/admin/categories/{cid}", dependencies=[Depends(require_admin)])
def edit_cat(cid: int, data: CatIn, db: Session = Depends(get_db)):
    c = db.get(Category, cid)
    if not c:
        raise HTTPException(404)
    for k, v in data.model_dump().items():
        setattr(c, k, v)
    db.commit()
    return {"ok": True}


@app.delete("/api/admin/categories/{cid}", dependencies=[Depends(require_admin)])
def del_cat(cid: int, db: Session = Depends(get_db)):
    c = db.get(Category, cid)
    if not c:
        raise HTTPException(404)
    if db.scalar(select(func.count(Item.id)).where(Item.category_id == cid)):
        raise HTTPException(400, "Сначала удалите или перенесите блюда из этой категории")
    db.delete(c)
    db.commit()
    return {"ok": True}


# ---------- админ: блюда ----------
class ItemIn(BaseModel):
    category_id: int
    name: str = Field(min_length=1, max_length=150)
    description: str = ""
    weight: str = ""
    price: int = Field(ge=0)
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


@app.post("/api/admin/items", dependencies=[Depends(require_admin)])
def add_item(data: ItemIn, db: Session = Depends(get_db)):
    i = Item()
    _apply(i, data, db)
    db.add(i)
    db.commit()
    return item_dict(i)


@app.put("/api/admin/items/{iid}", dependencies=[Depends(require_admin)])
def edit_item(iid: int, data: ItemIn, db: Session = Depends(get_db)):
    i = db.get(Item, iid)
    if not i:
        raise HTTPException(404)
    _apply(i, data, db)
    db.commit()
    return item_dict(i)


class PatchIn(BaseModel):
    price: int | None = Field(default=None, ge=0)
    available: bool | None = None


@app.patch("/api/admin/items/{iid}", dependencies=[Depends(require_admin)])
def patch_item(iid: int, data: PatchIn, db: Session = Depends(get_db)):
    i = db.get(Item, iid)
    if not i:
        raise HTTPException(404)
    if data.price is not None:
        i.price = data.price
    if data.available is not None:
        i.available = data.available
    db.commit()
    return item_dict(i)


@app.delete("/api/admin/items/{iid}", dependencies=[Depends(require_admin)])
def del_item(iid: int, db: Session = Depends(get_db)):
    i = db.get(Item, iid)
    if not i:
        raise HTTPException(404)
    if i.photo_id:
        db.execute(delete(Photo).where(Photo.id == i.photo_id))
    db.delete(i)
    db.commit()
    return {"ok": True}


@app.post("/api/admin/photo", dependencies=[Depends(require_admin)])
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


# ---------- страницы ----------
@app.get("/")
def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/admin")
def admin():
    return FileResponse(STATIC / "admin.html", headers={"Cache-Control": "no-cache"})


@app.get("/health")
def health():
    return {"ok": True}
