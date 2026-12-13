from sqlalchemy import select, update
from sqlalchemy.orm import Session
from .models import Account, LedgerEntry, LedgerTransaction

def get_system_account(db: Session, kind: str) -> Account:
    acct = db.scalar(select(Account).where(Account.user_id.is_(None), Account.kind == kind))
    if not acct:  # fine for now; better created once in a seed/migration
        acct = Account(user_id=None, kind=kind, name=f"system:{kind}")
        db.add(acct)
        db.flush()
    return acct

def post_transaction(db: Session, kind: str, reference: str, entries: list[tuple[int, int]], meta=None):
    """entries = [(account_id, signed_amount_kobo), ...]. Must sum to zero."""
    if sum(amount for _, amount in entries) != 0:
        raise ValueError("unbalanced ledger transaction")
    txn = LedgerTransaction(kind=kind, reference=reference, meta=meta)
    db.add(txn)
    db.flush()  # unique reference: a duplicate raises here
    for account_id, amount in sorted(entries):  # fixed lock order avoids deadlocks
        db.add(LedgerEntry(transaction_id=txn.id, account_id=account_id, amount_kobo=amount))
        db.execute(update(Account).where(Account.id == account_id)
                   .values(balance_kobo=Account.balance_kobo + amount))
    db.flush()  # the CHECK constraint fires here if an account would go negative
    return txn