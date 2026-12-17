# PaySplit API

Backend for **PaySplit**, a salary-splitting service. Income lands in a user's collection account, and rules the user defines (fixed amounts or percentages) route it to savings wallets and to other people automatically, with an auditable money record and no way to pay anyone twice.

- Live API: https://paysplit-api-5hod.onrender.com
- Interactive docs (Swagger UI): https://paysplit-api-5hod.onrender.com/docs
- Repository: https://github.com/Jubilee-001/paysplit-api
- Demo video: `<ADD LINK>`
- Design decisions: [DECISIONS.md](DECISIONS.md) | Tools and providers: [TOOLS.md](TOOLS.md) | OpenAPI spec: [openapi.json](openapi.json)

> The free host sleeps when idle, so the first request after a pause can take up to a minute.

## How it works

1. A user signs up and verifies identity (KYC). Tier 0 cannot disburse money. Tier 1 and 2 have daily payout limits.
2. Money arrives: a signed Paystack `charge.success` webhook is verified, stored once, and credited to the user's collection account in the ledger.
3. In the same database transaction, a **split run** starts. The allocation function turns the income and the user's active rules into exact kobo amounts. Savings moves are internal ledger postings. Payouts to people are first **reserved** (collection account to in-flight account).
4. A dispatcher sends each reserved payout to Monnify with a deterministic reference. The final status comes from Monnify's status API (webhooks only trigger a check), and the reserved money is then **settled** or **released** back.
5. Key events create notifications, transactional emails (Resend), and audit-log rows.

## Stack

FastAPI | PostgreSQL (Neon) | SQLAlchemy 2 + Alembic | argon2 + JWT | httpx | pytest | Render (host) | GitHub Actions (cron). Providers, all in sandbox/test mode: Paystack (pay-in webhooks), Monnify (payouts), Dojah (KYC), Resend (email).

## Requirements coverage

| Brief requirement                                                       | Where / how                                                                                                                                                                                                                   |
| ----------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Auth: sign up, sign in, sessions, password reset, authorized endpoints  | `/auth/*`. Argon2 hashes, short-lived access and long-lived refresh JWTs, hashed single-use reset tokens emailed via Resend. Every protected route filters by the caller's `user_id`, and someone else's resource returns 404 |
| KYC via a provider, disbursement blocked until verified, tiered limits  | `/kyc/*` with Dojah NIN/BVN lookup plus a liveness check. The split engine refuses to disburse at tier 0 and enforces a daily limit per tier                                                                                  |
| Income source: collection account, pay-in triggers split                | Each user has a collection account. A Paystack `charge.success` webhook credits it and triggers a split run (see limitations)                                                                                                 |
| CRUD for wallets, beneficiaries, split rules (fixed and percentage)     | `/wallets`, `/beneficiaries`, `/rules`                                                                                                                                                                                        |
| Split on a pay cycle and on manual trigger, send money, move to savings | `POST /internal/run-cycles` (cron), `POST /splits/run` (manual, `Idempotency-Key`), payouts via Monnify, savings via the ledger                                                                                               |
| History, balances, receipts, statements                                 | `/balances`, `/transactions`, `/payouts`, `/receipts/{id}`, `/statements`                                                                                                                                                     |
| Money accuracy, reconcilable, auditable record                          | Integer kobo, zero-sum double-entry ledger, a CHECK constraint on balances, allocation tests                                                                                                                                  |
| Safe retries, never pay twice, provider delays and callbacks            | Deterministic transfer references with a unique constraint, a payout state machine, unknown outcomes stay reserved and are resolved by asking the provider, webhook idempotency, a reconcile job                              |
| Cycle never double-runs                                                 | Unique `(user_id, cycle_key)` plus a row lock on the collection account                                                                                                                                                       |
| Security                                                                | Ownership checks, validated inputs, secrets in env vars, signature verification, hashed IDs, audit log, 404 on foreign resources                                                                                              |
| Notifications and emails                                                | `notifications` table (outbox) plus Resend: completed split, failed or reversed transfer, verification result                                                                                                                 |
| Clean, documented API                                                   | OpenAPI at `/docs` and `openapi.json`, curl examples below                                                                                                                                                                    |

## Run locally

```bash
git clone https://github.com/Jubilee-001/paysplit-api && cd paysplit-api
python -m venv .venv
source .venv/Scripts/activate        # Git Bash on Windows. macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env                 # then fill in your own sandbox keys
alembic upgrade head
uvicorn app.main:app --reload        # http://127.0.0.1:8000/docs
python -m pytest -q                  # allocation tests
```

Edit `.env` and restart `uvicorn`: the file is read once at startup.

### Environment variables

