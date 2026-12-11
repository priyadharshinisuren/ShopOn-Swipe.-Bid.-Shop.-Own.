import { useEffect, useRef, useState } from "react";
import { api, inr, wsUrl, getApi, setApi, DEFAULT_API, now, syncClock, upload } from "./api";

function Logo({ size = 30 }) {
  return <span className="logo" aria-label="ShopOn"><img src="/icon.svg" alt="" width={size} height={size} /><b>Shop<i>On</i></b></span>;
}

function Avatar({ src, name = "?", size = 32 }) {
  return <span className="av" style={{ width: size, height: size, fontSize: size * 0.42 }}>{src ? <img src={src} alt="" /> : (name.trim()[0] || "?").toUpperCase()}</span>;
}

function AvatarEditor({ user, refresh, toast }) {
  const pick = async (e) => {
    const f = e.target.files[0]; if (!f) return;
    try { const url = await upload(f); await api("/me/avatar", { method: "PUT", body: { avatar: url } }); toast("Photo updated"); refresh(); } catch (x) { toast(x.message); }
  };
  return <div className="row"><Avatar src={user.avatar} name={user.name} size={72} /><label className="link">Change photo<input type="file" className="sr" accept="image/jpeg,image/png,image/webp" onChange={pick} /></label></div>;
}

function useLive(onMsg) {
  const cb = useRef(onMsg); cb.current = onMsg;
  useEffect(() => {
    let ws, stop = false, t;
    const open = () => { ws = new WebSocket(`${wsUrl()}/ws/0`); ws.onmessage = (e) => cb.current(JSON.parse(e.data)); ws.onclose = () => { if (!stop) t = setTimeout(open, 3000); }; };
    open();
    return () => { stop = true; clearTimeout(t); ws.close(); };
  }, []);
}

function useLeft(end) {
  const [n, setN] = useState(0);
  useEffect(() => {
    const t = () => setN(Math.max(0, Math.floor((new Date(end) - now()) / 1000)));
    t(); const h = setInterval(t, 500); return () => clearInterval(h);
  }, [end]);
  return n;
}
const clock = (s) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;

function LoginForm({ onAuth }) {
  const [mode, setMode] = useState("login");
  const [f, setF] = useState({ name: "", email: "", password: "" });
  const [err, setErr] = useState(""), [sell, setSell] = useState(false);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  const submit = async (e) => {
    e.preventDefault(); setErr("");
    try { const d = await api(`/auth/${mode}`, { method: "POST", body: { ...f, role: sell ? "seller" : "buyer" } }); localStorage.setItem("token", d.token); onAuth(d.user); }
    catch (x) { setErr(x.message); }
  };
  return (
    <form className="card form" onSubmit={submit}>
      <h2>Sign In to SHOPON</h2>
      {mode === "register" && <label>Name<input required value={f.name} onChange={set("name")} autoComplete="name" /></label>}
      <label>Email<input required type="email" value={f.email} onChange={set("email")} autoComplete="email" /></label>
      <label>Password<input required type="password" minLength={8} value={f.password} onChange={set("password")} autoComplete={mode === "login" ? "current-password" : "new-password"} /></label>
      {mode === "register" && <label className="chk"><input type="checkbox" checked={sell} onChange={(e) => setSell(e.target.checked)} /> I want to sell on SHOPON</label>}
      {err && <p className="err" role="alert">{err}</p>}
      <button className="btn">{mode === "login" ? "Sign In" : "Register & get 100 points"}</button>
      <button type="button" className="link" onClick={() => setMode(mode === "login" ? "register" : "login")}>{mode === "login" ? "New here? Register" : "Have an account? Sign in"}</button>
    </form>
  );
}

function TinderCard({ item, left, live, onBid, onPass }) {
  const [d, setD] = useState(0), [drag, setDrag] = useState(false), start = useRef(null);
  const down = (e) => { start.current = e.clientX; e.currentTarget.setPointerCapture(e.pointerId); setDrag(true); };
  const move = (e) => { if (start.current !== null) setD(e.clientX - start.current); };
  const up = () => {
    if (start.current === null) return;
    const x = d; start.current = null; setD(0); setDrag(false);
    if (x > 110) onBid(); else if (x < -110) onPass();
  };
  const op = (v) => Math.min(1, Math.max(0, v / 110));
  return (
    <div className="tcard" onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up}
      style={{ transform: `translateX(${d}px) rotate(${d / 18}deg)`, transition: drag ? "none" : "transform .25s" }}>
      <span className="stamp bid" style={{ opacity: op(d) }}>BID</span>
      <span className="stamp pass" style={{ opacity: op(-d) }}>PASS</span>
      <img src={item.image} alt="" draggable={false} />
      <div className="tinfo">
        <h3>{item.title}</h3>
        <p className="price">{inr(item.current)}</p>
        <p className="muted">{item.bids} bids{item.leader ? ` · ${item.leader} leads` : ""}</p>
      </div>
      <div className={"timer" + (live && left < 15 ? " hot" : "")}>{live ? clock(left) : item.status === "sold" ? "Sold" : item.status === "scheduled" ? "Soon" : "Ended"}</div>
      <p className="hint">Swipe right to bid {inr(item.next_bid)} · left to pass</p>
    </div>
  );
}

