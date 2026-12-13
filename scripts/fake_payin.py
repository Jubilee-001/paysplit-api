import hashlib
import hmac
import json
import os
import random
import sys

import httpx
from dotenv import load_dotenv

load_dotenv()
customer_code = sys.argv[1]
amount_naira = int(sys.argv[2]) if len(sys.argv) > 2 else 600000
url = sys.argv[3] if len(sys.argv) > 3 else "http://127.0.0.1:8000/webhooks/paystack"

event_id = random.randint(10**9, 10**10 - 1)
payload = {"event": "charge.success", "data": {
    "id": event_id, "status": "success", "reference": f"SIM{event_id}",
    "amount": amount_naira * 100, "fees": 0, "currency": "NGN", "channel": "dedicated_nuban",
    "customer": {"customer_code": customer_code}}}
body = json.dumps(payload).encode()
sig = hmac.new(os.environ["PAYSTACK_SECRET_KEY"].encode(), body, hashlib.sha512).hexdigest()
r = httpx.post(url, content=body, timeout=90,
               headers={"x-paystack-signature": sig, "content-type": "application/json"})
print(r.status_code, r.json())