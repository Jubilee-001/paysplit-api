import os
import sys

import httpx
from dotenv import load_dotenv

load_dotenv()
ref = sys.argv[1] if len(sys.argv) > 1 else "paysplit-test-001"  # must be unique for each attempt
r = httpx.post(
    "https://api.flutterwave.com/v3/transfers",
    headers={"Authorization": f"Bearer {os.environ['FLW_SECRET_KEY']}"},
    json={
        "account_bank": "044",
        "account_number": "0690000031",
        "amount": 200,
        "narration": "PaySplit test transfer",
        "currency": "NGN",
        "reference": ref,
        "debit_currency": "NGN",
    },
    timeout=60,
)
print(r.status_code)
print(r.text)