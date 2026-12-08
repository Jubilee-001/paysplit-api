import hashlib, hmac, logging, os
from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException, Request
from sqlalchemy import create_engine, text

load_dotenv()
log = logging.getLogger("paysplit")
logging.basicConfig(level=logging.INFO)

app = FastAPI(title="PaySplit API", version="0.1.0")
engine = create_engine(os.environ["DATABASE_URL"], pool_pre_ping=True)
PAYSTACK_SECRET = os.environ["PAYSTACK_SECRET_KEY"]


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/health/db")
def health_db():
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return {"db": "ok"}


def valid_signature(raw: bytes, signature: str | None) -> bool:
    if not signature:
        return False
    expected = hmac.new(PAYSTACK_SECRET.encode(), raw, hashlib.sha512).hexdigest()
    return hmac.compare_digest(expected, signature)


@app.post("/webhooks/paystack")
async def paystack_webhook(request: Request, x_paystack_signature: str | None = Header(default=None)):
    raw = await request.body()  # must use the RAW body for the signature
    if not valid_signature(raw, x_paystack_signature):
        raise HTTPException(status_code=401, detail="invalid signature")
    log.info("paystack event: %s", raw.decode())
    return {"received": True}