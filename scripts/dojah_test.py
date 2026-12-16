import os

import httpx
from dotenv import load_dotenv

load_dotenv()
BASE = "https://sandbox.dojah.io"
H = {"Authorization": os.environ["DOJAH_SECRET_KEY"], "AppId": os.environ["DOJAH_APP_ID"]}
# A 1x1 placeholder PNG, so that no real face or ID is sent to a test API.
PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="


def show(name, r):
    print(name, r.status_code)
    print(r.text[:1500])
    print()


show("NIN lookup", httpx.get(f"{BASE}/api/v1/kyc/nin", headers=H, params={"nin": "70123456789"}, timeout=60))
show("BVN lookup", httpx.get(f"{BASE}/api/v1/kyc/bvn/full", headers=H, params={"bvn": "22222222222"}, timeout=60))
# Request bodies for the next two are from memory: check the Dojah pages if they error.
show("Liveness", httpx.post(f"{BASE}/api/v1/ml/liveness", headers=H, json={"image": PNG}, timeout=60))
show("Selfie + NIN", httpx.post(f"{BASE}/api/v1/kyc/nin/verify", headers=H, json={"nin": "70123456789", "selfie_image": PNG}, timeout=60))