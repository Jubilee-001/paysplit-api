# Design decisions

Each entry is a choice I made, with the reason. Where a choice has a known weakness, it says so.

## Money

1. **Integer kobo everywhere, percentages as basis points (10% = 1000).** No floats, so there is no rounding drift. Monnify takes naira, so the conversion happens only at the provider boundary.
2. **Percentages apply to the gross pay-in.** The provider fee stays in the pay-in's metadata and is not deducted from the user's income.
3. **Rounding: floor each percentage amount, then give leftover kobo to the largest fractional remainders** (ties go to lower priority, then lower ID). The percentage rules then add up exactly, and a 500-case randomized test proves `allocated + unallocated == income`.
4. **Over-allocation: rules run in priority order, and a rule that does not fit in what remains is skipped** (a `skipped` payout with a reason) instead of failing the whole run or scaling amounts. Percent rules cannot exceed 100% in total, and an identical active rule cannot be created twice.
5. **A run consumes only unsplit pay-ins** (`pay_ins.split_run_id`). Money left over stays in the collection account as available balance and is never re-split. An early version split the whole balance on a manual run and re-applied percentages to old leftovers. That was caught in testing and fixed.
6. **A manual run splits all unsplit pay-ins**, while a pay-in-triggered run splits only that pay-in.

## The money record

7. **Double-entry ledger.** Every movement is a transaction whose entries sum to zero, enforced in one function (`post_transaction`). A unique transaction `reference` makes every posting idempotent. User accounts have a database CHECK constraint, so an overdraft is impossible even if application code has a bug.
8. **Reserve, then settle or release.** A payout first moves money from the collection account to an in-flight account. Success moves it out (`external_payout`), failure moves it back, and a reversal after success moves it back from `external_payout`. Money is never debited without a record and never lost in transit.
9. **Statements and balances come from the ledger**, and the statement's closing balance equals the sum of balances. This was checked against live data.

## Safe retries and callbacks

10. **Deterministic payout references** (`paysplit-run{run}-rule{rule}`) with a unique constraint. The same reference goes to the provider, so a retry can never create a second transfer.
11. **Unknown outcomes keep the money reserved.** On a timeout, a 5xx, or an unrecognised error code, the payout stays `pending` and the code asks the provider what happened before touching any funds. Only error codes the provider documents as "did not happen" release money.
12. **A database transaction wraps each state change.** A failure in the middle rolls everything back. One bug (a status string longer than its column) did exactly that, and the payout correctly stayed reserved.
13. **Webhooks are stored once** under a unique `(provider, event_id)`. A replayed event returns `duplicate` and changes nothing. The first event is stored in the same transaction as its effect.
14. **Monnify sandbox webhooks are unsigned, so they are never trusted.** A webhook only triggers a call to Monnify's status API, and the money moves on that answer. A forged "failed" event for a successful payout changes nothing (tested). Production events must carry a valid HMAC signature.
15. **A reconcile job** asks the provider about payouts stuck in `processing`, covering lost webhooks. It runs on every cron tick.
16. **One cycle never double-runs.** `split_runs` has a unique `(user_id, cycle_key)`, and the user's collection account row is locked during a run. Pay-in runs use `payin:<ref>`, scheduled sweeps use `cycle:<newest unsplit pay-in id>`, and manual runs require an `Idempotency-Key` header.
17. **Scheduling is an external cron calling a secured endpoint** (`/internal/run-cycles`, then `/internal/dispatch`), not an in-process scheduler. The free host sleeps, which would silently stop an in-process timer, and the unique cycle key makes duplicate cron calls harmless.

## Identity and security

18. **KYC tiers.** Tier 0 can receive but not disburse. Tier 1 (NIN or BVN with a name that matches the ID record) has a daily limit. Tier 2 (adds a liveness check) has a higher one. A payout over the remaining daily limit is skipped with a reason, and no money moves.
19. **Data minimization.** Only the last four digits of an ID, a keyed HMAC hash (so one ID cannot back two accounts), the result, and the reason are stored. Full ID numbers and selfies are never stored. Five failed attempts in 24 hours return 429.
20. **Ownership:** every query filters by the authenticated user. A resource owned by someone else returns **404** (not 403), so the API never confirms that someone else's ID exists.
21. **Passwords and tokens:** argon2 hashes, a 15-minute access token, a 7-day refresh token (a refresh token cannot be used as an access token), and reset tokens stored only as SHA-256 hashes, single-use, 30-minute expiry. Forgot-password returns the same answer whether or not the email exists, and login uses one error message for both failure cases.
22. **Soft-delete split rules** because past payouts reference them. Bank details on a beneficiary are immutable (delete and recreate).
23. **Audit log** (append-only) for sign-up, login, password reset, rule, wallet, and beneficiary changes, manual runs, KYC results, and payout and split state changes.

## Notifications

24. **Transactional outbox.** A notification row is written in the same database transaction as the event, so a crash cannot produce an email about something that did not happen. An immediate send is attempted in the background, and a failed send is retried on the next cron tick for up to 24 hours. Permanent rejections (bad recipient) are marked and not retried, while auth errors and rate limits are temporary.
25. **Verification endpoints are idempotent** and do not re-notify when called again. Failed-verification emails go out on the next dispatch tick, because a request that ends in an error does not run background tasks.

## Providers

26. **Provider calls live in one small module each** (`monnify.py`, `dojah.py`), so a provider can be replaced without touching the ledger or the state machine. This was used in practice: Paystack payouts were swapped for Monnify.
27. **Payout provider: Monnify sandbox.** Paystack and Flutterwave both refused transfers at the account level for my sandbox business. The exact error messages are in the README.