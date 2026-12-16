Percentages are of the gross income, stored as basis points (10% = 1000, so 33.33% = 3333).
Rounding: floor each percentage amount to a whole kobo, then give the leftover kobo to the rules with the largest fractional remainders. Ties go to the lower priority number, then the lower ID, so results are deterministic.
If the rules cost more than the income: go through them in priority order, and skip any rule that doesn't fit in what remains. Skipped rules are flagged.
Anything left over stays in the collection account as unallocated.

KYC build

Design:

Tier 0: unverified. They can receive pay-ins but can't disburse. The engine already blocks this.
Tier 1: a verified NIN or BVN, with the submitted first and last name matching the ID record. Daily payout limit ₦200,000.
Tier 2: Tier 1 plus a passed liveness check. Daily limit ₦5,000,000. The limits are my placeholders, so set your own.
Data protection: store only the last 4 digits, an HMAC hash of the ID (so one NIN can't back two accounts), the result, and the reason. Never store the full ID number or the selfie.
Abuse control: five failed attempts in 24 hours returns 429.
