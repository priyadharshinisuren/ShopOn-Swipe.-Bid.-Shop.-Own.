import os, time, asyncio, logging, hashlib, secrets, hmac, json, base64, jwt, bcrypt, httpx
from typing import Literal
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from fastapi import FastAPI, Depends, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import func, text as sql
from sqlalchemy.orm import Session
from models import *
from config import ENV, JWT_SECRET as SECRET, CORS_ORIGINS, SEED_DEMO, BCRYPT_ROUNDS, UPLOAD_DIR, PUBLIC_API, RZP_KEY_ID, RZP_KEY_SECRET, RZP_WEBHOOK_SECRET

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("shopon")

def migrate():
    from alembic import command
    from alembic.config import Config
    base = os.path.dirname(os.path.abspath(__file__))
    cfg = Config(os.path.join(base, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(base, "migrations"))
    command.upgrade(cfg, "head")

async def sweeper():
    """Closes expired auctions every few seconds and tells everyone watching."""
    while True:
        await asyncio.sleep(5)
        try:
            s = SessionLocal()
            try:
                for i in s.query(Item).filter(Item.status == "live", Item.ends_at < datetime.utcnow()).all():
                    settle(s, i)
                    await hub.broadcast(i.stream_id, item_out(i))
            finally:
                s.close()
        except Exception:
            log.exception("sweeper failed")

@asynccontextmanager
async def lifespan(app):
    if os.getenv("AUTO_MIGRATE", "true") == "true":
        migrate()
    if SEED_DEMO:
        seed()
    task = asyncio.create_task(sweeper())
    yield
    task.cancel()

prod = ENV == "production"
app = FastAPI(title="ShopOn API", lifespan=lifespan, docs_url=None if prod else "/docs", redoc_url=None, openapi_url=None if prod else "/openapi.json")
app.add_middleware(CORSMiddleware, allow_origins=CORS_ORIGINS, allow_methods=["*"], allow_headers=["*"])
os.makedirs(UPLOAD_DIR, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=UPLOAD_DIR), name="uploads")

def mu(p):
    """Turn a stored /uploads/… path into a URL the browser can load."""
    return PUBLIC_API + p if p and p.startswith("/uploads/") else p

def avatar_of(s, uid):
    u = s.get(User, uid) if uid else None
    return mu(u.avatar) if u and u.avatar else ""

_hits = defaultdict(deque)
def limit(request: Request, n: int = 10, per: int = 60):
    """Simple per-IP rate limit (in memory – fine for a single API process)."""
    q = _hits[(request.client.host if request.client else "?", request.url.path)]
    now = time.time()
    while q and q[0] < now - per:
        q.popleft()
    if len(q) >= n:
        raise HTTPException(429, "Too many attempts. Please wait a minute and try again.")
    q.append(now)

@app.get("/health")
def health():
    return {"status": "ok"}

@app.get("/ready")
def ready():
    with SessionLocal() as s:
        s.execute(sql("select 1"))
    return {"status": "ready"}

@app.get("/config")
def public_config():
    return {"demo": SEED_DEMO, "payments": bool(RZP_KEY_ID and RZP_KEY_SECRET)}

@app.get("/time")
def server_time():
    """Server clock in ms. The app uses it so auction countdowns match for everyone."""
    return {"now": int(time.time() * 1000)}

bearer = HTTPBearer()

def db():
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()

# ---------- auth ----------
def _pre(pw):  # pre-hash so bcrypt's 72-byte limit never truncates a long password
    return base64.b64encode(hashlib.sha256(pw.encode()).digest())

def hash_pw(pw):
    return bcrypt.hashpw(_pre(pw), bcrypt.gensalt(BCRYPT_ROUNDS)).decode()

def verify_pw(pw, stored):
    try:
        return bcrypt.checkpw(_pre(pw), stored.encode())
    except ValueError:
        return False

def fp(stored):
    return hashlib.sha256(stored.encode()).hexdigest()[:12]

def make_token(u):
    return jwt.encode({"sub": str(u.id), "v": fp(u.password), "exp": datetime.utcnow() + timedelta(days=7)}, SECRET, "HS256")

def user_from_token(tok, s):
    try:
        c = jwt.decode(tok, SECRET, ["HS256"])
        uid = int(c["sub"])
    except Exception:
        raise HTTPException(401, "Please log in again")
    u = s.get(User, uid)
    if not u:
        raise HTTPException(401, "Account not found")
    if c.get("v") != fp(u.password):  # a password change signs out every old session
        raise HTTPException(401, "Please log in again")
    return u

def current_user(c: HTTPAuthorizationCredentials = Depends(bearer), s: Session = Depends(db)):
    return user_from_token(c.credentials, s)

class RegisterIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    role: str = Field("buyer", pattern="^(buyer|seller)$")

class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(max_length=128)

def user_out(u):
    return {"id": u.id, "name": u.name, "email": u.email, "points": u.points, "role": u.role, "address": u.address or "", "avatar": mu(u.avatar or "")}

@app.post("/auth/register")
def register(b: RegisterIn, request: Request, s: Session = Depends(db)):
    limit(request)
    if s.query(User).filter(User.email == b.email.lower()).first():
        raise HTTPException(400, "This email is already registered")
    u = User(name=b.name.strip(), email=b.email.lower(), password=hash_pw(b.password), points=100, role=b.role)  # welcome bonus
    s.add(u); s.commit()
    return {"token": make_token(u), "user": user_out(u)}

