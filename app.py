import os,hmac
from datetime import date,datetime
from decimal import Decimal,InvalidOperation
from urllib.parse import quote
from fastapi import FastAPI,Request,Form
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware
from sqlalchemy import create_engine,String,Integer,ForeignKey,Date,select
from sqlalchemy.orm import DeclarativeBase,Mapped,mapped_column,Session

secret=os.getenv("SESSION_SECRET","")
password=os.getenv("ADMIN_PASSWORD","")
username=os.getenv("ADMIN_USERNAME","admin")
if len(secret)<24 or len(password)<12 or password.startswith("REPLACE"):
    raise RuntimeError("Set strong SESSION_SECRET and ADMIN_PASSWORD in .env")
url=os.getenv("DATABASE_URL","sqlite:///./moliya.db")
engine=create_engine(url,connect_args={"check_same_thread":False} if url.startswith("sqlite") else {},pool_pre_ping=True)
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
    day:Mapped[date]=mapped_column(Date,default=date.today)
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
def auth(r):return r.session.get("user")==username
def render(r,page,**data):return tpl.TemplateResponse(r,"index.html",dict(page=page,auth=auth(r),notice=r.query_params.get("notice"),today=date.today(),**data))
def state(s):
    ws=s.scalars(select(Wallet).order_by(Wallet.id)).all()
    es=s.scalars(select(Entry).order_by(Entry.id.desc())).all()
    bal={w.id:w.opening for w in ws}
    for e in es:
        if e.kind in ("income","borrow","repaid_in"):bal[e.wallet_id]+=e.amount
        elif e.kind in ("expense","lend","repaid_out"):bal[e.wallet_id]-=e.amount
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
        month=date.today().strftime("%Y-%m")
        inc=sum(e.amount for e in es if e.kind=="income" and e.day.strftime("%Y-%m")==month and wm[e.wallet_id].currency=="UZS")
        exp=sum(e.amount for e in es if e.kind=="expense" and e.day.strftime("%Y-%m")==month and wm[e.wallet_id].currency=="UZS")
        return render(r,"dashboard",cash=cash,asset=asset,rec=rec,due=due,net=cash+asset+rec-due,inc=inc,exp=exp,entries=es[:15],walletmap=wm)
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
def entries_page(r:Request):
    if not auth(r):return go("/login")
    with Session(engine) as s:
        ws,es,b=state(s);return render(r,"entries",wallets=ws,entries=es,balances=b,walletmap={w.id:w for w in ws})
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
    return go("/entries","Operatsiya saqlandi")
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
