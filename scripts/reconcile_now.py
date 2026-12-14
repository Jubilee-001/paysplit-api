import logging

logging.basicConfig(level=logging.INFO)

from app.payouts import reconcile_processing  # noqa: E402

reconcile_processing()
print("reconcile finished")