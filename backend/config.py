import os

ENV = os.getenv("ENV", "dev")
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql+psycopg2://shopon:shopon@localhost:5432/shopon")
JWT_SECRET = os.getenv("JWT_SECRET", "")
if ENV == "production" and len(JWT_SECRET) < 32:
    raise RuntimeError("Set JWT_SECRET to a random string of at least 32 characters (openssl rand -hex 32)")
JWT_SECRET = JWT_SECRET or "dev-only-secret-do-not-use-in-production"
CORS_ORIGINS = [o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",") if o.strip()]
SEED_DEMO = os.getenv("SEED_DEMO", "false" if ENV == "production" else "true") == "true"
BCRYPT_ROUNDS = int(os.getenv("BCRYPT_ROUNDS", "12"))
UPLOAD_DIR = os.getenv("UPLOAD_DIR", os.path.join(os.path.dirname(os.path.abspath(__file__)), "uploads"))
PUBLIC_API = os.getenv("PUBLIC_API", "/api" if ENV == "production" else "http://localhost:8000")  # how browsers reach this API
RZP_KEY_ID = os.getenv("RAZORPAY_KEY_ID", "")
RZP_KEY_SECRET = os.getenv("RAZORPAY_KEY_SECRET", "")
RZP_WEBHOOK_SECRET = os.getenv("RAZORPAY_WEBHOOK_SECRET", "")
