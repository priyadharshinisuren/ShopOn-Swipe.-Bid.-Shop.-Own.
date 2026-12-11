# ShopOn – Swipe. Bid. Shop. Own.
FastAPI + PostgreSQL + React/Vite. Dark black & lime theme, installable as an app (PWA) with its own icon and splash screen.

## Features
- Email + password sign-up/login (bcrypt), buyer and seller roles, change password (signs out other sessions).
- Live auctions: real-time bidding over WebSocket, minimum bid steps, **server-side clock** (everyone's countdown matches),
  anti-sniping (a bid in the last 10 s adds 10 s), Buy Now, automatic close that creates an order for the winner, live chat per room.
- Sellers: products with photo + video upload, price in ₹, bid step, category (Sneakers, Fashion, Watches, Collectibles, Tech);
  live shows (now or scheduled); order management with shipping updates (placed → packed → shipped → delivered).
- TikTok-style feed: Live auctions · For you (posts) · Following. Posts with likes, comments, follows, delete your own.
- Orders with Razorpay payment (test mode supported). Sellers can pack only after payment is confirmed.

## Run locally
```
docker compose -f docker-compose.dev.yml up -d              # PostgreSQL
cd backend && python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt -r requirements-dev.txt
uvicorn main:app --reload --host 0.0.0.0                    # migrates + seeds demo data
cd ../frontend && npm install && npm run dev                # http://localhost:5173
```
Demo logins (dev only): Profile → Buyer 1, Buyer 2, Seller (password `demo123`). Tests: `cd backend && pytest`.
**Upgrading from an earlier zip:** run `docker compose -f docker-compose.dev.yml down -v` first (password hashing and tables changed).
Opening the app from a phone on your Wi-Fi: start the backend with `PUBLIC_API=http://<PC-IP>:8000` so uploaded images load.

## Razorpay (test mode)
1. Razorpay Dashboard → switch to **Test mode** → Settings → API Keys → generate. Put `RAZORPAY_KEY_ID` (rzp_test_…) and `RAZORPAY_KEY_SECRET` in the backend environment (`.env` in production).
2. Webhook (recommended, covers a buyer closing the tab right after paying): Dashboard → Webhooks → URL `https://your.domain/api/razorpay/webhook`,
   events `payment.captured` and `order.paid`, choose a secret and set it as `RAZORPAY_WEBHOOK_SECRET`. (Locally, use a tunnel such as ngrok.)
3. Orders → Pay. Test card `4111 1111 1111 1111`, any future expiry, any CVV, OTP `1234` (or use test UPI `success@razorpay`).
4. Going live later = swap in live keys. Razorpay requires your business KYC to be approved first.
The amount is always read from the database, and payment signatures are verified on the server.

## Deploy (any Linux server with Docker)
1. Point your domain's DNS at the server. `cp .env.example .env` and fill in `DB_PASSWORD`, `JWT_SECRET` (`openssl rand -hex 32`), `SITE_ADDRESS=your.domain`, Razorpay keys, optional `ANTHROPIC_API_KEY`.
2. `docker compose up -d --build` → https://your.domain (HTTPS is automatic). Migrations run on start. Production mode: no demo data, API docs off.

## Operations
- Backup the database **and uploads**: `docker compose exec db pg_dump -U shopon shopon > backup.sql`; uploads live in the `uploads` volume.
- Health: `/api/health`, `/api/ready`. Logs: `docker compose logs -f api`. CI: GitHub Actions runs tests + build.
- Scaling: the API is one process (live bids and rate limits are in memory). Move them to Redis before running several. Uploads would need S3-style storage when running several servers.

## Not included yet
- Real live video (the stream is a sample loop) – needs LiveKit/Agora/Mux and a go-live flow.
- Seller verification (KYC), refunds/returns/cancellations, password reset by email, content moderation/reporting for posts and comments, admin panel, terms & privacy pages.
- Offline mode / push notifications (the installed app needs a connection).

## Avatars (v7)
Profile photos (Profile → Change photo). They appear on the live feed host badge (pulsing lime ring), in the room header, in live chat,
in a "who's watching" stack, on posts and in comments. Without a photo the app shows the person's initial.
