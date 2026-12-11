import hmac, json, pytest
from fastapi.testclient import TestClient
from main import app
from models import Base, engine, SessionLocal, Order

@pytest.fixture(scope="module")
def client():
    Base.metadata.drop_all(engine); Base.metadata.create_all(engine)
    with TestClient(app) as c:
        yield c

def sig(secret, msg):
    return hmac.new(secret.encode(), msg if isinstance(msg, bytes) else msg.encode(), "sha256").hexdigest()

def reg(c, name, email, role="buyer"):
    r = c.post("/auth/register", json={"name": name, "email": email, "password": "password123", "role": role})
    assert r.status_code == 200, r.text
    h = {"Authorization": "Bearer " + r.json()["token"]}
    if role == "buyer":
        assert c.put("/me/address", headers=h, json={"address": "12 Anna Salai, Chennai 600002"}).status_code == 200
    return h

def pay(c, buyer, oid):
    """Simulate a successful Razorpay payment (the real order creation needs the internet)."""
    with SessionLocal() as s:
        o = s.get(Order, oid); o.rzp_order_id = f"order_{oid}"; s.commit()
    r = c.post(f"/orders/{oid}/verify", headers=buyer, json={"razorpay_order_id": f"order_{oid}", "razorpay_payment_id": "pay_1", "razorpay_signature": sig("secret", f"order_{oid}|pay_1")})
    assert r.status_code == 200 and r.json()["paid"], r.text

ITEM = {"title": "Lamp", "start_price": 100, "increment": 10, "buy_now": 500, "minutes": 10, "category": "Tech"}
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32

def test_account_clock_and_password(client):
    assert abs(client.get("/time").json()["now"] / 1000 - __import__("time").time()) < 5
    h = reg(client, "Pat", "pat@x.in")
    assert client.post("/auth/login", json={"email": "pat@x.in", "password": "password123"}).status_code == 200
    assert client.post("/me/password", headers=h, json={"current": "nope", "new": "newpassword1"}).status_code == 400
    new = client.post("/me/password", headers=h, json={"current": "password123", "new": "newpassword1"}).json()["token"]
    assert client.get("/me", headers=h).status_code == 401                       # old session signed out
    assert client.get("/me", headers={"Authorization": "Bearer " + new}).status_code == 200
    assert client.post("/auth/login", json={"email": "pat@x.in", "password": "newpassword1"}).status_code == 200
    assert client.post("/uploads", headers={"Authorization": "Bearer " + new}, files={"file": ("x.png", b"not an image", "image/png")}).status_code == 400

def test_buyer_seller_payment_shipping(client):
    seller, buyer, other = reg(client, "Seller", "s@x.in", "seller"), reg(client, "Buyer", "b@x.in"), reg(client, "Other", "o@x.in")
    assert client.post("/items", headers=buyer, json=ITEM).status_code == 403
    assert client.post("/items", headers=seller, json={**ITEM, "category": "Cars"}).status_code == 422
    up = client.post("/uploads", headers=seller, files={"file": ("lamp.png", PNG, "image/png")}).json()
    it = client.post("/items", headers=seller, json={**ITEM, "image": up["url"]}).json()
    iid = it["id"]
    assert it["category"] == "Tech" and it["image"].endswith(up["url"])
    assert client.get("/items?category=Tech").json()[0]["id"] == iid and client.get("/items?category=Watches").json() == []
    assert client.post(f"/items/{iid}/bid", headers=seller, json={"amount": 100}).status_code == 400
    assert client.post(f"/items/{iid}/bid", headers=buyer, json={"amount": 100}).json()["leader"] == "Buyer"
    assert client.post(f"/items/{iid}/bid", headers=other, json={"amount": 105}).status_code == 400      # minimum step
    assert client.post(f"/items/{iid}/bid", headers=other, json={"amount": 110}).status_code == 200
    assert any("outbid" in n["text"] for n in client.get("/notifications", headers=buyer).json())
    assert client.post(f"/items/{iid}/buy", headers=buyer).status_code == 200
    o = client.get("/seller/orders", headers=seller).json()[0]
    url = f"/orders/{o['id']}/status"
    assert client.patch(url, headers=seller, json={"status": "packed"}).status_code == 400              # unpaid
    assert client.post(f"/orders/{o['id']}/verify", headers=buyer, json={"razorpay_order_id": "order_9", "razorpay_payment_id": "p", "razorpay_signature": "x"}).status_code == 404
    with SessionLocal() as s:
        x = s.get(Order, o["id"]); x.rzp_order_id = f"order_{o['id']}"; s.commit()
    bad = client.post(f"/orders/{o['id']}/verify", headers=buyer, json={"razorpay_order_id": f"order_{o['id']}", "razorpay_payment_id": "p", "razorpay_signature": "forged"})
    assert bad.status_code == 400                                                                        # forged signature
    body = json.dumps({"event": "payment.captured", "payload": {"payment": {"entity": {"id": "pay_9", "order_id": f"order_{o['id']}"}}}}).encode()
    assert client.post("/razorpay/webhook", content=body, headers={"X-Razorpay-Signature": "nope"}).status_code == 400
    assert client.post("/razorpay/webhook", content=body, headers={"X-Razorpay-Signature": sig("whsec", body)}).status_code == 200
    assert client.get("/orders", headers=buyer).json()[0]["paid"] is True
    assert client.patch(url, headers=seller, json={"status": "packed"}).status_code == 200
    assert client.patch(url, headers=seller, json={"status": "shipped"}).status_code == 400
    assert client.patch(url, headers=seller, json={"status": "shipped", "courier": "DTDC", "tracking": "D123"}).status_code == 200
    assert client.patch(url, headers=buyer, json={"status": "delivered"}).status_code == 403
    assert client.patch(url, headers=seller, json={"status": "delivered"}).json()["status"] == "delivered"

