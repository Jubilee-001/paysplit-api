Percentages are of the gross income, stored as basis points (10% = 1000, so 33.33% = 3333).
Rounding: floor each percentage amount to a whole kobo, then give the leftover kobo to the rules with the largest fractional remainders. Ties go to the lower priority number, then the lower ID, so results are deterministic.
If the rules cost more than the income: go through them in priority order, and skip any rule that doesn't fit in what remains. Skipped rules are flagged.
Anything left over stays in the collection account as unallocated.
