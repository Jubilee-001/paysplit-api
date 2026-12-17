import logging

from fastapi import FastAPI
from sqlalchemy import text

from .db import engine
from .routers import (auth, beneficiaries, internal, kyc, monnify_webhooks, notifications, reports, rules, splits, wallets, webhooks)

logging.basicConfig(level=logging.INFO)

app = FastAPI(title="PaySplit API", version="0.1.0")

for module in (auth, kyc, beneficiaries, wallets, rules, splits, reports, notifications, webhooks, monnify_webhooks, internal):
    app.include_router(module.router)


@app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
def root():
    return {"service": "PaySplit API", "docs": "/docs"}


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/health/db")
def health_db():
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return {"db": "ok"}