@app.post("/auth/login")
def login(b: LoginIn, request: Request, s: Session = Depends(db)):
    limit(request)
    u = s.query(User).filter(User.email == b.email.lower()).first()
    if not u or not verify_pw(b.password, u.password):
        raise HTTPException(401, "Wrong email or password")
    return {"token": make_token(u), "user": user_out(u)}

@app.get("/me")
def me(u: User = Depends(current_user)):
    return user_out(u)

# ---------- live rooms ----------
class Hub:
    def __init__(self):
        self.rooms = {}
        self.meta = {}  # websocket -> (name, avatar) for people in a room
    async def join(self, sid, ws):
        await ws.accept(); self.rooms.setdefault(sid, []).append(ws)
    def leave(self, sid, ws):
        if ws in self.rooms.get(sid, []):
            self.rooms[sid].remove(ws)
        self.meta.pop(ws, None)
    async def presence(self, sid):
        seen, people = set(), []
        for w in self.rooms.get(sid, []):
            m = self.meta.get(w)
            if m and m[0] not in seen:
                seen.add(m[0]); people.append({"name": m[0], "avatar": m[1]})
        await self.broadcast(sid, {"type": "presence", "count": len(people), "viewers": people[:6]})

    async def broadcast(self, sid, msg):
        for key in ({sid} if msg.get("type") in ("chat", "presence") else {sid, 0}):  # room 0 = everyone browsing the feed
            for ws in list(self.rooms.get(key, [])):
                try:
                    await ws.send_json(msg)
                except Exception:
                    self.leave(key, ws)
hub = Hub()

def item_out(i):
    cur = i.current_bid or i.start_price
    return {"id": i.id, "type": "item", "stream_id": i.stream_id, "title": i.title, "image": mu(i.image), "video": mu(i.video or ""), "category": i.category or "Collectibles",
            "current": cur, "next_bid": (i.current_bid + i.increment) if i.current_bid else i.start_price,
            "increment": i.increment, "buy_now": i.buy_now, "bids": i.bid_count, "leader": i.leader_name,
            "ends_at": i.ends_at.isoformat() + "Z", "status": i.status}

def no_self(s, i, u):
    st = s.get(Stream, i.stream_id)
    if st and st.owner_id == u.id:
        raise HTTPException(400, "You can't bid on or buy your own item")
    if not u.address:
        raise HTTPException(400, "Add your shipping address in Profile before bidding or buying")

def new_order(s, i, buyer, amount, kind):
    st = s.get(Stream, i.stream_id)
    seller = st.owner_id if st else None
    s.add(Order(item_id=i.id, user_id=buyer.id, seller_id=seller, amount=amount, kind=kind, ship_to=buyer.address or ""))
    if seller:
        s.add(Notification(user_id=seller, text=f"New order: {i.title} for ₹{amount}. Ship to {buyer.name}."))

def settle(s, i):
    """Close an auction lazily once its timer has passed."""
    if i.status == "live" and i.ends_at < datetime.utcnow():
        if i.leader_id:
            i.status = "sold"
            w = s.get(User, i.leader_id); w.points += 50
            new_order(s, i, w, i.current_bid, "auction")
            s.add(Notification(user_id=w.id, text=f"You won {i.title} for ₹{i.current_bid}! Pay for it in the Orders tab."))
        else:
            i.status = "ended"
        s.commit()

@app.get("/streams")
def streams(s: Session = Depends(db)):
    return [{"id": x.id, "title": x.title, "host": x.host, "cover": x.cover, "status": x.status, "host_avatar": avatar_of(s, x.owner_id), "host_id": x.owner_id,
             "starts_at": x.starts_at.isoformat() + "Z" if x.starts_at else None, "viewers": x.viewers + len(hub.rooms.get(x.id, []))}
            for x in s.query(Stream).filter(Stream.status.in_(["live", "scheduled"])).all()]

@app.get("/streams/{sid}")
def stream(sid: int, s: Session = Depends(db)):
    x = s.get(Stream, sid)
    if not x:
        raise HTTPException(404, "Stream not found")
    items = s.query(Item).filter(Item.stream_id == sid).order_by(Item.id).all()
    for i in items:
        settle(s, i)
    return {"id": x.id, "title": x.title, "host": x.host, "video": x.video, "status": x.status, "host_avatar": avatar_of(s, x.owner_id), "items": [item_out(i) for i in items]}

class BidIn(BaseModel):
    amount: int = Field(gt=0, le=100_000_000)

@app.post("/items/{iid}/bid")
async def bid(iid: int, b: BidIn, u: User = Depends(current_user), s: Session = Depends(db)):
    i = s.query(Item).filter(Item.id == iid).with_for_update().first()
    if not i:
        raise HTTPException(404, "Item not found")
    settle(s, i)
    if i.status != "live":
        raise HTTPException(400, "This auction hasn't started yet" if i.status == "scheduled" else "This auction has ended")
    no_self(s, i, u)
    minimum = (i.current_bid + i.increment) if i.current_bid else i.start_price
    if b.amount < minimum:
        raise HTTPException(400, f"Minimum bid is ₹{minimum}")
    if b.amount >= i.buy_now:
        raise HTTPException(400, "Bid is at Buy Now price – use Buy Now instead")
    if i.leader_id and i.leader_id != u.id:
        s.add(Notification(user_id=i.leader_id, text=f"You were outbid on {i.title}. Now ₹{b.amount}"))
    i.current_bid, i.bid_count, i.leader_id, i.leader_name = b.amount, i.bid_count + 1, u.id, u.name
    if (i.ends_at - datetime.utcnow()).total_seconds() < 10:  # anti-sniping
        i.ends_at += timedelta(seconds=10)
    s.add(Bid(item_id=i.id, user_id=u.id, amount=b.amount)); u.points += 5
    s.commit()
    out = item_out(i)
    await hub.broadcast(i.stream_id, out)
    await hub.broadcast(i.stream_id, {"type": "chat", "name": "ShopOn", "text": f"{u.name} bid ₹{b.amount} on {i.title}"})
    return out

