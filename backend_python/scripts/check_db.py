"""Read-only database connectivity verification helper for local setup."""

from pathlib import Path
import sys

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.config import get_settings  # noqa: E402
from app.database import dispose_engine, validate_database_connection  # noqa: E402


def main() -> int:
    settings = get_settings()
    ok = validate_database_connection()
    dispose_engine()
    if ok:
        print(f"Database connectivity OK (database='{settings.DB_NAME}').")
        return 0
    print(f"Database connectivity FAILED (database='{settings.DB_NAME}'). Check backend_python/.env.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