function Reel({ s, next, open, reload, refresh, toast, need }) {
  const cur = s.items.find((i) => i.status === "live") || s.items[s.items.length - 1];
  const left = useLeft(cur.ends_at);
  const live = cur.status === "live" && left > 0;
  const act = async (path, body, msg) => {
    if (!need()) return;
    try { await api(path, { method: "POST", body }); toast(msg); refresh(); reload(); } catch (e) { toast(e.message); }
  };
  const bid = () => live && act(`/items/${cur.id}/bid`, { amount: cur.next_bid }, `Bid placed ${inr(cur.next_bid)} · +5 points`);
  const buy = () => live && act(`/items/${cur.id}/buy`, null, "Order placed · +50 points");
  return (
    <section className="reel">
      <video src={cur.video || s.video} poster={s.cover} autoPlay muted loop playsInline />
      <div className="shade" />
      <span className="live">LIVE</span>
      <span className="views">{s.viewers} watching</span>
      <div className="rbottom">
        <button className="host" onClick={() => need() && open(s.id)}><span className="ring"><Avatar src={s.host_avatar} name={s.host} size={44} /></span><span><b>@{s.host}</b><small>{s.title} · open room, chat & AI buddy</small></span></button>
        <TinderCard key={cur.id} item={cur} left={left} live={live} onBid={bid} onPass={next} />
        <div className="actions">
          <button className="round pass" onClick={next} aria-label="Pass, go to next stream">✕</button>
          <button className="round buy" onClick={buy} disabled={!live}>Buy {inr(cur.buy_now)}</button>
          <button className="round go" onClick={bid} disabled={!live} aria-label={`Bid ${inr(cur.next_bid)}`}>Bid</button>
        </div>
      </div>
    </section>
  );
}

function Feed({ open, refresh, toast, need, q }) {
  const [streams, setStreams] = useState([]), box = useRef();
  const load = async () => {
    const l = await api("/streams");
    const all = await Promise.all(l.map((x) => api(`/streams/${x.id}`).then((d) => ({ ...x, ...d }))));
    setStreams(all.filter((x) => x.status === "live" && x.items.length));
  };
  useEffect(() => { load(); const h = setInterval(load, 15000); return () => clearInterval(h); }, []);
  useLive((m) => {
    if (m.type === "item") setStreams((ss) => ss.map((x) => (x.id === m.stream_id ? { ...x, items: x.items.map((i) => (i.id === m.id ? m : i)) } : x)));
    else if (m.type === "show") load();
  });
  const next = () => box.current.scrollBy({ top: box.current.clientHeight, behavior: "smooth" });
  return (
    <div className="reels" ref={box}>
      {streams.filter((s) => !q || `${s.title} ${s.host}`.toLowerCase().includes(q.toLowerCase())).map((s) => <Reel key={s.id} s={s} next={next} open={open} reload={load} refresh={refresh} toast={toast} need={need} />)}
    </div>
  );
}

function SwipeBid({ label, onDone, disabled }) {
  const track = useRef(), drag = useRef(false);
  const [x, setX] = useState(0);
  const max = () => track.current.offsetWidth - 56;
  const move = (e) => {
    if (!drag.current) return;
    const r = track.current.getBoundingClientRect();
    setX(Math.max(0, Math.min(max(), e.clientX - r.left - 28)));
  };
  const up = () => {
    if (!drag.current) return;
    drag.current = false;
    if (x > max() * 0.85) onDone();
    setX(0);
  };
  return (
    <div className={"swipe" + (disabled ? " off" : "")} ref={track} onPointerMove={move} onPointerUp={up} onPointerCancel={up}>
      <span>{label}</span>
      <div className="knob" style={{ transform: `translateX(${x}px)` }}
        onPointerDown={(e) => { if (disabled) return; drag.current = true; e.currentTarget.setPointerCapture(e.pointerId); }}>›››</div>
      <button className="sr" onClick={onDone} disabled={disabled}>{label}</button>
    </div>
  );
}