@app.post("/items/{iid}/buy")
async def buy(iid: int, u: User = Depends(current_user), s: Session = Depends(db)):
    i = s.query(Item).filter(Item.id == iid).with_for_update().first()
    if not i:
        raise HTTPException(404, "Item not found")
    settle(s, i)
    if i.status != "live":
        raise HTTPException(400, "This item isn't live yet" if i.status == "scheduled" else "Already sold")
    no_self(s, i, u)
    i.status, i.leader_id, i.leader_name, i.current_bid = "sold", u.id, u.name, i.buy_now
    new_order(s, i, u, i.buy_now, "buy_now"); u.points += 50
    s.commit()
    await hub.broadcast(i.stream_id, item_out(i))
    await hub.broadcast(i.stream_id, {"type": "chat", "name": "ShopOn", "text": f"{u.name} bought {i.title}!"})
    return item_out(i)

@app.websocket("/ws/{sid}")
async def ws_room(ws: WebSocket, sid: int, token: str = ""):
    name = avatar = None
    if sid:  # room 0 is the read-only live feed; real rooms need a login
        s = SessionLocal()
        try:
            who = user_from_token(token, s)
            name, avatar = who.name, mu(who.avatar or "")
        except HTTPException:
            await ws.close(code=4401); s.close(); return
        s.close()
    await hub.join(sid, ws)
    if name:
        hub.meta[ws] = (name, avatar)
        await hub.presence(sid)
    try:
        while True:
            text = (await ws.receive_text()).strip()[:200]
            if text and name:
                await hub.broadcast(sid, {"type": "chat", "name": name, "avatar": avatar, "text": text})
    except WebSocketDisconnect:
        hub.leave(sid, ws)
        await hub.presence(sid)

# ---------- rewards ----------
CHALLENGES = [("bids3", "Place 3 bids", 3, 50, "bids"), ("buy1", "Buy your first item", 1, 100, "orders"),
              ("bids10", "Place 10 bids", 10, 200, "bids")]

def progress(s, u):
    return {"bids": s.query(Bid).filter(Bid.user_id == u.id).count(), "orders": s.query(Order).filter(Order.user_id == u.id).count()}

@app.get("/rewards")
def rewards(u: User = Depends(current_user), s: Session = Depends(db)):
    p = progress(s, u)
    done = {c.key for c in s.query(Claim).filter(Claim.user_id == u.id)}
    return {"points": u.points, "challenges": [{"key": k, "title": t, "target": n, "reward": r, "progress": min(p[m], n), "claimed": k in done}
                                              for k, t, n, r, m in CHALLENGES]}

@app.post("/rewards/claim/{key}")
def claim(key: str, u: User = Depends(current_user), s: Session = Depends(db)):
    ch = next((c for c in CHALLENGES if c[0] == key), None)
    if not ch or progress(s, u)[ch[4]] < ch[2]:
        raise HTTPException(400, "Challenge not complete yet")
    if s.query(Claim).filter(Claim.user_id == u.id, Claim.key == key).first():
        raise HTTPException(400, "Already claimed")
    s.add(Claim(user_id=u.id, key=key)); u.points += ch[3]; s.commit()
    return {"points": u.points}

# ---------- AI shopping buddy ----------
class AIIn(BaseModel):
    message: str = Field(min_length=1, max_length=500)
    stream_id: int | None = None

@app.post("/ai/assist")
def assist(b: AIIn, request: Request, u: User = Depends(current_user), s: Session = Depends(db)):
    limit(request, 20, 60)
    q = s.query(Item).filter(Item.status == "live")
    if b.stream_id:
        q = q.filter(Item.stream_id == b.stream_id)
    items = q.limit(15).all()
    catalog = "\n".join(f"- {i.title}: current bid ₹{i.current_bid or i.start_price}, next bid ₹{item_out(i)['next_bid']}, buy now ₹{i.buy_now}, {i.bid_count} bids" for i in items)
    if not os.getenv("ANTHROPIC_API_KEY"):
        return {"reply": "AI buddy is in demo mode (no API key set). Live items right now:\n" + catalog}
    import anthropic
    try:
        r = anthropic.Anthropic(timeout=20).messages.create(
        model=os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5"), max_tokens=400,
        system="You are ShopOn's friendly live-shopping buddy for Indian shoppers. Prices are in INR (₹). Help users decide what to bid on, "
               "suggest a smart max bid, and compare bidding vs Buy Now. Be brief (under 80 words). Only discuss these live items:\n" + catalog,
        messages=[{"role": "user", "content": b.message}])
    except Exception:
        log.exception("AI call failed")
        return {"reply": "The AI buddy is busy right now. Please try again in a moment."}
    return {"reply": r.content[0].text}

# ---------- shop, sell, cart, orders, notifications ----------
SAMPLE = "https://interactive-examples.mdn.mozilla.net/media/cc0-videos/flower.mp4"

@app.get("/items")
def items(q: str = "", category: str = "", s: Session = Depends(db)):
    qs = s.query(Item)
    if category:
        qs = qs.filter(Item.category == category)
    if q:
        qs = qs.filter(Item.title.ilike(f"%{q}%"))
    rows = qs.order_by(Item.id.desc()).limit(60).all()
    for i in rows:
        settle(s, i)
    return [item_out(i) for i in rows]

