# SOLARGRID — Python FastAPI Backend

FastAPI backend for **SOLARGRID – P2P Neighborhood Solar Microgrid Management System**, built to integrate directly with the existing React frontend (`../frontend`) and the existing MySQL database (`solar_microgrid_db`).

---

## Architecture & Folder Structure

The backend follows a clean layered architecture:

**Router → Controller → Service → SQLAlchemy 2.0 Model**

- **Routers (`app/routers/`)**: HTTP route definitions, query/path validation, and dependency injection.
- **Controllers (`app/controllers/`)**: Request/response orchestration, cookie handling, and standardized JSON envelopes (`{"success": true, "data": ..., "pagination": ...}`).
- **Services (`app/services/`)**: Business rules, role-based household isolation, `Decimal` energy/settlement math, and database transactions (`SELECT ... FOR UPDATE` row locking for settlements).
- **Models (`app/models/`)**: SQLAlchemy 2.0 typed ORM mappings aligned to the existing `solar_microgrid_db` tables without altering schema, triggers, or constraints.
- **Middleware (`app/middleware/`)**: Cookie JWT authentication, role-based access control, sliding-window login rate limiting, origin validation, and double-submit CSRF protection.
- **Schemas (`app/schemas/`)**: Pydantic v2 validation schemas enforcing `DECIMAL(10, 2)` precision, ISO `YYYY-MM-DD` date checks, role/status constraints, and exclusion of `PasswordHash`.

```text
backend_python/
├── app/
│   ├── __init__.py
│   ├── main.py                  # FastAPI factory, lifespan DB check, CORS/CSRF, error handlers
│   ├── config.py                # Pydantic Settings loaded from backend_python/.env
│   ├── database.py              # SQLAlchemy 2.0 engine, pooling, get_db dependency
│   ├── models/
│   │   ├── household.py         # household
│   │   ├── meter.py             # microgrid_meter
│   │   ├── energy.py            # energy_generation, energy_consumption
│   │   ├── contract.py          # p2p_contract (+ CHECK_SELLER trigger notes)
│   │   ├── settlement.py        # monthly_settlement
│   │   └── user.py              # user_account (+ TRG_USER_ACCOUNT_BI/BU notes)
│   ├── schemas/                 # Request/response Pydantic v2 schemas
│   ├── routers/                 # /api/* FastAPI routers
│   ├── controllers/             # Request/response coordinators
│   ├── services/                # Transactional business logic & SQL aggregations
│   ├── middleware/              # Auth guards, CSRF/Origin middleware, rate limiter
│   └── utils/                   # Security (bcrypt/JWT/cookies), exceptions, logging, responses
├── scripts/
│   ├── check_db.py              # Read-only MySQL connectivity check
│   └── bootstrap_admin.py       # CLI helper to provision ADMIN accounts (HouseID = NULL)
├── tests/                       # Isolated Pytest suite
├── pytest.ini
├── requirements.txt
├── .env.example
└── README.md
```

---

## Prerequisites

- **Python 3.11+** (verified with Python 3.13)
- **MySQL 8.0+** containing the existing `solar_microgrid_db` schema and triggers

---

## Local Setup & Installation

### 1. Create and Activate Virtual Environment

From `SOLARGRID/backend_python`:

**Windows PowerShell:**
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

**macOS / Linux:**
```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 2. Install Dependencies

```bash
pip install -r requirements.txt
```

### 3. Configure Environment Variables

Copy `.env.example` to `.env` (`.env` is gitignored; never commit real credentials or JWT secrets):

```powershell
Copy-Item .env.example .env
```

Edit `backend_python/.env`:

```env
DB_HOST=localhost
DB_PORT=3306
DB_USER=your_mysql_user
DB_PASSWORD=your_mysql_password
DB_NAME=solar_microgrid_db

JWT_SECRET_KEY=replace-with-a-long-random-secret-key
JWT_ALGORITHM=HS256
ACCESS_TOKEN_EXPIRE_MINUTES=60

FRONTEND_URL=http://localhost:5173
ENVIRONMENT=development
HOST=0.0.0.0
PORT=5000
API_VERSION=1.0.0
```

> **Note on `ENVIRONMENT=production`**: Startup validation requires `JWT_SECRET_KEY` to be changed from the development default (at least 32 characters), `BCRYPT_ROUNDS >= 10`, and `FRONTEND_URL` must not use wildcard `*` with credentialed CORS.

### 4. Verify MySQL Connectivity (Read-Only)

```bash
python scripts/check_db.py
```

### 5. Optional: Bootstrap an Initial Admin Account

Public/API user creation (`POST /api/auth/users`) is restricted to `PROSUMER` and `CONSUMER` accounts. To create an `ADMIN` account (`HouseID = NULL`) via CLI:

```bash
python scripts/bootstrap_admin.py --name "Grid Admin" --email "admin@solargrid.local"
```

---

## Running the Backend Server

Start FastAPI on port `5000` (matching `frontend/.env` `VITE_API_BASE_URL=http://localhost:5000/api`):

