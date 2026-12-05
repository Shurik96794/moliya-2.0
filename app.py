import hmac
import json
import os
import time
from collections import defaultdict
from zoneinfo import ZoneInfo
from datetime import date,datetime
from decimal import Decimal,InvalidOperation
from urllib.parse import parse_qsl, quote
from fastapi import FastAPI,Request,Form,HTTPException
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware
from sqlalchemy import create_engine,String,Integer,ForeignKey,Date,select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase,Mapped,mapped_column,Session

def local_today():
    return datetime.now(ZoneInfo("Asia/Tashkent")).date()


ENTRY_LABELS = {
    "income": "Daromad",
    "expense": "Xarajat",
    "transfer": "Hamyonlararo o‘tkazma",
    "borrow": "Qarz olindi",
    "lend": "Qarz berildi",
    "repaid_in": "Qarz qaytarib olindi",
    "repaid_out": "Qarz qaytarildi",
}
CASH_IN_KINDS = ("income", "borrow", "repaid_in")
CASH_OUT_KINDS = ("expense", "lend", "repaid_out")


secret=os.getenv("SESSION_SECRET","")
password=os.getenv("ADMIN_PASSWORD","")
username=os.getenv("ADMIN_USERNAME","admin")
telegram_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
telegram_owner_id = os.getenv("TELEGRAM_OWNER_ID", "").strip()
telegram_enabled = bool(
    telegram_token and telegram_owner_id.isascii() and telegram_owner_id.isdecimal()
    and int(telegram_owner_id) > 0
)
telegram_cookie_lifetime = 8 * 60 * 60

if len(secret)<24 or len(password)<12 or password.startswith("REPLACE"):
    raise RuntimeError("Set strong SESSION_SECRET and ADMIN_PASSWORD in .env")
url = make_url(os.getenv("DATABASE_URL", "sqlite:///./moliya.db"))
if url.drivername in ("postgres", "postgresql"):
    url = url.set(drivername="postgresql+psycopg")
engine = create_engine(
    url,
    connect_args={"check_same_thread": False} if url.get_backend_name() == "sqlite" else {},
    pool_pre_ping=True,
)
class Base(DeclarativeBase):pass
class Wallet(Base):
    __tablename__="wallets"
    id:Mapped[int]=mapped_column(primary_key=True)
    name:Mapped[str]=mapped_column(String(100))
    currency:Mapped[str]=mapped_column(String(3))
    opening:Mapped[int]=mapped_column(Integer,default=0)
class Entry(Base):
    __tablename__="entries"
    id:Mapped[int]=mapped_column(primary_key=True)
    wallet_id:Mapped[int]=mapped_column(ForeignKey("wallets.id"))
    other_id:Mapped[int|None]=mapped_column(ForeignKey("wallets.id"),nullable=True)
    kind:Mapped[str]=mapped_column(String(25))
    amount:Mapped[int]=mapped_column(Integer)
    category:Mapped[str]=mapped_column(String(80),default="Boshqa")
    note:Mapped[str]=mapped_column(String(300),default="")
    day:Mapped[date]=mapped_column(Date,default=local_today)
class Loan(Base):
    __tablename__="loans"
    id:Mapped[int]=mapped_column(primary_key=True)
    name:Mapped[str]=mapped_column(String(120))
    direction:Mapped[str]=mapped_column(String(12))
    currency:Mapped[str]=mapped_column(String(3))
    total:Mapped[int]=mapped_column(Integer)
    repaid:Mapped[int]=mapped_column(Integer,default=0)
    due:Mapped[date|None]=mapped_column(Date,nullable=True)
class Asset(Base):
    __tablename__="assets"
    id:Mapped[int]=mapped_column(primary_key=True)
    name:Mapped[str]=mapped_column(String(120))
    category:Mapped[str]=mapped_column(String(60))
    currency:Mapped[str]=mapped_column(String(3))
    value:Mapped[int]=mapped_column(Integer)
Base.metadata.create_all(engine)
app=FastAPI(docs_url=None,redoc_url=None)
app.add_middleware(SessionMiddleware,secret_key=secret,https_only=os.getenv("COOKIE_SECURE")=="true",same_site="lax")
tpl=Jinja2Templates(directory="templates")
tpl.env.filters["money"]=lambda n:f"{Decimal(n)/100:,.2f}".replace(","," ")
def amount(x):
    try:
        n=Decimal(x)
        if not n.is_finite() or n<=0 or n>10000000000000:raise ValueError()
        return int(n*100)
    except (InvalidOperation,ValueError):raise ValueError("Noto‘g‘ri summa")
