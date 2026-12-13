from dataclasses import dataclass

BPS = 10_000  # 100% in basis points


@dataclass(frozen=True)
class Rule:
    id: int
    kind: str       # "fixed" (value in kobo) or "percent" (value in basis points)
    value: int
    priority: int   # lower number runs first


@dataclass(frozen=True)
class Allocation:
    rule_id: int
    amount_kobo: int
    skipped: bool = False


def allocate(income_kobo: int, rules: list[Rule]) -> tuple[list[Allocation], int]:
    """Return (allocations in priority order, unallocated kobo).
    Invariant: sum(allocated) + unallocated == income_kobo."""
    if income_kobo < 0:
        raise ValueError("income must not be negative")
    for r in rules:
        if r.kind not in ("fixed", "percent") or r.value <= 0:
            raise ValueError(f"invalid rule {r.id}")

    pct = [r for r in rules if r.kind == "percent"]
    total_bps = sum(r.value for r in pct)
    if total_bps > BPS:
        raise ValueError("percentage rules exceed 100%")

    amounts = {r.id: r.value for r in rules if r.kind == "fixed"}

    # Percentages: floor each, then hand leftover kobo to the largest remainders.
    floors = {r.id: income_kobo * r.value // BPS for r in pct}
    target = income_kobo * total_bps // BPS
    leftover = target - sum(floors.values())
    by_remainder = sorted(pct, key=lambda r: (-(income_kobo * r.value % BPS), r.priority, r.id))
    for r in by_remainder[:leftover]:
        floors[r.id] += 1
    amounts.update(floors)

    # Walk in priority order; a rule that does not fit in what remains is skipped.
    remaining = income_kobo
    result: list[Allocation] = []
    for r in sorted(rules, key=lambda r: (r.priority, r.id)):
        amount = amounts[r.id]
        if amount <= remaining:
            remaining -= amount
            result.append(Allocation(r.id, amount))
        else:
            result.append(Allocation(r.id, 0, skipped=True))
    return result, remaining