```bash
uvicorn app.main:app --reload --host 127.0.0.1 --port 5000
```

Interactive OpenAPI documentation (when running):
- **Swagger UI**: `http://localhost:5000/docs`
- **ReDoc**: `http://localhost:5000/redoc`
- **OpenAPI JSON**: `http://localhost:5000/openapi.json`

---

## Running Automated Tests

The test suite runs against isolated in-memory/temporary SQLite fixtures and mocked error scenarios without altering or touching `solar_microgrid_db`:

```bash
pytest tests/
```

---

## Authentication, Security & Role-Based Access

### Cookies, CSRF & CORS
- **JWT Cookie**: `POST /api/auth/login` sets an `HttpOnly`, `SameSite=Lax` cookie named `solargrid_token` (`Secure` automatically enabled when `ENVIRONMENT=production`).
- **Double-Submit CSRF**: `GET /api/auth/csrf-token` and `POST /api/auth/login` set a readable `XSRF-TOKEN` cookie (`SameSite=Lax`). All `POST`, `PUT`, `PATCH`, and `DELETE` requests under `/api` (except `/api/auth/login`) must include a matching `X-XSRF-TOKEN` header.
- **Origin Validation & CORS**: `CORSMiddleware` allows `FRONTEND_URL` with `allow_credentials=True`; `CsrfAndOriginMiddleware` validates `Origin`/`Referer` headers on state-changing requests.
- **Login Rate Limiting**: Sliding-window rate limiter on `POST /api/auth/login` returning `429 RATE_LIMITED` with `Retry-After` after excessive failed attempts.
- **Live Session Verification**: `get_current_user` verifies the JWT signature/expiry and validates `AccountStatus == 'ACTIVE'` and role-household invariants against `user_account` on every protected request.

### Roles & Household Rules
- **`ADMIN`** (`HouseID = NULL`): Full neighborhood visibility; manages households, smart meters, `PROSUMER`/`CONSUMER` user accounts, energy entries, P2P contracts, and monthly settlements.
- **`PROSUMER`** (linked to `PROSUMER` or `BOTH` household): Scoped to own household; can view/log generation & consumption for own meter, create/manage own P2P contracts (seller or buyer), view own settlements, and view household analytics.
- **`CONSUMER`** (linked to `CONSUMER` or `BOTH` household): Scoped to own household; can view/log consumption for own meter, discover eligible sellers, create/cancel own purchase contracts, view own settlements, and view household consumption/analytics. Cannot view or log solar generation (`403 FORBIDDEN`).

---

## Existing MySQL Database Rules Preserved

This backend never calls `Base.metadata.create_all()`, never alters tables, and preserves all live schema rules:
- **`ON DELETE CASCADE`**: `FK_METER_HOUSEHOLD` (household → meter), `FK_GENERATION_METER`, `FK_CONSUMPTION_METER`, `FK_SETTLEMENT_CONTRACT`.
- **`ON DELETE RESTRICT`**: `FK_CONTRACT_SELLER`, `FK_CONTRACT_BUYER`, `FK_USER_HOUSEHOLD`.
- **Database Triggers**:
  - `CHECK_SELLER` (`BEFORE INSERT` on `p2p_contract`): requires seller household `Role IN ('PROSUMER', 'BOTH')` with an `ACTIVE` meter. Backend also enforces this on `PUT /api/contracts/{id}`.
  - `TRG_USER_ACCOUNT_BI` / `TRG_USER_ACCOUNT_BU`: enforces `ADMIN` (`HouseID IS NULL`) and `PROSUMER`/`CONSUMER` (`HouseID IS NOT NULL`).
- **Cumulative Settlement Limit**: Enforced transactionally in `settlement_service.py` via `SELECT ... FOR UPDATE` on `p2p_contract` and `monthly_settlement` rows so cumulative non-`FAILED` `UnitsTransferred` never exceeds `UnitsAgreed`.

---

## API Reference