class ItemIn(BaseModel):
    title: str = Field(min_length=1, max_length=100)
    image: str = Field("", max_length=500)
    start_price: int = Field(gt=0, le=10_000_000)
    increment: int = Field(50, gt=0, le=1_000_000)
    buy_now: int = Field(gt=0, le=10_000_000)
    minutes: int = Field(30, ge=1, le=1440)
    show_id: int | None = None
    category: Literal["Sneakers", "Fashion", "Watches", "Collectibles", "Tech"] = "Collectibles"
    video: str = Field("", max_length=500)

    @field_validator("image", "video")
    @classmethod
    def https_only(cls, v):
        if v and not v.startswith(("http://", "https://", "/uploads/")):
            raise ValueError("Use an uploaded file or a link starting with https://")
        return v

def seller_only(u):
    if u.role != "seller":
        raise HTTPException(403, "Switch to a seller account to do this")

def own_show(s, u, sid):
    seller_only(u)
    st = s.get(Stream, sid)
    if not st or st.owner_id != u.id:
        raise HTTPException(404, "Show not found")
    return st

def own_item(s, u, iid):
    seller_only(u)
    i = s.get(Item, iid)
    st = s.get(Stream, i.stream_id) if i else None
    if not st or st.owner_id != u.id:
        raise HTTPException(404, "Item not found")
    return i

def show_out(s, st):
    return {"id": st.id, "title": st.title, "status": st.status, "starts_at": st.starts_at.isoformat() + "Z" if st.starts_at else None,
            "items": s.query(Item).filter(Item.stream_id == st.id).count()}

@app.post("/items")
async def create_item(b: ItemIn, u: User = Depends(current_user), s: Session = Depends(db)):
    seller_only(u)
    if b.buy_now <= b.start_price:
        raise HTTPException(400, "Buy now price must be higher than the start price")
    if b.show_id:
        st = own_show(s, u, b.show_id)
        if st.status == "ended":
            raise HTTPException(400, "That show has ended")
    else:
        st = s.query(Stream).filter(Stream.owner_id == u.id, Stream.status == "live").first()
        if not st:
            st = Stream(title=f"{u.name}'s live shop", host=u.name.replace(" ", ""), video=SAMPLE, owner_id=u.id, viewers=0, status="live",
                        cover=b.image or f"https://picsum.photos/seed/seller{u.id}/600/800")
            s.add(st); s.flush()
    i = Item(stream_id=st.id, title=b.title.strip(), start_price=b.start_price, increment=b.increment, buy_now=b.buy_now, duration=b.minutes, category=b.category, video=b.video,
             status="live" if st.status == "live" else "scheduled",
             image=b.image or f"https://picsum.photos/seed/{b.title.replace(' ', '')}/300/300",
             ends_at=datetime.utcnow() + timedelta(minutes=b.minutes))
    s.add(i); s.commit()
    await hub.broadcast(0, {"type": "show", "id": st.id})
    return item_out(i)

class ItemEdit(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=100)
    start_price: int | None = Field(None, gt=0, le=10_000_000)
    increment: int | None = Field(None, gt=0, le=1_000_000)
    buy_now: int | None = Field(None, gt=0, le=10_000_000)

@app.patch("/items/{iid}")
async def edit_item(iid: int, b: ItemEdit, u: User = Depends(current_user), s: Session = Depends(db)):
    i = own_item(s, u, iid)
    if i.bid_count or i.status == "sold":
        raise HTTPException(400, "You can't edit an item after it has bids or is sold")
    for k, v in b.model_dump(exclude_none=True).items():
        setattr(i, k, v)
    if i.buy_now <= i.start_price:
        raise HTTPException(400, "Buy now price must be higher than the start price")
    s.commit()
    await hub.broadcast(i.stream_id, item_out(i))
    return item_out(i)

@app.delete("/items/{iid}")
async def delete_item(iid: int, u: User = Depends(current_user), s: Session = Depends(db)):
    i = own_item(s, u, iid)
    if i.bid_count or i.status == "sold":
        raise HTTPException(400, "You can't delete an item after it has bids or is sold")
    sid = i.stream_id
    s.query(Cart).filter(Cart.item_id == iid).delete(); s.delete(i); s.commit()
    await hub.broadcast(0, {"type": "show", "id": sid})
    return {"ok": True}

@app.post("/items/{iid}/relist")
async def relist(iid: int, u: User = Depends(current_user), s: Session = Depends(db)):
    i = own_item(s, u, iid)
    st = s.get(Stream, i.stream_id)
    if i.status != "ended":
        raise HTTPException(400, "Only ended items can be relisted")
    if st.status == "ended":
        raise HTTPException(400, "That show has ended. Move the product to a new show.")
    i.status = "live" if st.status == "live" else "scheduled"
    i.ends_at = datetime.utcnow() + timedelta(minutes=i.duration or 30)
    i.current_bid, i.bid_count, i.leader_id, i.leader_name = 0, 0, None, None
    s.commit()
    await hub.broadcast(i.stream_id, item_out(i))
    return item_out(i)

@app.get("/seller/items")
def seller_items(u: User = Depends(current_user), s: Session = Depends(db)):
    seller_only(u)
    ids = [x.id for x in s.query(Stream).filter(Stream.owner_id == u.id)]
    rows = s.query(Item).filter(Item.stream_id.in_(ids)).order_by(Item.id.desc()).all() if ids else []
    for i in rows:
        settle(s, i)
    return [item_out(i) for i in rows]

