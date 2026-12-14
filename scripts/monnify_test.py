import base64
import os
import sys

import httpx
from dotenv import load_dotenv

load_dotenv()
BASE = "https://sandbox.monnify.com"
key, secret = os.environ["MONNIFY_API_KEY"], os.environ["MONNIFY_SECRET_KEY"]
basic = base64.b64encode(f"{key}:{secret}".encode()).decode()

# Step 1: get an access token (if this returns 401, check Monnify's "Authentication" docs page)
login = httpx.post(f"{BASE}/api/v1/auth/login", headers={"Authorization": f"Basic {basic}"}, timeout=60)
print("login", login.status_code)
token = login.json()["responseBody"]["accessToken"]

# Step 2: a single transfer; pass a new reference on every run, and "fail" to try the failure account
ref = sys.argv[1] if len(sys.argv) > 1 else "paysplit-mn-001"
fail = len(sys.argv) > 2 and sys.argv[2] == "fail"
body = {
    "amount": 200,
    "reference": ref,
    "narration": "PaySplit test transfer",
    "destinationBankCode": "044" if fail else "057",
    "destinationAccountNumber": "0035785417" if fail else "1234567890",
    "destinationAccountName": "Test Account",
    "currency": "NGN",
    "sourceAccountNumber": os.environ["MONNIFY_SOURCE_ACCOUNT"],
}
r = httpx.post(f"{BASE}/api/v2/disbursements/single", json=body,
               headers={"Authorization": f"Bearer {token}"}, timeout=60)
print(r.status_code)
print(r.text)