function Room({ id, refresh, toast }) {
  const [s, setS] = useState(null), [chat, setChat] = useState([]), [tab, setTab] = useState("chat"), [pres, setPres] = useState({ viewers: [], count: 0 });
  const [txt, setTxt] = useState(""), [ai, setAi] = useState([{ r: "bot", t: "Hi! Ask me what to bid, how much to spend, or whether Buy Now is worth it." }]);
  const ws = useRef();
  useEffect(() => {
    const load = () => api(`/streams/${id}`).then(setS);
    load(); const poll = setInterval(load, 5000);
    const w = new WebSocket(`${wsUrl()}/ws/${id}?token=${localStorage.getItem("token")}`); ws.current = w;
    w.onmessage = (e) => {
      const m = JSON.parse(e.data);
      if (m.type === "presence") setPres(m);
      else if (m.type === "item") setS((p) => p && { ...p, items: p.items.map((i) => (i.id === m.id ? m : i)) });
      else setChat((c) => [...c.slice(-60), m]);
    };
    return () => { clearInterval(poll); w.close(); };
  }, [id]);
  const cur = s && (s.items.find((i) => i.status === "live") || s.items[s.items.length - 1]);
  const left = useLeft(cur?.ends_at);
  if (!s) return <p className="muted">Loading stream…</p>;
  if (!cur) return <p className="muted">No items in this show yet.</p>;
  const act = async (path, body, msg) => {
    try { await api(path, { method: "POST", body }); refresh(); toast(msg); } catch (e) { toast(e.message); }
  };
  const live = cur.status === "live" && left > 0;
  const send = async (e) => {
    e.preventDefault(); if (!txt.trim()) return;
    const t = txt; setTxt("");
    if (tab === "chat") return ws.current.send(t);
    setAi((a) => [...a, { r: "me", t }]);
    try { const d = await api("/ai/assist", { method: "POST", body: { message: t, stream_id: id } }); setAi((a) => [...a, { r: "bot", t: d.reply }]); }
    catch (x) { setAi((a) => [...a, { r: "bot", t: x.message }]); }
  };
  return (
    <div className="room">
      <div className="video">
        <video src={cur.video || s.video} autoPlay muted loop playsInline />
        <span className="live">LIVE</span>
        <span className="vtitle"><span className="ring"><Avatar src={s.host_avatar} name={s.host} size={40} /></span><span><b>{s.title}</b><small>@{s.host}</small></span></span>
        <div className="viewers" aria-label={`${pres.count} watching`}>{pres.viewers.map((v) => <Avatar key={v.name} src={v.avatar} name={v.name} size={24} />)}<small>{pres.count} watching</small></div>
      </div>
      <aside className="panel">
        <div className="card item">
          <img src={cur.image} alt={cur.title} />
          <div className="info">
            <h3>{cur.title}</h3>
            <p className="price">{inr(cur.current)}</p>
            <p className="muted">{cur.bids} bids{cur.leader ? ` · ${cur.leader} leads` : ""}</p>
          </div>
          <div className={"timer" + (live && left < 15 ? " hot" : "")}>{live ? clock(left) : cur.status === "sold" ? "Sold" : cur.status === "scheduled" ? "Soon" : "Ended"}</div>
        </div>
        <SwipeBid disabled={!live} label={`Swipe to bid ${inr(cur.next_bid)}`} onDone={() => act(`/items/${cur.id}/bid`, { amount: cur.next_bid }, "Bid placed · +5 points")} />
        <button className="btn ghost" disabled={!live} onClick={() => act(`/items/${cur.id}/buy`, null, "Order placed · +50 points")}>Buy now {inr(cur.buy_now)}</button>
        <div className="lineup">{s.items.map((i) => <span key={i.id} className={i.id === cur.id ? "on" : ""}>{i.title} · {i.status}</span>)}</div>
        <div className="tabs" role="tablist">
          <button className={tab === "chat" ? "on" : ""} onClick={() => setTab("chat")}>Live chat</button>
          <button className={tab === "ai" ? "on" : ""} onClick={() => setTab("ai")}>AI buddy</button>
        </div>
        <div className="msgs" aria-live="polite">
          {tab === "chat" ? chat.map((m, i) => <p key={i} className="cm"><Avatar src={m.avatar} name={m.name} size={24} /><span><b>{m.name}</b> {m.text}</span></p>)
            : ai.map((m, i) => <p key={i} className={m.r}>{m.t}</p>)}
        </div>
        <form className="send" onSubmit={send}>
          <input value={txt} onChange={(e) => setTxt(e.target.value)} placeholder={tab === "chat" ? "Say something to the room" : "Ask the AI buddy"} />
          <button className="btn">Send</button>
        </form>
      </aside>
    </div>
  );
}

function Rewards({ refresh, toast }) {
  const [r, setR] = useState(null);
  const load = () => api("/rewards").then(setR);
  useEffect(() => { load(); }, []);
  if (!r) return null;
  const claim = async (k) => { try { await api(`/rewards/claim/${k}`, { method: "POST" }); toast("Reward added"); load(); refresh(); } catch (e) { toast(e.message); } };
  return (
    <section>
      <h2 className="h">Rewards & challenges</h2>
      <div className="card big"><span>Your points</span><b>{r.points}</b></div>
      {r.challenges.map((c) => (
        <div key={c.key} className="card chal">
          <div><b>{c.title}</b><p className="muted">+{c.reward} points</p>
            <div className="bar"><i style={{ width: `${(c.progress / c.target) * 100}%` }} /></div></div>
          <button className="btn" disabled={c.claimed || c.progress < c.target} onClick={() => claim(c.key)}>
            {c.claimed ? "Claimed" : c.progress < c.target ? `${c.progress}/${c.target}` : "Claim"}
          </button>
        </div>
      ))}
    </section>
  );
}

const Ic = ({ d }) => <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden><path d={d} /></svg>;
const P = { feed: "M12 3c1 4 5 5 5 10a5 5 0 01-10 0c0-2 1-3 2-4 0 2 1 3 2 3 0-3-1-5 1-9z", shop: "M12 21a9 9 0 100-18 9 9 0 000 18zM15 9l-2 5-4 1 2-5z",
  plus: "M12 5v14M5 12h14", orders: "M6 8h12l-1 12H7zM9 8a3 3 0 016 0", user: "M12 12a4 4 0 100-8 4 4 0 000 8zM4 21a8 8 0 0116 0",
  bell: "M6 16v-5a6 6 0 0112 0v5l2 2H4zM10 21h4", cart: "M3 4h3l2 12h10l2-8H7M10 20h.01M17 20h.01",
  heart: "M12 21s-7-4.4-9-9a5 5 0 019-3 5 5 0 019 3c-2 4.6-9 9-9 9z", chat: "M21 12a8 8 0 01-11.6 7.1L3 21l1.9-5.4A8 8 0 1121 12z", trash: "M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3" };

