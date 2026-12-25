"""CLI bootstrap helper for creating an ADMIN account (HouseID = NULL)."""

import argparse
import getpass
from pathlib import Path
import sys

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.database import SessionLocal, dispose_engine  # noqa: E402
from app.schemas.user import UserCreate  # noqa: E402
from app.services.auth_service import create_user  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Bootstrap a SOLARGRID ADMIN account.")
    parser.add_argument("--name", required=True, help="Administrator display name")
    parser.add_argument("--email", required=True, help="Administrator login email")
    parser.add_argument("--password", required=False, help="Password (prompted securely if omitted)")
    args = parser.parse_args()

    password = args.password or getpass.getpass("Admin password (min 8 chars): ")
    payload = UserCreate(
        name=args.name,
        email=args.email,
        password=password,
        userRole="ADMIN",
        houseId=None,
        accountStatus="ACTIVE",
    )

    db = SessionLocal()
    try:
        created = create_user(db, payload, allow_admin=True)
        print(f"Created ADMIN user #{created.userId} ({created.email}).")
        return 0
    finally:
        db.close()
        dispose_engine()


if __name__ == "__main__":
    raise SystemExit(main())