class ShowIn(BaseModel):
    title: str = Field(min_length=1, max_length=100)
    starts_at: datetime | None = None

@app.get("/seller/shows")
def seller_shows(u: User = Depends(current_user), s: Session = Depends(db)):
    seller_only(u)
    return [show_out(s, x) for x in s.query(Stream).filter(Stream.owner_id == u.id).order_by(Stream.id.desc())]

@app.post("/shows")
async def create_show(b: ShowIn, u: User = Depends(current_user), s: Session = Depends(db)):
    seller_only(u)
    when = b.starts_at.astimezone(timezone.utc).replace(tzinfo=None) if b.starts_at else None
    if when and when < datetime.utcnow():
        raise HTTPException(400, "Pick a start time in the future, or leave it empty to go live now")
    st = Stream(title=b.title.strip(), host=u.name.replace(" ", ""), video=SAMPLE, owner_id=u.id, viewers=0, starts_at=when,
                status="scheduled" if when else "live", cover=f"https://picsum.photos/seed/show{secrets.token_hex(3)}/600/800")
    s.add(st); s.commit()
    await hub.broadcast(0, {"type": "show", "id": st.id})
    return show_out(s, st)

@app.post("/shows/{sid}/start")
async def start_show(sid: int, u: User = Depends(current_user), s: Session = Depends(db)):
    st = own_show(s, u, sid)
    if st.status != "scheduled":
        raise HTTPException(400, "This show is already live or finished")
    st.status = "live"
    for i in s.query(Item).filter(Item.stream_id == sid, Item.status == "scheduled").all():
        i.status, i.ends_at = "live", datetime.utcnow() + timedelta(minutes=i.duration or 30)
    s.commit()
    await hub.broadcast(0, {"type": "show", "id": sid})
    return show_out(s, st)

@app.post("/shows/{sid}/end")
async def end_show(sid: int, u: User = Depends(current_user), s: Session = Depends(db)):
    st = own_show(s, u, sid)
    if st.status == "ended":
        raise HTTPException(400, "This show has already ended")
    st.status = "ended"
    for i in s.query(Item).filter(Item.stream_id == sid, Item.status.in_(["live", "scheduled"])).all():
        if i.status == "scheduled":
            i.status = "ended"
        else:
            i.ends_at = datetime.utcnow() - timedelta(seconds=1)
            settle(s, i)  # sells to the highest bidder, or ends unsold
        await hub.broadcast(sid, item_out(i))
    s.commit()
    await hub.broadcast(0, {"type": "show", "id": sid})
    return show_out(s, st)

class AddrIn(BaseModel):
    address: str = Field(min_length=10, max_length=300)

@app.put("/me/address")
def set_address(b: AddrIn, u: User = Depends(current_user), s: Session = Depends(db)):
    u.address = b.address.strip(); s.commit()
    return user_out(u)

@app.post("/me/become-seller")
def become_seller(u: User = Depends(current_user), s: Session = Depends(db)):
    u.role = "seller"; s.commit()  # production: gate this behind seller verification (KYC)
    return user_out(u)

@app.get("/cart")
def cart(u: User = Depends(current_user), s: Session = Depends(db)):
    return [item_out(s.get(Item, r.item_id)) for r in s.query(Cart).filter(Cart.user_id == u.id)]

@app.post("/cart/checkout")
async def checkout(u: User = Depends(current_user), s: Session = Depends(db)):
    n = 0
    for r in s.query(Cart).filter(Cart.user_id == u.id).all():
        try:
            await buy(r.item_id, u, s); n += 1
        except HTTPException:
            pass
        s.delete(r)
    s.commit()
    return {"bought": n}

@app.post("/cart/{iid}")
def cart_add(iid: int, u: User = Depends(current_user), s: Session = Depends(db)):
    i = s.get(Item, iid)
    if not i or i.status != "live":
        raise HTTPException(400, "This item is no longer available")
    if not s.query(Cart).filter(Cart.user_id == u.id, Cart.item_id == iid).first():
        s.add(Cart(user_id=u.id, item_id=iid)); s.commit()
    return {"ok": True}

@app.delete("/cart/{iid}")
def cart_remove(iid: int, u: User = Depends(current_user), s: Session = Depends(db)):
    s.query(Cart).filter(Cart.user_id == u.id, Cart.item_id == iid).delete(); s.commit()
    return {"ok": True}

STEPS = ["placed", "packed", "shipped", "delivered"]

def order_out(s, o):
    it, buyer = s.get(Item, o.item_id), s.get(User, o.user_id)
    return {"id": o.id, "title": it.title, "image": mu(it.image), "amount": o.amount, "kind": o.kind, "status": o.status or "placed", "paid": o.pay_status == "paid",
            "courier": o.courier or "", "tracking": o.tracking or "", "ship_to": o.ship_to or "", "buyer": buyer.name,
            "created": o.created.isoformat() + "Z", "updated": (o.updated or o.created).isoformat() + "Z"}

@app.get("/orders")
def orders(u: User = Depends(current_user), s: Session = Depends(db)):
    return [order_out(s, o) for o in s.query(Order).filter(Order.user_id == u.id).order_by(Order.id.desc())]

@app.get("/seller/orders")
def seller_orders(u: User = Depends(current_user), s: Session = Depends(db)):
    seller_only(u)
    return [order_out(s, o) for o in s.query(Order).filter(Order.seller_id == u.id).order_by(Order.id.desc())]

