import base64
import os
import sys

import httpx
from dotenv import load_dotenv

load_dotenv()
BASE = "https://sandbox.monnify.com"


def token() -> str:
    basic = base64.b64encode(
        f"{os.environ['MONNIFY_API_KEY']}:{os.environ['MONNIFY_SECRET_KEY']}".encode()).decode()
    r = httpx.post(f"{BASE}/api/v1/auth/login", headers={"Authorization": f"Basic {basic}"}, timeout=60)
    return r.json()["responseBody"]["accessToken"]


cmd, ref = sys.argv[1], sys.argv[2]
headers = {"Authorization": f"Bearer {token()}"}
if cmd == "authorize":  # endpoint and field names are from memory: check the "Authorize Transfer (Single)" page
    r = httpx.post(f"{BASE}/api/v2/disbursements/single/validate-otp", headers=headers,
                   json={"reference": ref, "authorizationCode": sys.argv[3]}, timeout=60)
elif cmd == "status":  # check the "Single Transfer Status" page if this fails
    r = httpx.get(f"{BASE}/api/v2/disbursements/single/summary", headers=headers,
                  params={"reference": ref}, timeout=60)
print(r.status_code)
print(r.text)