def test_shows_and_products(client):
    seller, buyer = reg(client, "Seller2", "s2@x.in", "seller"), reg(client, "Buyer2", "b2@x.in")
    show = client.post("/shows", headers=seller, json={"title": "Later", "starts_at": "2999-01-01T10:00:00Z"}).json()
    it = client.post("/items", headers=seller, json={**ITEM, "show_id": show["id"]}).json()
    assert it["status"] == "scheduled"
    assert client.post(f"/items/{it['id']}/bid", headers=buyer, json={"amount": 100}).status_code == 400
    assert client.patch(f"/items/{it['id']}", headers=seller, json={"title": "Better lamp", "buy_now": 800}).json()["title"] == "Better lamp"
    assert client.post(f"/shows/{show['id']}/start", headers=seller).json()["status"] == "live"
    assert client.post(f"/items/{it['id']}/bid", headers=buyer, json={"amount": 100}).status_code == 200
    assert client.post(f"/shows/{show['id']}/end", headers=seller).json()["status"] == "ended"       # auction closes -> order for winner
    assert any(o["title"] == "Better lamp" and not o["paid"] for o in client.get("/orders", headers=buyer).json())

def test_posts_feed(client):
    a, b = reg(client, "Ana", "a@x.in"), reg(client, "Ben", "bn@x.in")
    url = client.post("/uploads", headers=a, files={"file": ("p.png", PNG, "image/png")}).json()["url"]
    assert client.post("/posts", headers=a, json={"caption": "hi", "media": "/uploads/../etc/passwd"}).status_code == 400
    p = client.post("/posts", headers=a, json={"caption": "My kicks", "media": url}).json()
    assert p["mine"] and p["kind"] == "image"
    assert client.get("/posts").json()[0]["mine"] is False                                           # guests can browse
    assert client.post(f"/posts/{p['id']}/like", headers=b).json() == {"liked": True, "likes": 1}
    assert client.post(f"/posts/{p['id']}/like", headers=b).json() == {"liked": False, "likes": 0}
    client.post(f"/posts/{p['id']}/like", headers=b)
    c = client.post(f"/posts/{p['id']}/comments", headers=b, json={"text": "Nice!"}).json()
    assert c["author"] == "Ben" and len(client.get(f"/posts/{p['id']}/comments").json()) == 1
    assert client.get("/posts?following=true", headers=b).json() == []
    uid = p["user_id"]
    assert client.post(f"/users/{uid}/follow", headers=a).status_code == 400                         # not yourself
    assert client.post(f"/users/{uid}/follow", headers=b).json() == {"following": True}
    feed = client.get("/posts?following=true", headers=b).json()
    assert feed[0]["id"] == p["id"] and feed[0]["liked"] and feed[0]["following"] and feed[0]["likes"] == 1 and feed[0]["comments"] == 1
    assert client.delete(f"/posts/{p['id']}", headers=b).status_code == 404                          # not yours
    assert client.delete(f"/posts/{p['id']}", headers=a).status_code == 200
    assert client.get("/posts").json() == []

def test_avatars_in_rooms_chat_and_posts(client):
    seller, buyer = reg(client, "Seller3", "s3@x.in", "seller"), reg(client, "Fan", "fan@x.in")
    assert client.put("/me/avatar", headers=buyer, json={"avatar": "/uploads/../x.png"}).status_code == 400
    url = client.post("/uploads", headers=buyer, files={"file": ("me.png", PNG, "image/png")}).json()["url"]
    me = client.put("/me/avatar", headers=buyer, json={"avatar": url}).json()
    assert me["avatar"].endswith(url)
    sv = client.post("/uploads", headers=seller, files={"file": ("s.png", PNG, "image/png")}).json()["url"]
    client.put("/me/avatar", headers=seller, json={"avatar": sv})
    assert client.post("/items", headers=seller, json=ITEM).status_code == 200   # creates the seller's live show
    show = [x for x in client.get("/streams").json() if x["host"] == "Seller3"][0]
    assert show["host_avatar"].endswith(sv) and client.get(f"/streams/{show['id']}").json()["host_avatar"].endswith(sv)
    token = buyer["Authorization"].split()[1]
    with client.websocket_connect(f"/ws/{show['id']}?token={token}") as ws:
        p = ws.receive_json()
        assert p["type"] == "presence" and p["count"] == 1 and p["viewers"][0]["avatar"].endswith(url)
        ws.send_text("hello room")
        m = ws.receive_json()
        assert m["type"] == "chat" and m["name"] == "Fan" and m["avatar"].endswith(url)
    post = client.post("/posts", headers=buyer, json={"caption": "x", "media": url}).json()
    c = client.post(f"/posts/{post['id']}/comments", headers=seller, json={"text": "nice"}).json()
    assert c["avatar"].endswith(sv) and client.get("/posts").json()[0]["author_avatar"].endswith(url)
    assert client.delete("/me/avatar", headers=buyer).json()["avatar"] == ""