| Variable                                                          | Purpose                                                  |
| ----------------------------------------------------------------- | -------------------------------------------------------- |
| `DATABASE_URL`                                                    | Postgres URL, `postgresql+psycopg://...?sslmode=require` |
| `JWT_SECRET`                                                      | Signs access and refresh tokens, and keys the ID hash    |
| `PAYSTACK_SECRET_KEY`                                             | Verifies Paystack webhook signatures                     |
| `MONNIFY_API_KEY`, `MONNIFY_SECRET_KEY`, `MONNIFY_SOURCE_ACCOUNT` | Monnify sandbox payouts. `MONNIFY_BASE_URL` is optional  |
| `DOJAH_APP_ID`, `DOJAH_SECRET_KEY`                                | Dojah sandbox KYC. `DOJAH_BASE_URL` is optional          |
| `RESEND_API_KEY`, `EMAIL_FROM`                                    | Transactional email                                      |
| `CRON_SECRET`                                                     | Protects `/internal/*` (sent in `x-cron-secret`)         |
| `REQUIRE_KYC`                                                     | `true` blocks disbursement until verified                |

## Try it (curl)

```bash
API=https://paysplit-api-5hod.onrender.com
curl -s $API/health

curl -s -X POST $API/auth/signup -H 'content-type: application/json' \
  -d '{"email":"you@example.com","password":"a-strong-password"}'
TOKEN=$(curl -s -X POST $API/auth/login -H 'content-type: application/json' \
  -d '{"email":"you@example.com","password":"a-strong-password"}' | python -c "import sys,json;print(json.load(sys.stdin)['access_token'])")

# verify identity with Dojah sandbox test values (NIN 70123456789 belongs to "John Musa")
curl -s -X POST $API/kyc/identity -H "authorization: Bearer $TOKEN" -H 'content-type: application/json' \
  -d '{"id_type":"nin","id_number":"70123456789","first_name":"John","last_name":"Musa"}'

# wallet, beneficiary, rules (fixed value in kobo, percent in basis points: 1000 = 10%)
curl -s -X POST $API/wallets -H "authorization: Bearer $TOKEN" -H 'content-type: application/json' -d '{"name":"Emergency savings"}'
curl -s -X POST $API/beneficiaries -H "authorization: Bearer $TOKEN" -H 'content-type: application/json' \
  -d '{"name":"Mother","bank_code":"057","account_number":"1000000001"}'
curl -s -X POST $API/rules -H "authorization: Bearer $TOKEN" -H 'content-type: application/json' \
  -d '{"label":"Mother","kind":"fixed","value":50000,"priority":1,"beneficiary_id":1}'

# manual split of unsplit pay-ins (repeat the same key and you get the same run back)
curl -s -X POST $API/splits/run -H "authorization: Bearer $TOKEN" -H 'Idempotency-Key: demo-run-0001'

curl -s $API/balances -H "authorization: Bearer $TOKEN"
curl -s "$API/statements?start=2026-12-01&end=2026-12-31" -H "authorization: Bearer $TOKEN"
```

To use Postman: **Import, then Link/File, then `openapi.json`** (or paste `$API/openapi.json`).

## Helper scripts

| Script                                                              | Use                                                                                  |
| ------------------------------------------------------------------- | ------------------------------------------------------------------------------------ |
| `scripts/fake_payin.py <customer_code> <naira>`                     | Sends a correctly signed `charge.success` (what Paystack would send) to a chosen URL |
| `scripts/replay_webhook.py`                                         | Replays the same event twice to prove idempotency                                    |
| `scripts/fake_monnify_event.py`                                     | Sends an unsigned sandbox-style Monnify event, to show webhooks are only a trigger   |
| `scripts/monnify_ops.py authorize\|status <ref> [otp]`              | Authorizes a pending payout (sandbox OTP) or reads its status                        |
| `scripts/dispatch_now.py`, `reconcile_now.py`, `send_emails_now.py` | Run the dispatcher, reconciler, and email sender once                                |
| `scripts/export_openapi.py`                                         | Writes `openapi.json`                                                                |

## Known limitations (honest list)

- **Dedicated virtual account:** Paystack returned `feature_unavailable` for dedicated accounts on my test business. Pay-ins are therefore created from Paystack's test checkout (real signed `charge.success` events) and from `scripts/fake_payin.py`, which signs events the same way.
- **Payouts:** Paystack refused transfers with _"You cannot initiate third party payouts as a starter business"_, and Flutterwave with _"merchant is not enabled to make transfers"_. Payouts use **Monnify's sandbox**, which works. Monnify enables MFA by default, so each payout needs a one-time code, authorized with `scripts/monnify_ops.py authorize`. Disabling MFA needs Monnify support.
- **Monnify sandbox webhooks are unsigned.** The handler treats them as a trigger only and acts on Monnify's status API. In production it requires the `monnify-signature` HMAC (written but not exercised against production).
- **Reversals** were exercised with a simulated event, so one early test payout (`paysplit-run2-rule1`) is `reversed` locally while Monnify shows it succeeded.
- **KYC results are Dojah sandbox simulations.** Liveness is implemented, but selfie-to-ID face matching is not. Tier limits are placeholders (NGN 200,000 and NGN 5,000,000 per day).
- **Emails:** Resend's default sender only delivers to the account owner's address. A verified domain would be needed for real users.
- **Not built:** login rate limiting, refresh-token revocation, a UI, and tests beyond the allocation tests.
- Monnify's NGN 35 fee per transfer is treated as a platform cost and is not in the user's ledger.
- Free-tier cold starts, and GitHub's cron can run a few minutes late. The demo uses the workflow's manual **Run workflow** button.