function Shop({ q, open, add, need }) {
  const [items, setItems] = useState([]), [soon, setSoon] = useState([]), [cat, setCat] = useState("");
  useEffect(() => { const h = setTimeout(() => api(`/items?q=${encodeURIComponent(q)}&category=${cat}`).then(setItems), 250); return () => clearTimeout(h); }, [q, cat]);
  useEffect(() => { api("/streams").then((l) => setSoon(l.filter((x) => x.status === "scheduled"))); }, []);
  useLive((m) => { if (m.type === "item") setItems((is) => is.map((i) => (i.id === m.id ? m : i))); });
  return (
    <div className="page"><h2 className="h">Shop</h2>
      <div className="chips">{["", ...CATS].map((c) => <button key={c} className={cat === c ? "on" : ""} onClick={() => setCat(c)}>{c || "All"}</button>)}</div>
      {soon.length > 0 && <div className="lineup">{soon.map((x) => <span key={x.id}>⏰ {x.title} · {new Date(x.starts_at).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" })}</span>)}</div>}
      {!items.length && <p className="muted">No products found.</p>}
      <div className="pgrid">{items.map((i) => (
        <div className="card prod" key={i.id}>
          <img src={i.image} alt={i.title} />
          <b>{i.title}</b>
          <span className="price sm">{i.status === "live" ? inr(i.current) : i.status === "sold" ? "Sold" : i.status === "scheduled" ? "Starts soon" : "Ended"}</span>
          <small className="muted">Buy now {inr(i.buy_now)}</small>
          <div className="row">
            <button className="btn sm" onClick={() => need() && open(i.stream_id)}>Watch</button>
            <button className="btn sm ghost" disabled={i.status !== "live"} onClick={() => add(i.id)}>Add to cart</button>
          </div>
        </div>))}
      </div>
    </div>
  );
}

const STEPS = ["placed", "packed", "shipped", "delivered"];
const NEXT = { placed: "packed", packed: "shipped", shipped: "delivered" };
const Steps = ({ s }) => <div className="steps" aria-label={`Order ${s}`}>{STEPS.map((x, i) => <span key={x} className={i <= STEPS.indexOf(s) ? "on" : ""}>{x}</span>)}</div>;

function BecomeSeller({ refresh, toast }) {
  const go = async () => { try { await api("/me/become-seller", { method: "POST" }); toast("You're a seller now"); refresh(); } catch (e) { toast(e.message); } };
  return <div className="page"><h2 className="h">Sell on SHOPON</h2><div className="card form"><p>Run live shows, list products and auction them to buyers across India.</p><button className="btn" onClick={go}>Become a seller</button></div></div>;
}

function SellerHub({ toast }) {
  const [sub, setSub] = useState("products");
  return (
    <div className="page"><h2 className="h">Seller hub</h2>
      <div className="tabs" role="tablist">{["products", "shows", "orders"].map((k) => <button key={k} className={sub === k ? "on" : ""} onClick={() => setSub(k)}>{k[0].toUpperCase() + k.slice(1)}</button>)}</div>
      {sub === "products" ? <SellerProducts toast={toast} /> : sub === "shows" ? <SellerShows toast={toast} /> : <SellerOrders toast={toast} />}
    </div>
  );
}

function SellerProducts({ toast }) {
  const blank = { title: "", image: "", video: "", category: "Collectibles", start_price: "", increment: "50", buy_now: "", minutes: "30", show_id: "" };
  const [items, setItems] = useState([]), [shows, setShows] = useState([]), [edit, setEdit] = useState(null), [f, setF] = useState(blank);
  const load = () => { api("/seller/items").then(setItems); api("/seller/shows").then(setShows); };
  useEffect(() => { load(); }, []);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  const run = async (fn, msg) => { try { await fn(); toast(msg); load(); } catch (e) { toast(e.message); } };
  const add = (e) => { e.preventDefault(); run(() => api("/items", { method: "POST", body: { ...f, start_price: +f.start_price, increment: +f.increment, buy_now: +f.buy_now, minutes: +f.minutes, show_id: f.show_id ? +f.show_id : null } }).then(() => setF(blank)), "Product added"); };
  const save = (e) => { e.preventDefault(); run(() => api(`/items/${edit.id}`, { method: "PATCH", body: { title: edit.title, start_price: +edit.start, increment: +edit.increment, buy_now: +edit.buy_now } }).then(() => setEdit(null)), "Saved"); };
  return (
    <>
      <form className="card form" onSubmit={add}><h3>Add a product</h3>
        <label>Name<input required value={f.title} onChange={set("title")} /></label>
        <FileField label="Photo (JPG, PNG, WebP · 5 MB)" accept="image/jpeg,image/png,image/webp" value={f.image} onChange={(v) => setF({ ...f, image: v })} toast={toast} />
        <FileField label="Video (optional · MP4/WebM · 50 MB)" accept="video/mp4,video/webm" value={f.video} onChange={(v) => setF({ ...f, video: v })} toast={toast} />
        <label>Category<select value={f.category} onChange={set("category")}>{CATS.map((c) => <option key={c}>{c}</option>)}</select></label>
        <div className="row"><label>Start ₹<input required type="number" min="1" value={f.start_price} onChange={set("start_price")} /></label>
          <label>Step ₹<input required type="number" min="1" value={f.increment} onChange={set("increment")} /></label></div>
        <div className="row"><label>Buy now ₹<input required type="number" min="1" value={f.buy_now} onChange={set("buy_now")} /></label>
          <label>Minutes<input required type="number" min="1" max="1440" value={f.minutes} onChange={set("minutes")} /></label></div>
        <label>Live show<select value={f.show_id} onChange={set("show_id")}><option value="">Quick live show (starts now)</option>
          {shows.filter((x) => x.status !== "ended").map((x) => <option key={x.id} value={x.id}>{x.title} ({x.status})</option>)}</select></label>
        <button className="btn">Add product</button>
      </form>
      {items.map((i) => {
        const free = i.bids === 0 && i.status !== "sold";
        return (
          <div key={i.id} className="card order">
            <div className="row2"><img src={i.image} alt="" /><div><b>{i.title}</b><p className="muted">{inr(i.current)} · {i.bids} bids · buy now {inr(i.buy_now)}</p></div><span className="badge">{i.status}</span></div>
            {edit?.id === i.id ? (
              <form className="form" onSubmit={save}>
                <input value={edit.title} onChange={(e) => setEdit({ ...edit, title: e.target.value })} aria-label="Name" />
                <div className="row"><input type="number" value={edit.start} onChange={(e) => setEdit({ ...edit, start: e.target.value })} aria-label="Start price" />
                  <input type="number" value={edit.increment} onChange={(e) => setEdit({ ...edit, increment: e.target.value })} aria-label="Step" />
                  <input type="number" value={edit.buy_now} onChange={(e) => setEdit({ ...edit, buy_now: e.target.value })} aria-label="Buy now" /></div>
                <div className="row"><button className="btn sm">Save</button><button type="button" className="link" onClick={() => setEdit(null)}>Cancel</button></div>
              </form>
            ) : (
              <div className="row">
                {free && <button className="btn sm ghost" onClick={() => setEdit({ id: i.id, title: i.title, start: i.current, increment: i.increment, buy_now: i.buy_now })}>Edit</button>}
                {free && <button className="btn sm ghost" onClick={() => run(() => api(`/items/${i.id}`, { method: "DELETE" }), "Deleted")}>Delete</button>}
                {i.status === "ended" && <button className="btn sm" onClick={() => run(() => api(`/items/${i.id}/relist`, { method: "POST" }), "Relisted")}>Relist</button>}
              </div>
            )}
          </div>
        );
      })}
    </>
  );
}

function SellerShows({ toast }) {
  const [rows, setRows] = useState([]), [title, setTitle] = useState(""), [when, setWhen] = useState("");
  const load = () => api("/seller/shows").then(setRows);
  useEffect(() => { load(); }, []);
  const run = async (fn, msg) => { try { await fn(); toast(msg); load(); } catch (e) { toast(e.message); } };
  const create = (e) => { e.preventDefault(); run(() => api("/shows", { method: "POST", body: { title, starts_at: when ? new Date(when).toISOString() : null } }).then(() => { setTitle(""); setWhen(""); }), when ? "Show scheduled" : "Show created (live once it has products)"); };
  return (
    <>
      <form className="card form" onSubmit={create}><h3>Create a live show</h3>
        <label>Title<input required value={title} onChange={(e) => setTitle(e.target.value)} /></label>
        <label>Schedule for later (optional)<input type="datetime-local" value={when} onChange={(e) => setWhen(e.target.value)} /></label>
        <button className="btn">{when ? "Schedule show" : "Go live now"}</button>
      </form>
      {rows.map((x) => (
        <div key={x.id} className="card row2" style={{ gridTemplateColumns: "1fr auto" }}>
          <div><b>{x.title}</b><p className="muted">{x.items} products{x.starts_at ? ` · ${new Date(x.starts_at).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" })}` : ""}</p></div>
          <div className="row"><span className="badge">{x.status}</span>
            {x.status === "scheduled" && <button className="btn sm" onClick={() => run(() => api(`/shows/${x.id}/start`, { method: "POST" }), "You're live!")}>Start</button>}
            {x.status !== "ended" && <button className="btn sm ghost" onClick={() => run(() => api(`/shows/${x.id}/end`, { method: "POST" }), "Show ended")}>End</button>}</div>
        </div>
      ))}
    </>
  );
}

function SellerOrders({ toast }) {
  const [rows, setRows] = useState([]), [ship, setShip] = useState({});
  const load = () => api("/seller/orders").then(setRows).catch(() => {});
  useEffect(() => { load(); const h = setInterval(load, 15000); return () => clearInterval(h); }, []);
  const advance = async (o) => {
    const f = ship[o.id] || {};
    try { await api(`/orders/${o.id}/status`, { method: "PATCH", body: { status: NEXT[o.status], courier: f.courier || "", tracking: f.tracking || "" } }); toast(`Marked ${NEXT[o.status]}`); load(); } catch (e) { toast(e.message); }
  };
  const setF = (id, k) => (e) => setShip({ ...ship, [id]: { ...ship[id], [k]: e.target.value } });
  return (
    <>
      {!rows.length && <p className="muted">No orders yet. Orders appear here when a buyer wins or buys one of your products.</p>}
      {rows.map((o) => (
        <div key={o.id} className="card order">
          <div className="row2"><img src={o.image} alt="" /><div><b>{o.title}</b><p className="muted">{o.buyer} · {inr(o.amount)} · <span className={"badge" + (o.paid ? "" : " warn")}>{o.paid ? "Paid" : "Awaiting payment"}</span></p></div></div>
          <p className="muted">Ship to: {o.ship_to || "—"}</p>
          <Steps s={o.status} />
          {o.tracking && <p className="muted">{o.courier} · {o.tracking}</p>}
          {NEXT[o.status] === "shipped" && <div className="row"><input placeholder="Courier" value={ship[o.id]?.courier || ""} onChange={setF(o.id, "courier")} aria-label="Courier" />
            <input placeholder="Tracking no." value={ship[o.id]?.tracking || ""} onChange={setF(o.id, "tracking")} aria-label="Tracking number" /></div>}
          {NEXT[o.status] && <button className="btn sm" disabled={o.status === "placed" && !o.paid} onClick={() => advance(o)}>Mark as {NEXT[o.status]}</button>}
        </div>
      ))}
    </>
  );
}

const CATS = ["Sneakers", "Fashion", "Watches", "Collectibles", "Tech"];

function FileField({ label, accept, value, onChange, toast }) {
  const [busy, setBusy] = useState(false);
  const pick = async (e) => {
    const file = e.target.files[0]; if (!file) return;
    setBusy(true);
    try { onChange(await upload(file)); } catch (x) { toast(x.message); onChange(""); }
    setBusy(false);
  };
  return <label>{label}<input type="file" accept={accept} onChange={pick} />{busy ? <small className="muted">Uploading…</small> : value && <small className="muted">Uploaded ✓</small>}</label>;
}

function PasswordForm({ toast }) {
  const [cur, setCur] = useState(""), [nw, setNw] = useState("");
  const submit = async (e) => {
    e.preventDefault();
    try { const d = await api("/me/password", { method: "POST", body: { current: cur, new: nw } }); localStorage.setItem("token", d.token); toast("Password changed"); setCur(""); setNw(""); }
    catch (x) { toast(x.message); }
  };
  return (
    <form className="card form" onSubmit={submit}><h3>Change password</h3>
      <label>Current password<input type="password" required value={cur} onChange={(e) => setCur(e.target.value)} autoComplete="current-password" /></label>
      <label>New password (8+ characters)<input type="password" required minLength={8} value={nw} onChange={(e) => setNw(e.target.value)} autoComplete="new-password" /></label>
      <button className="btn sm">Update password</button>
    </form>
  );
}

function Home(props) {
  const [mode, setMode] = useState("live");
  const pick = (m) => { if (m === "following" && !props.need()) return; setMode(m); };
  return (
    <div className="home">
      <div className="seg" role="tablist">{[["live", "Live"], ["posts", "For you"], ["following", "Following"]].map(([k, l]) => <button key={k} className={mode === k ? "on" : ""} onClick={() => pick(k)}>{l}</button>)}</div>
      {mode === "live" ? <Feed {...props} /> : <Posts key={mode} following={mode === "following"} need={props.need} toast={props.toast} />}
    </div>
  );
}

function Post({ p, patch, reload, need, toast, openComments }) {
  const ref = useRef();
  useEffect(() => {
    const v = ref.current; if (!v) return;
    const io = new IntersectionObserver(([e]) => (e.isIntersecting ? v.play().catch(() => {}) : v.pause()), { threshold: 0.6 });
    io.observe(v); return () => io.disconnect();
  }, [p.id]);
  const like = async () => { if (!need()) return; try { const d = await api(`/posts/${p.id}/like`, { method: "POST" }); patch(p.id, { liked: d.liked, likes: d.likes }); } catch (e) { toast(e.message); } };
  const follow = async () => { if (!need()) return; try { await api(`/users/${p.user_id}/follow`, { method: "POST" }); reload(); } catch (e) { toast(e.message); } };
  const del = async () => { if (!window.confirm("Delete this post?")) return; try { await api(`/posts/${p.id}`, { method: "DELETE" }); toast("Post deleted"); reload(); } catch (e) { toast(e.message); } };
  return (
    <section className="reel">
      {p.kind === "video"
        ? <video ref={ref} src={p.media} loop muted playsInline onClick={(e) => { e.currentTarget.muted = !e.currentTarget.muted; }} />
        : <img className="pmedia" src={p.media} alt={p.caption || "Post"} />}
      <div className="shade" />
      <div className="rail">
        <button className={p.liked ? "on" : ""} onClick={like} aria-label={`Like, ${p.likes} likes`}><Ic d={P.heart} /><small>{p.likes}</small></button>
        <button onClick={() => openComments(p)} aria-label={`Comments, ${p.comments}`}><Ic d={P.chat} /><small>{p.comments}</small></button>
        {p.mine && <button onClick={del} aria-label="Delete post"><Ic d={P.trash} /></button>}
      </div>
      <div className="rbottom">
        <div className="row"><Avatar src={p.author_avatar} name={p.author} size={36} /><b>@{p.author}</b>{!p.mine && <button className="btn sm ghost" onClick={follow}>{p.following ? "Following" : "Follow"}</button>}</div>
        {p.caption && <p className="pcap">{p.caption}</p>}
      </div>
    </section>
  );
}

function Posts({ following, need, toast }) {
  const [rows, setRows] = useState(null), [cm, setCm] = useState(null), [compose, setCompose] = useState(false);
  const load = () => api(`/posts${following ? "?following=true" : ""}`).then(setRows).catch((e) => { setRows([]); toast(e.message); });
  useEffect(() => { load(); }, []);
  const patch = (id, ch) => setRows((r) => r.map((x) => (x.id === id ? { ...x, ...ch } : x)));
  return (
    <>
      <div className="reels">
        {rows && !rows.length && <p className="muted center">{following ? "Follow creators to see their posts here." : "No posts yet. Be the first to post!"}</p>}
        {rows?.map((p) => <Post key={p.id} p={p} patch={patch} reload={load} need={need} toast={toast} openComments={setCm} />)}
      </div>
      <button className="fab" onClick={() => need() && setCompose(true)}>＋ Post</button>
      {cm && <Comments post={cm} close={() => setCm(null)} need={need} toast={toast} bump={(n) => patch(cm.id, { comments: n })} />}
      {compose && <Compose close={() => setCompose(false)} toast={toast} done={() => { setCompose(false); load(); }} />}
    </>
  );
}

function Comments({ post, close, need, toast, bump }) {
  const [rows, setRows] = useState([]), [t, setT] = useState("");
  useEffect(() => { api(`/posts/${post.id}/comments`).then(setRows).catch(() => {}); }, []);
  const send = async (e) => {
    e.preventDefault(); if (!need() || !t.trim()) return;
    try { const c = await api(`/posts/${post.id}/comments`, { method: "POST", body: { text: t } }); const n = [...rows, c]; setRows(n); bump(n.length); setT(""); } catch (x) { toast(x.message); }
  };
  return (
    <div className="sheet-bg" onClick={close}><div className="sheet" onClick={(e) => e.stopPropagation()} role="dialog" aria-label="Comments">
      <div className="row between"><h2 className="h">Comments</h2><button className="link" onClick={close}>Close</button></div>
      {!rows.length && <p className="muted">No comments yet.</p>}
      {rows.map((c) => <p key={c.id} className="cm"><Avatar src={c.avatar} name={c.author} size={28} /><span><b>{c.author}</b> {c.text}</span></p>)}
      <form className="send" onSubmit={send}><input value={t} onChange={(e) => setT(e.target.value)} placeholder="Add a comment" maxLength={300} aria-label="Comment" /><button className="btn sm">Send</button></form>
    </div></div>
  );
}

function Compose({ close, done, toast }) {
  const [media, setMedia] = useState(""), [caption, setCaption] = useState("");
  const submit = async (e) => { e.preventDefault(); try { await api("/posts", { method: "POST", body: { caption, media } }); toast("Posted"); done(); } catch (x) { toast(x.message); } };
  return (
    <div className="sheet-bg" onClick={close}><form className="sheet form" onClick={(e) => e.stopPropagation()} onSubmit={submit} role="dialog" aria-label="New post">
      <div className="row between"><h2 className="h">New post</h2><button type="button" className="link" onClick={close}>Close</button></div>
      <FileField label="Photo or video" accept="image/jpeg,image/png,image/webp,video/mp4,video/webm" value={media} onChange={setMedia} toast={toast} />
      <label>Caption<textarea rows={3} maxLength={300} value={caption} onChange={(e) => setCaption(e.target.value)} /></label>
      <button className="btn" disabled={!media}>Share</button>
    </form></div>
  );
}

function loadRzp() {
  return new Promise((res, rej) => {
    if (window.Razorpay) return res();
    const s = document.createElement("script"); s.src = "https://checkout.razorpay.com/v1/checkout.js";
    s.onload = res; s.onerror = () => rej(new Error("Couldn't load the payment window. Check your connection."));
    document.body.appendChild(s);
  });
}

function Orders({ toast }) {
  const [rows, setRows] = useState(null);
  const load = () => api("/orders").then(setRows).catch(() => {});
  useEffect(() => { load(); const h = setInterval(load, 15000); return () => clearInterval(h); }, []);
  const pay = async (o) => {
    try {
      const [cfg] = await Promise.all([api(`/orders/${o.id}/pay`, { method: "POST" }), loadRzp()]);
      new window.Razorpay({
        key: cfg.key, order_id: cfg.order_id, amount: cfg.amount, currency: "INR", name: "ShopOn", description: o.title,
        prefill: { name: cfg.contact_name, email: cfg.email }, theme: { color: "#C6FF00" },
        handler: async (r) => { try { await api(`/orders/${o.id}/verify`, { method: "POST", body: r }); toast("Payment received"); load(); } catch (e) { toast(e.message); } },
      }).open();
    } catch (e) { toast(e.message); }
  };
  return (
    <div className="page"><h2 className="h">Your orders</h2>
      {rows && !rows.length && <p className="muted">No orders yet. Win an auction or tap Buy now.</p>}
      {rows?.map((o) => (
        <div key={o.id} className="card order">
          <div className="row2"><img src={o.image} alt="" /><div><b>{o.title}</b><p className="muted">{o.kind === "auction" ? "Won auction" : "Bought now"} · {new Date(o.created).toLocaleDateString("en-IN")}</p></div><span className="price sm">{inr(o.amount)}</span></div>
          {o.paid ? <span className="badge" style={{ justifySelf: "start" }}>Paid</span> : <button className="btn" onClick={() => pay(o)}>Pay {inr(o.amount)}</button>}
          <Steps s={o.status} />
          {o.tracking && <p className="muted">Shipped via {o.courier} · Tracking {o.tracking}</p>}
        </div>
      ))}
    </div>
  );
}

function Profile({ user, setUser, refresh, toast }) {
  const [url, setUrl] = useState(""), [showDemo, setShowDemo] = useState(false), [addr, setAddr] = useState(user?.address || "");
  useEffect(() => setAddr(user?.address || ""), [user?.address]);
  const saveAddr = async (e) => { e.preventDefault(); try { await api("/me/address", { method: "PUT", body: { address: addr } }); toast("Address saved"); refresh(); } catch (x) { toast(x.message); } };
  useEffect(() => { api("/config").then((c) => setShowDemo(c.demo)).catch(() => {}); }, []);
  const demo = async (email) => {
    try { const d = await api("/auth/login", { method: "POST", body: { email, password: "demo123" } }); localStorage.setItem("token", d.token); setUser(d.user); }
    catch (e) { toast(e.message); }
  };
  return (
    <div className="page">
      {user ? (
        <div className="card form"><AvatarEditor user={user} refresh={refresh} toast={toast} /><h2 className="h">{user.name}</h2><p className="muted">{user.email} · {user.role} · ★ {user.points} points</p>
          <button className="btn ghost" onClick={() => { localStorage.removeItem("token"); setUser(null); }}>Log out</button></div>
      ) : <LoginForm onAuth={setUser} />}
      {user && <form className="card form" onSubmit={saveAddr}><h3>Shipping address</h3>
        <textarea required minLength={10} rows={3} value={addr} onChange={(e) => setAddr(e.target.value)} placeholder="House no, street, city, state, PIN code" aria-label="Shipping address" />
        <button className="btn sm">Save address</button></form>}
      {user && <PasswordForm toast={toast} />}
      {showDemo && <div className="card form"><h3>Quick Switch Demo Accounts</h3>
        <div className="row" style={{ flexWrap: "wrap" }}>{[["demo1@shopon.in", "Buyer 1"], ["demo2@shopon.in", "Buyer 2"], ["seller@shopon.in", "Seller"]].map(([e, l]) => <button key={e} className="btn sm ghost" onClick={() => demo(e)}>{l}</button>)}</div>
      </div>}
      {import.meta.env.DEV && <div className="card form"><h3>Backend API Endpoint</h3>
        <p className="muted">Current: {getApi()}</p>
        <div className="row"><input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="http://192.168.1.7:8000" aria-label="API URL" />
          <button className="btn sm" onClick={() => { setApi(url); location.reload(); }}>Apply</button></div>
        <button className="link" onClick={() => { setApi(""); location.reload(); }}>Reset Default ({DEFAULT_API})</button>
      </div>}
      {user && <Rewards refresh={refresh} toast={toast} />}
    </div>
  );
}

function Sheet({ kind, close, toast, refresh, countCart }) {
  const [rows, setRows] = useState(null);
  const load = () => api(kind === "cart" ? "/cart" : "/notifications").then(setRows).catch((e) => toast(e.message));
  useEffect(() => { load(); }, [kind]);
  const remove = async (id) => { await api(`/cart/${id}`, { method: "DELETE" }); load(); countCart(); };
  const checkout = async () => { try { const d = await api("/cart/checkout", { method: "POST" }); toast(`Bought ${d.bought} item(s)`); refresh(); countCart(); close(); } catch (e) { toast(e.message); } };
  const total = kind === "cart" && rows ? rows.reduce((a, i) => a + i.buy_now, 0) : 0;
  return (
    <div className="sheet-bg" onClick={close}><div className="sheet" onClick={(e) => e.stopPropagation()} role="dialog" aria-label={kind}>
      <div className="row between"><h2 className="h">{kind === "cart" ? "Your cart" : "Notifications"}</h2><button className="link" onClick={close}>Close</button></div>
      {rows && !rows.length && <p className="muted">Nothing here yet.</p>}
      {kind === "cart" ? rows?.map((i) => (
        <div key={i.id} className="card row2"><img src={i.image} alt="" /><div><b>{i.title}</b><p className="muted">{inr(i.buy_now)}</p></div><button className="link" onClick={() => remove(i.id)}>Remove</button></div>
      )) : rows?.map((n) => <div key={n.id} className="card"><p style={{ margin: 0 }}>{n.text}</p></div>)}
      {kind === "cart" && rows?.length > 0 && <button className="btn" onClick={checkout}>Checkout · {inr(total)}</button>}
    </div></div>
  );
}

export default function App() {
  const [user, setUser] = useState(null), [ready, setReady] = useState(false), [tab, setTab] = useState("feed");
  const [room, setRoom] = useState(null), [q, setQ] = useState(""), [msg, setMsg] = useState(""), [sheet, setSheet] = useState(null), [cartN, setCartN] = useState(0);
  const [unread, setUnread] = useState(0), maxN = useRef(0);
  const toast = (t) => { setMsg(t); setTimeout(() => setMsg(""), 2600); };
  const refresh = () => api("/me").then(setUser).catch(() => {});
  const countCart = () => api("/cart").then((c) => setCartN(c.length)).catch(() => {});
  useEffect(() => { (localStorage.getItem("token") ? api("/me").then(setUser).catch(() => localStorage.removeItem("token")) : Promise.resolve()).finally(() => setReady(true)); }, []);
  useEffect(() => { user ? countCart() : setCartN(0); }, [user]);
  useEffect(() => { syncClock().catch(() => {}); }, []);
  useEffect(() => {
    if (!user) return;
    const poll = () => api("/notifications").then((n) => { maxN.current = n[0]?.id || 0; setUnread(n.filter((x) => x.id > (+localStorage.getItem("seen") || 0)).length); }).catch(() => {});
    poll(); const h = setInterval(poll, 15000); return () => clearInterval(h);
  }, [user]);
  const need = () => { if (user) return true; toast("Sign in to continue"); setTab("profile"); setRoom(null); setSheet(null); return false; };
  const go = (t) => { if ((t === "sell" || t === "orders") && !need()) return; setTab(t); setRoom(null); };
  const add = async (id) => { if (!need()) return; try { await api(`/cart/${id}`, { method: "POST" }); toast("Added to cart"); countCart(); } catch (e) { toast(e.message); } };
  if (!ready) return null;
  const tabs = [["feed", "Feed", P.feed], ["shop", "Shop", P.shop], ["sell", "Sell", P.plus], ["orders", "Orders", P.orders], ["profile", "Profile", P.user]];
  return (
    <div className="app">
      <header className="top">
        <Logo size={30} /><span className="sp" />
        <button className="ic" aria-label="Notifications" onClick={() => { if (need()) { localStorage.setItem("seen", maxN.current); setUnread(0); setSheet("notes"); } }}><Ic d={P.bell} />{unread > 0 && <i>{unread}</i>}</button>
        <button className="ic" aria-label="Cart" onClick={() => need() && setSheet("cart")}><Ic d={P.cart} />{cartN > 0 && <i>{cartN}</i>}</button>
        {user ? <button className="pts" onClick={() => go("profile")}>★ {user.points}</button> : <button className="btn sm" onClick={() => go("profile")}>Sign in</button>}
      </header>
      <div className="search"><input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search SHOPON products, live shows, sellers…" aria-label="Search" /></div>
      <main className="body">
        {room ? <div className="page"><button className="link" onClick={() => setRoom(null)}>← Back</button><Room id={room} refresh={refresh} toast={toast} /></div>
          : tab === "feed" ? <Home open={setRoom} refresh={refresh} toast={toast} need={need} q={q} />
          : tab === "shop" ? <Shop q={q} open={setRoom} add={add} need={need} />
          : tab === "sell" ? (user?.role === "seller" ? <SellerHub toast={toast} /> : <BecomeSeller refresh={refresh} toast={toast} />)
          : tab === "orders" ? <Orders toast={toast} />
          : <Profile user={user} setUser={setUser} refresh={refresh} toast={toast} />}
      </main>
      <nav className="tabs-bar">
        {tabs.map(([k, l, d]) => (
          <button key={k} className={(tab === k && !room ? "on " : "") + (k === "sell" ? "plusb" : "")} onClick={() => go(k)}>
            {k === "sell" ? <span className="plus"><Ic d={d} /></span> : <Ic d={d} />}<small>{l}</small>
          </button>))}
      </nav>
      {sheet && <Sheet kind={sheet === "cart" ? "cart" : "notes"} close={() => setSheet(null)} toast={toast} refresh={refresh} countCart={countCart} />}
      {msg && <div className="toast" role="status">{msg}</div>}
    </div>
  );
}