class StatusIn(BaseModel):
    status: str = Field(pattern="^(packed|shipped|delivered)$")
    courier: str = Field("", max_length=40)
    tracking: str = Field("", max_length=60)

@app.patch("/orders/{oid}/status")
def set_status(oid: int, b: StatusIn, u: User = Depends(current_user), s: Session = Depends(db)):
    seller_only(u)
    o = s.get(Order, oid)
    if not o or o.seller_id != u.id:
        raise HTTPException(404, "Order not found")
    cur = STEPS.index(o.status or "placed")
    nxt = STEPS[cur + 1] if cur < len(STEPS) - 1 else None
    if b.status != nxt:
        raise HTTPException(400, f"This order is {o.status}. " + (f"The next step is {nxt}." if nxt else "It is already delivered."))
    if b.status == "packed" and o.pay_status != "paid":
        raise HTTPException(400, "Waiting for the buyer's payment")
    if b.status == "shipped":
        if not (b.courier.strip() and b.tracking.strip()):
            raise HTTPException(400, "Add the courier name and tracking number")
        o.courier, o.tracking = b.courier.strip(), b.tracking.strip()
    o.status, o.updated = b.status, datetime.utcnow()
    title = s.get(Item, o.item_id).title
    msg = {"packed": f"Your order {title} has been packed.",
           "shipped": f"Your order {title} has shipped via {o.courier}. Tracking: {o.tracking}",
           "delivered": f"Your order {title} was delivered. Enjoy!"}[b.status]
    s.add(Notification(user_id=o.user_id, text=msg)); s.commit()
    return order_out(s, o)

@app.get("/notifications")
def notifications(u: User = Depends(current_user), s: Session = Depends(db)):
    return [{"id": n.id, "text": n.text, "created": n.created.isoformat() + "Z"}
            for n in s.query(Notification).filter(Notification.user_id == u.id).order_by(Notification.id.desc()).limit(30)]

# ---------- uploads ----------
LIMITS = {"image": 5 * 1024 * 1024, "video": 50 * 1024 * 1024}

def sniff(b):
    if b[:3] == b"\xff\xd8\xff": return "image", "jpg"
    if b[:8] == b"\x89PNG\r\n\x1a\n": return "image", "png"
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP": return "image", "webp"
    if b[4:8] == b"ftyp": return "video", "mp4"
    if b[:4] == b"\x1aE\xdf\xa3": return "video", "webm"
    return None, None

@app.post("/uploads")
async def upload(request: Request, file: UploadFile, u: User = Depends(current_user)):
    limit(request, 30, 60)
    head = await file.read(16)
    kind, ext = sniff(head)  # trust the file's bytes, not its name or declared type
    if not kind:
        raise HTTPException(400, "Upload a JPG, PNG, WebP, MP4 or WebM file")
    name = f"{secrets.token_hex(12)}.{ext}"
    path = os.path.join(UPLOAD_DIR, name)
    size, too_big = len(head), False
    with open(path, "wb") as f:
        f.write(head)
        while chunk := await file.read(1024 * 1024):
            size += len(chunk)
            if size > LIMITS[kind]:
                too_big = True
                break
            f.write(chunk)
    if too_big:
        os.remove(path)
        raise HTTPException(413, f"That file is too large (max {LIMITS[kind] // 2**20} MB for a {kind})")
    return {"url": f"/uploads/{name}", "kind": kind}

def rm_media(url):
    name = (url or "").removeprefix("/uploads/")
    path = os.path.join(UPLOAD_DIR, name)
    if name and "/" not in name and os.path.isfile(path):
        os.remove(path)

# ---------- password ----------
class PwIn(BaseModel):
    current: str = Field(max_length=128)
    new: str = Field(min_length=8, max_length=128)

@app.post("/me/password")
def change_password(b: PwIn, request: Request, u: User = Depends(current_user), s: Session = Depends(db)):
    limit(request, 5, 60)
    if not verify_pw(b.current, u.password):
        raise HTTPException(400, "Your current password is wrong")
    if b.current == b.new:
        raise HTTPException(400, "Choose a password you haven't used just now")
    u.password = hash_pw(b.new); s.commit()
    return {"token": make_token(u)}

# ---------- profile photo ----------
class AvatarIn(BaseModel):
    avatar: str = Field(max_length=500)

@app.put("/me/avatar")
def set_avatar(b: AvatarIn, request: Request, u: User = Depends(current_user), s: Session = Depends(db)):
    limit(request, 10, 60)
    name = b.avatar.removeprefix("/uploads/")
    if not b.avatar.startswith("/uploads/") or "/" in name or not name.endswith((".jpg", ".png", ".webp")) or not os.path.isfile(os.path.join(UPLOAD_DIR, name)):
        raise HTTPException(400, "Upload a JPG, PNG or WebP photo")
    old, u.avatar = u.avatar, b.avatar
    s.commit()
    if old and old != b.avatar:
        rm_media(old)
    return user_out(u)

@app.delete("/me/avatar")
def remove_avatar(u: User = Depends(current_user), s: Session = Depends(db)):
    old, u.avatar = u.avatar, ""
    s.commit()
    rm_media(old)
    return user_out(u)

# ---------- posts, likes, comments, follows ----------
maybe_bearer = HTTPBearer(auto_error=False)

def maybe_user(c: HTTPAuthorizationCredentials | None = Depends(maybe_bearer), s: Session = Depends(db)):
    if not c:
        return None
    try:
        return user_from_token(c.credentials, s)
    except HTTPException:
        return None

