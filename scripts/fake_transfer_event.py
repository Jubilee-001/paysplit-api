import hashlib
import hmac
import json
import os
import random
import sys

import httpx
from dotenv import load_dotenv

load_dotenv()
kind, reference = sys.argv[1], sys.argv[2]  # kind: success | failed | reversed
url = sys.argv[3] if len(sys.argv) > 3 else "http://127.0.0.1:8000/webhooks/paystack"
payload = {"event": f"transfer.{kind}", "data": {
    "id": random.randint(10**9, 10**10 - 1), "reference": reference, "transfer_code": "TRF_sim",
    "status": kind, "reason": f"simulated {kind}"}}
body = json.dumps(payload).encode()
sig = hmac.new(os.environ["PAYSTACK_SECRET_KEY"].encode(), body, hashlib.sha512).hexdigest()
r = httpx.post(url, content=body, timeout=90,
               headers={"x-paystack-signature": sig, "content-type": "application/json"})
print(r.status_code, r.json())