def go(path="/",notice=""):
    return RedirectResponse(path+("?notice="+quote(notice) if notice else ""),status_code=303)
def auth(r):
    if r.session.get("user") != username:
        return False
    if "telegram_owner_id" not in r.session:
        return True
    return (
        telegram_enabled
        and r.session["telegram_owner_id"] == telegram_owner_id
        and time.time() < r.session.get("telegram_expires_at", 0)
    )


class TelegramLogin(BaseModel):
    init_data: str = Field(min_length=1, max_length=8192)


def telegram_user_id(init_data: str) -> int | None:
    try:
        pairs = parse_qsl(
            init_data, keep_blank_values=True, strict_parsing=True,
            encoding="utf-8", errors="strict", max_num_fields=32,
        )
        fields = dict(pairs)
        if len(fields) != len(pairs):
            return None
        signature = fields.pop("hash", "")
        if len(signature) != 64 or not signature.isascii():
            return None
        data = "\n".join(f"{key}={value}" for key, value in sorted(fields.items()))
        signing_key = hmac.digest(b"WebAppData", telegram_token.encode(), "sha256")
        expected = hmac.digest(signing_key, data.encode(), "sha256").hex()
        if not hmac.compare_digest(signature, expected):
            return None
        age = time.time() - int(fields["auth_date"])
        if not -30 <= age <= 300:
            return None
        user = json.loads(fields["user"])
        if isinstance(user, dict) and type(user.get("id")) is int:
            return user["id"]
    except (KeyError, ValueError, RecursionError):
        pass
    return None


@app.get("/telegram")
def telegram_page(r: Request):
    return tpl.TemplateResponse(
        r, "telegram.html", {"telegram_enabled": telegram_enabled},
        headers={"Cache-Control": "no-store"},
    )


@app.post("/telegram/session")
def telegram_login(r: Request, payload: TelegramLogin):
    if not telegram_enabled:
        raise HTTPException(503, detail="Telegram orqali kirish hali sozlanmagan.")
    if r.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        raise HTTPException(415, detail="So‘rov formati xato.")
    user_id = telegram_user_id(payload.init_data)
    if user_id is None or user_id != int(telegram_owner_id):
        raise HTTPException(
            403, detail="Kirish tasdiqlanmadi. Ilovani bot menyusidan qayta oching."
        )
    r.session.clear()
    r.session.update(
        user=username, telegram_owner_id=telegram_owner_id,
        telegram_expires_at=int(time.time()) + telegram_cookie_lifetime,
    )
    return {"next": "/monthly"}

def render(r,page,**data):return tpl.TemplateResponse(r,"index.html",dict(page=page,auth=auth(r),notice=r.query_params.get("notice"),today=local_today(),entry_labels=ENTRY_LABELS,**data))
def state(s):
    ws=s.scalars(select(Wallet).order_by(Wallet.id)).all()
    es=s.scalars(select(Entry).order_by(Entry.id.desc())).all()
    bal={w.id:w.opening for w in ws}
    for e in es:
        if e.kind in CASH_IN_KINDS:bal[e.wallet_id]+=e.amount
        elif e.kind in CASH_OUT_KINDS:bal[e.wallet_id]-=e.amount
        elif e.kind=="transfer":
            bal[e.wallet_id]-=e.amount;bal[e.other_id]+=e.amount
    return ws,es,bal
@app.get("/login")
def login_page(r:Request):return go() if auth(r) else render(r,"login")
@app.post("/login")
def login(r:Request,user:str=Form(...),pwd:str=Form(...)):
    if hmac.compare_digest(user,username) and hmac.compare_digest(pwd,password):
        r.session.clear();r.session["user"]=username;return go()
    return go("/login","Login yoki parol xato")