def post_rows(s, posts, me):
    ids = [p.id for p in posts]
    if not ids:
        return []
    likes = dict(s.query(Like.post_id, func.count()).filter(Like.post_id.in_(ids)).group_by(Like.post_id).all())
    coms = dict(s.query(Comment.post_id, func.count()).filter(Comment.post_id.in_(ids)).group_by(Comment.post_id).all())
    liked = {x.post_id for x in s.query(Like).filter(Like.post_id.in_(ids), Like.user_id == me.id)} if me else set()
    follows = {x.followed_id for x in s.query(Follow).filter(Follow.follower_id == me.id)} if me else set()
    people = {x.id: x for x in s.query(User).filter(User.id.in_({p.user_id for p in posts}))}
    return [{"id": p.id, "user_id": p.user_id, "author": people[p.user_id].name if p.user_id in people else "?", "author_avatar": mu(people[p.user_id].avatar or "") if p.user_id in people else "", "caption": p.caption or "", "media": mu(p.media), "kind": p.kind,
             "likes": likes.get(p.id, 0), "comments": coms.get(p.id, 0), "liked": p.id in liked, "following": p.user_id in follows,
             "mine": bool(me and p.user_id == me.id), "created": p.created.isoformat() + "Z"} for p in posts]

@app.get("/posts")
def list_posts(following: bool = False, me: User | None = Depends(maybe_user), s: Session = Depends(db)):
    q = s.query(Post)
    if following:
        if not me:
            raise HTTPException(401, "Sign in to see posts from people you follow")
        q = q.filter(Post.user_id.in_([f.followed_id for f in s.query(Follow).filter(Follow.follower_id == me.id)]))
    return post_rows(s, q.order_by(Post.id.desc()).limit(40).all(), me)

class PostIn(BaseModel):
    caption: str = Field("", max_length=300)
    media: str = Field(max_length=500)

@app.post("/posts")
def create_post(b: PostIn, request: Request, u: User = Depends(current_user), s: Session = Depends(db)):
    limit(request, 20, 60)
    name = b.media.removeprefix("/uploads/")
    if not b.media.startswith("/uploads/") or "/" in name or not os.path.isfile(os.path.join(UPLOAD_DIR, name)):
        raise HTTPException(400, "Upload a photo or video first")
    p = Post(user_id=u.id, caption=b.caption.strip(), media=b.media, kind="video" if name.endswith((".mp4", ".webm")) else "image")
    s.add(p); s.commit()
    return post_rows(s, [p], u)[0]

@app.delete("/posts/{pid}")
def delete_post(pid: int, u: User = Depends(current_user), s: Session = Depends(db)):
    p = s.get(Post, pid)
    if not p or p.user_id != u.id:
        raise HTTPException(404, "Post not found")  # you can only delete your own posts
    s.query(Like).filter(Like.post_id == pid).delete(); s.query(Comment).filter(Comment.post_id == pid).delete()
    s.delete(p); s.commit()
    rm_media(p.media)
    return {"ok": True}

@app.post("/posts/{pid}/like")
def like_post(pid: int, u: User = Depends(current_user), s: Session = Depends(db)):
    if not s.get(Post, pid):
        raise HTTPException(404, "Post not found")
    ex = s.query(Like).filter(Like.post_id == pid, Like.user_id == u.id).first()
    s.delete(ex) if ex else s.add(Like(post_id=pid, user_id=u.id))
    try:
        s.commit()
    except Exception:
        s.rollback()  # double-tap race
    return {"liked": s.query(Like).filter(Like.post_id == pid, Like.user_id == u.id).count() > 0, "likes": s.query(Like).filter(Like.post_id == pid).count()}

class CommentIn(BaseModel):
    text: str = Field(min_length=1, max_length=300)

def comment_out(c, name, avatar=""):
    return {"id": c.id, "author": name, "avatar": mu(avatar or ""), "text": c.text, "created": c.created.isoformat() + "Z"}

@app.get("/posts/{pid}/comments")
def get_comments(pid: int, s: Session = Depends(db)):
    rows = s.query(Comment, User.name, User.avatar).join(User, User.id == Comment.user_id).filter(Comment.post_id == pid).order_by(Comment.id).limit(100).all()
    return [comment_out(c, n, a) for c, n, a in rows]

@app.post("/posts/{pid}/comments")
def add_comment(pid: int, b: CommentIn, request: Request, u: User = Depends(current_user), s: Session = Depends(db)):
    limit(request, 30, 60)
    if not s.get(Post, pid):
        raise HTTPException(404, "Post not found")
    c = Comment(post_id=pid, user_id=u.id, text=b.text.strip()); s.add(c); s.commit()
    return comment_out(c, u.name, u.avatar)

@app.post("/users/{uid}/follow")
def toggle_follow(uid: int, u: User = Depends(current_user), s: Session = Depends(db)):
    if uid == u.id or not s.get(User, uid):
        raise HTTPException(400, "You can't follow this account")
    ex = s.query(Follow).filter(Follow.follower_id == u.id, Follow.followed_id == uid).first()
    if ex:
        s.delete(ex)
    else:
        s.add(Follow(follower_id=u.id, followed_id=uid)); s.add(Notification(user_id=uid, text=f"{u.name} started following you"))
    try:
        s.commit()
    except Exception:
        s.rollback()
    return {"following": not ex}

# ---------- payments (Razorpay) ----------
def mark_paid(s, o, payment_id):
    if o.pay_status == "paid":
        return
    o.pay_status, o.rzp_payment_id, o.updated = "paid", payment_id, datetime.utcnow()
    title = s.get(Item, o.item_id).title
    s.add(Notification(user_id=o.user_id, text=f"Payment received for {title}. Thank you!"))
    if o.seller_id:
        s.add(Notification(user_id=o.seller_id, text=f"Payment received for {title} (₹{o.amount}). Time to pack it!"))

