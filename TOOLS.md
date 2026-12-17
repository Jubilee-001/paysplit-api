# Tool choices

What I used, why, and what I tried and dropped. Everything runs on free tiers with my own sandbox accounts, and no real money moves.

## Stack

| Layer                  | Choice                                                             | Why                                                                                                                                                                                      |
| ---------------------- | ------------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Language and framework | **Python 3.13, FastAPI, Pydantic**                                 | The language I know best on the backend. It validates input, gives typed request and response models, and generates the OpenAPI spec automatically                                       |
| Database               | **PostgreSQL on Neon (free tier)**                                 | Money needs real transactions, row locks, CHECK constraints, and unique constraints. Those are the tools that make the ledger and the idempotency guarantees enforceable by the database |
| ORM and migrations     | **SQLAlchemy 2 + Alembic**                                         | Explicit, reviewable migrations. The host runs `alembic upgrade head` on every deploy                                                                                                    |
| Auth                   | **argon2-cffi, PyJWT**                                             | A modern password hash, plus stateless short-lived access tokens                                                                                                                         |
| HTTP client            | **httpx**                                                          | Timeouts and transport errors are handled explicitly, which matters for payments                                                                                                         |
| Tests                  | **pytest**                                                         | Allocation function tests, including a 500-case randomized money-conservation check                                                                                                      |
| Host                   | **Render (free web service)**                                      | Runs a normal FastAPI process with a public HTTPS URL for webhooks. The free tier sleeps when idle, so scheduled work does not depend on the process staying alive                       |
| Scheduler              | **GitHub Actions cron** calling `/internal/*` with a secret header | Free, and it wakes the sleeping host. The unique cycle key makes duplicate or late runs harmless                                                                                         |
| Email                  | **Resend**                                                         | Simple API and a free tier. Its default sender only reaches the account owner, which is fine for a demo                                                                                  |

## Providers (all sandbox or test mode, with real accounts and real API calls)

| Need          | Provider                 | Notes                                                                                                                                                                                             |
| ------------- | ------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Pay-in events | **Paystack (test mode)** | Signed `charge.success` webhooks, verified with HMAC-SHA512 over the raw body                                                                                                                     |
| Payouts       | **Monnify sandbox**      | Single-transfer disbursement API, a status-by-reference endpoint, and webhook notifications. The transfer, OTP authorization, a failed transfer, and the webhook delivery were all run against it |
| KYC           | **Dojah sandbox**        | NIN and BVN lookup and a liveness check. Sandbox responses are simulated, using Dojah's documented test values                                                                                    |

## What I tried and dropped

- **Paystack payouts:** refused with _"You cannot initiate third party payouts as a starter business"_.
- **Paystack dedicated virtual accounts:** returned `feature_unavailable` for my test business, so the collection account is an internal account that is funded by Paystack webhook events.
- **Flutterwave:** after IP whitelisting, transfers were refused with _"merchant is not enabled to make transfers"_.
- **Vercel for the API:** good for front ends, but a poor fit for a long-lived FastAPI process with webhooks and background work.
- **An in-process scheduler** such as APScheduler: it stops whenever a free host sleeps, so I used an external trigger.

## Trade-offs I accepted

- Free-tier cold starts (the first request after idle can take up to a minute).
- A manual one-time code per payout in the Monnify sandbox, since MFA is on by default.
- Simulated KYC and unsigned sandbox webhooks, handled by never trusting a webhook payload without asking the provider.
