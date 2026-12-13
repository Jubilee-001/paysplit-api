import hashlib
import hmac
import os
import sys

import httpx
from dotenv import load_dotenv

load_dotenv()

with open("scripts/sample_charge_success.json", "rb") as f:
    body = f.read()

sig = hmac.new(os.environ["PAYSTACK_SECRET_KEY"].encode(), body, hashlib.sha512).hexdigest()
url = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000/webhooks/paystack"
print("posting to", url)

for i in range(2):
    r = httpx.post(
        url,
        content=body,
        timeout=90,
        headers={"x-paystack-signature": sig, "content-type": "application/json"},
    )
    print(i + 1, r.status_code, r.json())