@app.post("/orders/{oid}/pay")
def pay_start(oid: int, request: Request, u: User = Depends(current_user), s: Session = Depends(db)):
    limit(request, 20, 60)
    if not (RZP_KEY_ID and RZP_KEY_SECRET):
        raise HTTPException(503, "Payments aren't set up yet")
    o = s.get(Order, oid)
    if not o or o.user_id != u.id:
        raise HTTPException(404, "Order not found")
    if o.pay_status == "paid":
        raise HTTPException(400, "This order is already paid")
    if not o.rzp_order_id:  # amount always comes from our database, never from the browser
        r = httpx.post("https://api.razorpay.com/v1/orders", auth=(RZP_KEY_ID, RZP_KEY_SECRET), timeout=15,
                       json={"amount": o.amount * 100, "currency": "INR", "receipt": f"shopon_{o.id}"})
        if r.status_code != 200:
            log.error("Razorpay order failed: %s %s", r.status_code, r.text[:200])
            raise HTTPException(502, "The payment provider didn't respond. Please try again.")
        o.rzp_order_id = r.json()["id"]; s.commit()
    return {"key": RZP_KEY_ID, "order_id": o.rzp_order_id, "amount": o.amount * 100, "email": u.email, "contact_name": u.name}

class VerifyIn(BaseModel):
    razorpay_payment_id: str = Field(max_length=64)
    razorpay_order_id: str = Field(max_length=64)
    razorpay_signature: str = Field(max_length=128)

@app.post("/orders/{oid}/verify")
def pay_verify(oid: int, b: VerifyIn, u: User = Depends(current_user), s: Session = Depends(db)):
    o = s.get(Order, oid)
    if not o or o.user_id != u.id or not o.rzp_order_id or b.razorpay_order_id != o.rzp_order_id:
        raise HTTPException(404, "Order not found")
    expected = hmac.new(RZP_KEY_SECRET.encode(), f"{o.rzp_order_id}|{b.razorpay_payment_id}".encode(), "sha256").hexdigest()
    if not hmac.compare_digest(expected, b.razorpay_signature):
        raise HTTPException(400, "We couldn't verify this payment. If money was deducted, it will be matched automatically.")
    mark_paid(s, o, b.razorpay_payment_id); s.commit()
    return order_out(s, o)

@app.post("/razorpay/webhook")
async def razorpay_webhook(request: Request, s: Session = Depends(db)):
    """Backup path: marks the order paid even if the buyer closes the tab right after paying."""
    body = await request.body()
    sig = request.headers.get("X-Razorpay-Signature", "")
    if not RZP_WEBHOOK_SECRET or not hmac.compare_digest(hmac.new(RZP_WEBHOOK_SECRET.encode(), body, "sha256").hexdigest(), sig):
        raise HTTPException(400, "Bad signature")
    ev = json.loads(body)
    pay = ev.get("payload", {}).get("payment", {}).get("entity", {})
    if ev.get("event") in ("payment.captured", "order.paid") and pay.get("order_id"):
        o = s.query(Order).filter(Order.rzp_order_id == pay["order_id"]).first()
        if o:
            mark_paid(s, o, pay.get("id", "")); s.commit()
    return {"ok": True}

# ---------- seed ----------
def seed():
    s = SessionLocal()
    if not s.query(Stream).count():
        vid = "https://interactive-examples.mdn.mozilla.net/media/cc0-videos/flower.mp4"
        data = [("Sneaker drop: rare kicks", "SoleSista", [("Pink runner sneakers", 1500, 100, 4999), ("Retro high-tops", 2000, 150, 6499)]),
                ("Festive fashion haul", "StyleByAnu", [("Silk dupatta set", 800, 50, 2499), ("Handloom saree", 1800, 100, 5999)]),
                ("Gadget gully", "TechTamizha", [("Wireless headphones", 1200, 100, 3999), ("Smart watch", 1800, 150, 5499)])]
        for n, (t, h, its) in enumerate(data, 1):
            st = Stream(title=t, host=h, video=vid, cover=f"https://picsum.photos/seed/shopon{n}/600/800", viewers=120 * n)
            s.add(st); s.flush()
            for k, (it, p, inc, bn) in enumerate(its):
                s.add(Item(stream_id=st.id, title=it, image=f"https://picsum.photos/seed/{it.replace(' ', '')}/300/300", start_price=p,
                           increment=inc, buy_now=bn, category=["Sneakers", "Fashion", "Tech"][n - 1], ends_at=datetime.utcnow() + timedelta(minutes=45 + 30 * k)))
        s.commit()
    addr = "12, Anna Salai, Chennai, Tamil Nadu 600002"
    for n, name in enumerate(["Demo Priya", "Demo Arjun", "Demo Meena"], 1):
        if not s.query(User).filter(User.email == f"demo{n}@shopon.in").first():
            s.add(User(name=name, email=f"demo{n}@shopon.in", password=hash_pw("demo123"), points=250, address=addr))
    seller = s.query(User).filter(User.email == "seller@shopon.in").first()
    if not seller:
        seller = User(name="Demo Seller", email="seller@shopon.in", password=hash_pw("demo123"), points=0, role="seller", address=addr)
        s.add(seller); s.flush()
    s.query(Stream).filter(Stream.owner_id.is_(None)).update({"owner_id": seller.id})
    s.commit()
    s.close()
