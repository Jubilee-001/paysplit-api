import sys

import httpx

event_type, reference = sys.argv[1], sys.argv[2]
url = sys.argv[3] if len(sys.argv) > 3 else "http://127.0.0.1:8000/webhooks/monnify"
r = httpx.post(url, timeout=90, json={"eventType": event_type, "eventData": {
    "reference": reference, "transactionReference": f"SIM-{reference}", "status": "SUCCESS"}})
print(r.status_code, r.json())