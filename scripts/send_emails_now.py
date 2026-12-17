import logging

logging.basicConfig(level=logging.INFO)

from app.notify import send_pending_emails  # noqa: E402

send_pending_emails()
print("email run finished")