All responses wrap payloads in `{"success": true, "data": ...}` (plus `"pagination": {"page", "limit", "total", "totalPages", "hasPrev", "hasNext"}` on list endpoints) and return errors as `{"success": false, "error": {"code": "...", "message": "...", "details": {...}}}`.

### Health
| Method | Path | Auth | Description |
|---|---|---|---|
| `GET` | `/api/health` | Public | Returns `{ status, database, apiVersion }` (`200` connected, `503` degraded). |

### Authentication & User Management (`/api/auth`)
| Method | Path | Auth / Role | Request / Query | Notes |
|---|---|---|---|---|
| `GET` | `/api/auth/csrf-token` | Public | — | Issues `XSRF-TOKEN` cookie and returns `{ csrfToken }`. |
| `POST` | `/api/auth/login` | Public (CSRF-exempt) | `{ email, password }` | Rate-limited; sets `solargrid_token` + `XSRF-TOKEN`; returns `{ user, csrfToken }`. |
| `POST` | `/api/auth/logout` | CSRF-protected | — | Clears `solargrid_token` and `XSRF-TOKEN` cookies. |
| `GET` | `/api/auth/me` | Active user | — | Returns authenticated user profile (`userId`, `name`, `email`, `userRole`, `houseId`, `accountStatus`, `household`, `meter`). |
| `GET` | `/api/auth/users` | `ADMIN` | `?page&limit&role&status` | Lists user accounts with nested `household` (never includes `PasswordHash`). |
| `POST` | `/api/auth/users` | `ADMIN` + CSRF | `{ name, email, password, userRole, houseId, accountStatus }` | Provisions `PROSUMER`/`CONSUMER` account (`201`). Rejects `ADMIN` creation via web API (`403`). |
| `PATCH` | `/api/auth/users/{user_id}/status` | `ADMIN` + CSRF | `{ accountStatus }` | Activates/deactivates another user (`ACTIVE`/`INACTIVE`); blocks self-modification. |

### Households (`/api/households`)
| Method | Path | Auth / Role | Request / Query | Notes |
|---|---|---|---|---|
| `GET` | `/api/households` | Active user | `?page&limit&search&role` | `ADMIN` sees all; non-admin scoped to own `HouseID`. Includes joined `MeterID`, `MeterNumber`, `MeterStatus`. |
| `GET` | `/api/households/{house_id}` | Active user | — | `ADMIN` or owning household (`403` otherwise). |
| `POST` | `/api/households` | `ADMIN` + CSRF | `{ ownerName, address, role }` | Roles: `PROSUMER`, `CONSUMER`, `BOTH` (`201`). |
| `PUT` | `/api/households/{house_id}` | `ADMIN` + CSRF | `{ ownerName?, address?, role? }` | Updates household fields. |
| `DELETE` | `/api/households/{house_id}` | `ADMIN` + CSRF | — | Blocked (`409 HOUSEHOLD_IN_USE`) if referenced by `user_account` or `p2p_contract`. |

### Smart Meters (`/api/meters`)
| Method | Path | Auth / Role | Request / Query | Notes |
|---|---|---|---|---|
| `GET` | `/api/meters` | Active user | `?page&limit&status&search` | `ADMIN` sees all; non-admin scoped to own household meter. Returns `OwnerName`, `HouseholdRole`. |
| `GET` | `/api/meters/{meter_id}` | Active user | — | `ADMIN` or owning household (`403` otherwise). |
| `POST` | `/api/meters` | `ADMIN` + CSRF | `{ houseId?, meterNumber, installationDate, meterStatus }` | Enforces unique `MeterNumber` (`409`) and 1:1 `HouseID` (`409`), preserving nullable `HouseID` (`201`). |
| `PUT` | `/api/meters/{meter_id}` | `ADMIN` + CSRF | `{ houseId?, meterNumber?, installationDate?, meterStatus? }` | Supports `houseId: null` unassignment. |
| `DELETE` | `/api/meters/{meter_id}` | `ADMIN` + CSRF | — | Cascades generation/consumption rows via DB FK. |

