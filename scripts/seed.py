from app.db import SessionLocal
from app.models import Account, User

db = SessionLocal()
u = User(email="jubilee.test@example.com", password_hash="x", paystack_customer_code="CUS_f4r6zx1jkktsoqf")
db.add(u)
db.flush()
db.add(Account(user_id=u.id, kind="collection", name="Collection account"))
db.commit()
print("seeded user", u.id)