@app.post("/logout")
def logout(r:Request):r.session.clear();return go("/login")
@app.get("/")
def dashboard(r:Request):
    if not auth(r):return go("/login")
    with Session(engine) as s:
        ws,es,b=state(s);loans=s.scalars(select(Loan)).all();assets=s.scalars(select(Asset)).all()
        cash=sum(b[w.id] for w in ws if w.currency=="UZS")
        asset=sum(x.value for x in assets if x.currency=="UZS")
        rec=sum(x.total-x.repaid for x in loans if x.direction=="receivable" and x.currency=="UZS")
        due=sum(x.total-x.repaid for x in loans if x.direction=="payable" and x.currency=="UZS")
        wm={w.id:w for w in ws}
        month=local_today().strftime("%Y-%m")
        inc=sum(e.amount for e in es if e.kind=="income" and e.day.strftime("%Y-%m")==month and wm[e.wallet_id].currency=="UZS")
        exp=sum(e.amount for e in es if e.kind=="expense" and e.day.strftime("%Y-%m")==month and wm[e.wallet_id].currency=="UZS")
        return render(r,"dashboard",cash=cash,asset=asset,rec=rec,due=due,net=cash+asset+rec-due,inc=inc,exp=exp,entries=es[:15],walletmap=wm)
@app.get("/monthly")
def monthly_report(r: Request, month: str = ""):
    if not auth(r):
        return go("/login")

    current_month = local_today().replace(day=1)
    if month:
        try:
            start = date.fromisoformat(f"{month}-01")
            if start.isoformat()[:7] != month:
                raise ValueError()
        except ValueError:
            return go("/monthly", "Oyni YYYY-MM shaklida tanlang")
    else:
        start = current_month

    with Session(engine) as session:
        wallets = session.scalars(select(Wallet).order_by(Wallet.id)).all()
        walletmap = {wallet.id: wallet for wallet in wallets}
        totals = {
            currency: dict.fromkeys(ENTRY_LABELS, 0)
            for currency in sorted({wallet.currency for wallet in wallets})
        }
        category_totals = defaultdict(int)
        year, month_number = start.year, start.month
        query = select(Entry).where(Entry.day >= start)
        if start != date(9999, 12, 1):
            end = date(year + month_number // 12, month_number % 12 + 1, 1)
            query = query.where(Entry.day < end)
        entries = session.scalars(
            query.order_by(Entry.day.desc(), Entry.id.desc())
        ).all()
        for entry in entries:
            currency = walletmap[entry.wallet_id].currency
            totals[currency][entry.kind] += entry.amount
            if entry.kind == "expense":
                category = entry.category.strip() or "Boshqa"
                category_totals[currency, category] += entry.amount

        summaries = {}
        for currency, kinds in totals.items():
            cash_in = sum(kinds[kind] for kind in CASH_IN_KINDS)
            cash_out = sum(kinds[kind] for kind in CASH_OUT_KINDS)
            summaries[currency] = {
                "income": kinds["income"],
                "expense": kinds["expense"],
                "cash_in": cash_in,
                "cash_out": cash_out,
                "net": cash_in - cash_out,
            }
        categories = sorted(
            category_totals.items(), key=lambda item: (item[0][0], -item[1], item[0][1])
        )
        return render(
            r, "monthly", month=start.isoformat()[:7], summaries=summaries,
            categories=categories, entries=entries, walletmap=walletmap,
        )


@app.get("/wallets")
def wallet_page(r:Request):
    if not auth(r):return go("/login")
    with Session(engine) as s:
        ws,es,b=state(s);return render(r,"wallets",wallets=ws,balances=b)
@app.post("/wallets")
def wallet_add(r:Request,name:str=Form(...),currency:str=Form(...),opening:str=Form("0")):
    if not auth(r):return go("/login")
    try:v=0 if Decimal(opening)==0 else amount(opening)
    except (ValueError,InvalidOperation):return go("/wallets","Summa noto‘g‘ri")
    if currency not in ("UZS","USD") or not name.strip():return go("/wallets","Ma’lumot noto‘g‘ri")
    with Session(engine) as s:s.add(Wallet(name=name.strip()[:100],currency=currency,opening=v));s.commit()
    return go("/wallets","Hamyon yaratildi")
@app.get("/entries")
def entries_page(r:Request, kind: str = "income"):
    if not auth(r):return go("/login")
    with Session(engine) as s:
        ws, es, b = state(s)
        selected_kind = kind if kind in ("income", "expense", "transfer") else "income"
        return render(
            r, "entries", wallets=ws, entries=es, balances=b,
            walletmap={w.id: w for w in ws}, selected_kind=selected_kind,
        )
@app.post("/entries")
def entry_add(r:Request,kind:str=Form(...),wallet_id:int=Form(...),other_id:int|None=Form(None),summa:str=Form(...),category:str=Form("Boshqa"),note:str=Form(""),day:date=Form(...)):
    if not auth(r):return go("/login")
    try:v=amount(summa)
    except ValueError:return go("/entries","Summa noto‘g‘ri")
    with Session(engine) as s:
        ws,es,b=state(s);wm={w.id:w for w in ws}
        if kind not in ("income","expense","transfer") or wallet_id not in wm:return go("/entries","Hamyon yoki operatsiya xato")
        if kind=="transfer" and (other_id not in wm or other_id==wallet_id or wm[wallet_id].currency!=wm[other_id].currency):return go("/entries","Transfer valyutasi mos emas")
        if kind!="income" and b[wallet_id]<v:return go("/entries","Hamyonda mablag‘ yetarli emas")
        s.add(Entry(wallet_id=wallet_id,other_id=other_id if kind=="transfer" else None,kind=kind,amount=v,category=category[:80],note=note[:300],day=day));s.commit()
    destination = "/monthly" if "telegram_owner_id" in r.session else "/entries"
    return go(destination, "Operatsiya saqlandi")
@app.get("/loans")
def loan_page(r:Request):
    if not auth(r):return go("/login")
    with Session(engine) as s:
        ws,es,b=state(s);return render(r,"loans",wallets=ws,loans=s.scalars(select(Loan).order_by(Loan.id.desc())).all())
@app.post("/loans")
def loan_add(r:Request,name:str=Form(...),direction:str=Form(...),wallet_id:int=Form(...),summa:str=Form(...),due:str=Form("")):
    if not auth(r):return go("/login")
    try:v=amount(summa);d=date.fromisoformat(due) if due else None
    except ValueError:return go("/loans","Summa yoki sana xato")
    with Session(engine) as s:
        ws,es,b=state(s);wm={w.id:w for w in ws}
        if wallet_id not in wm or direction not in ("receivable","payable") or not name.strip():return go("/loans","Ma’lumot xato")
        if direction=="receivable" and b[wallet_id]<v:return go("/loans","Pul yetarli emas")
        l=Loan(name=name[:120],direction=direction,currency=wm[wallet_id].currency,total=v,due=d);s.add(l);s.add(Entry(wallet_id=wallet_id,kind="lend" if direction=="receivable" else "borrow",amount=v,category="Qarz",note=name[:300]));s.commit()
    return go("/loans","Qarz saqlandi")
@app.post("/loans/{loan_id}/repay")
def repay(r:Request,loan_id:int,wallet_id:int=Form(...),summa:str=Form(...)):
    if not auth(r):return go("/login")
    try:v=amount(summa)
    except ValueError:return go("/loans","Summa xato")
    with Session(engine) as s:
        l=s.get(Loan,loan_id);ws,es,b=state(s);wm={w.id:w for w in ws}
        if l is None or wallet_id not in wm or wm[wallet_id].currency!=l.currency:return go("/loans","Hamyon yoki qarz topilmadi")
        if v>l.total-l.repaid or (l.direction=="payable" and b[wallet_id]<v):return go("/loans","Qoldiq yetarli emas")
        l.repaid+=v;s.add(Entry(wallet_id=wallet_id,kind="repaid_in" if l.direction=="receivable" else "repaid_out",amount=v,category="Qarz",note=l.name));s.commit()
    return go("/loans","Qarz to‘lovi saqlandi")
@app.get("/assets")
def asset_page(r:Request):
    if not auth(r):return go("/login")
    with Session(engine) as s:return render(r,"assets",assets=s.scalars(select(Asset).order_by(Asset.id.desc())).all())
@app.post("/assets")
def asset_add(r:Request,name:str=Form(...),category:str=Form(...),currency:str=Form(...),summa:str=Form(...)):
    if not auth(r):return go("/login")
    try:v=amount(summa)
    except ValueError:return go("/assets","Summa xato")
    if currency not in ("UZS","USD") or not name.strip():return go("/assets","Ma’lumot xato")
    with Session(engine) as s:s.add(Asset(name=name[:120],category=category[:60],currency=currency,value=v));s.commit()
    return go("/assets","Aktiv saqlandi")
@app.get("/health")
def health():return {"status":"ok","service":"Moliya 2.0"}