### Energy Generation & Consumption (`/api/generation`, `/api/consumption`)
| Method | Path | Auth / Role | Request / Query | Notes |
|---|---|---|---|---|
| `GET` | `/api/generation` | `ADMIN`, `PROSUMER` | `?page&limit&startDate&endDate&houseId` | Non-admin scoped to own meter (`403` for `CONSUMER` or foreign `?houseId`). |
| `POST` | `/api/generation` | `ADMIN`, `PROSUMER` + CSRF | `{ meterId?, generationDate, unitsGenerated }` | `unitsGenerated >= 0`; requires `PROSUMER`/`BOTH` meter; `ADMIN` may pass `meterId: null` (`201`). |
| `GET` | `/api/generation/balance` | Active user | `?startDate&endDate&month&houseId` | Period-matched `reportingPeriod`, `totals`, `households`, `monthlyHistory`. |
| `GET` | `/api/consumption` | Active user | `?page&limit&startDate&endDate&houseId` | `ADMIN` sees all; non-admin scoped to own meter. |
| `POST` | `/api/consumption` | Active user + CSRF | `{ meterId?, consumptionDate, unitsConsumed }` | `unitsConsumed >= 0`; enforces meter ownership for non-admins (`201`). |

### P2P Contracts (`/api/contracts`)
| Method | Path | Auth / Role | Request / Query | Notes |
|---|---|---|---|---|
| `GET` | `/api/contracts` | Active user | `?page&limit&status&startDate&endDate` | Scoped to participation for non-admins. Includes `SettledUnits`, `RemainingUnits`, `TotalContractValue`. |
| `GET` | `/api/contracts/eligible-sellers` | Active user | `?month&startDate&endDate` | Returns `PROSUMER`/`BOTH` households with `ACTIVE` meters and period surplus. |
| `GET` | `/api/contracts/participants` | Active user | `?month&startDate&endDate` | Returns `eligibleSellers` and `potentialBuyers`. |
| `GET` | `/api/contracts/{contract_id}` | Active user | — | Contract detail + linked `settlements` (party or `ADMIN` only). |
| `POST` | `/api/contracts` | Active user + CSRF | `{ sellerHouseId, buyerHouseId, contractDate, unitsAgreed, pricePerUnit, contractStatus }` | Validates distinct houses, positive values, seller eligibility (`201`). |
| `PUT` | `/api/contracts/{contract_id}` | Active user + CSRF | `{ sellerHouseId?, buyerHouseId?, contractDate?, unitsAgreed?, pricePerUnit?, contractStatus? }` | Re-validates seller eligibility; non-admin restricted to status transitions (`COMPLETED` by seller only, `CANCELLED` by seller/buyer). |
| `DELETE` | `/api/contracts/{contract_id}` | `ADMIN` + CSRF | — | Cascades linked settlements via DB FK. |

### Monthly Settlements (`/api/settlements`)
| Method | Path | Auth / Role | Request / Query | Notes |
|---|---|---|---|---|
| `GET` | `/api/settlements` | Active user | `?page&limit&month&status&contractId` | Scoped to household participation for non-admins. Includes `SettlementValue`. |
| `GET` | `/api/settlements/{settlement_id}` | Active user | — | Party to linked contract or `ADMIN` only. |
| `POST` | `/api/settlements` | `ADMIN` + CSRF | `{ contractId, settlementMonth, unitsTransferred, settlementStatus }` | `FOR UPDATE` transaction enforcing non-`FAILED` sum `<= UnitsAgreed` (`details.remainingUnits` on overflow) (`201`). |
| `PUT` | `/api/settlements/{settlement_id}` | `ADMIN` + CSRF | `{ settlementMonth?, unitsTransferred?, settlementStatus? }` | Transactionally revalidates limits on `FAILED <-> PENDING/PAID` transitions. |

### Dashboards & Analytics (`/api/dashboard`)
| Method | Path | Auth / Role | Request / Query | Notes |
|---|---|---|---|---|
| `GET` | `/api/dashboard/summary` | Active user | `?houseId` | Role-scoped KPIs (`scope`, `householdRoles`, `meterStatuses`, `settlementSummary`, `calculatedPeriodBalance`). |
| `GET` | `/api/dashboard/generation` | Active user | `?startDate&endDate&houseId` | Daily `{ date, totalUnits }` + `totalUnits` (`CONSUMER` self-scope returns empty/zero). |
| `GET` | `/api/dashboard/consumption` | Active user | `?startDate&endDate&houseId` | Daily `{ date, totalUnits }` + `totalUnits`. |
| `GET` | `/api/dashboard/trading` | Active user | `?startDate&endDate&houseId` | `contractsByStatus`, `dailyTrading` (excludes `CANCELLED`), `settlementSummary` (excludes `FAILED`). |
| `GET` | `/api/dashboard/recent-activity` | Active user | `?limit` | `recentContracts`, `recentSettlements`, `recentGeneration`, `recentConsumption`, and unified `activities`. |
| `GET` | `/api/dashboard/energy-balance` | Active user | `?startDate&endDate&month&houseId` | Delegates to shared `energy_service.get_energy_balance`. |
