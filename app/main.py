import logging

from fastapi import FastAPI
from sqlalchemy import text

from .db import engine

logging.basicConfig(level=logging.INFO)

app = FastAPI(title="PaySplit API", version="0.1.0")


@app.get("/")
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