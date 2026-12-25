# SOLARGRID — P2P Neighborhood Solar Microgrid Management System

**Powering Communities Through Shared Solar Energy**

SOLARGRID is a full-stack peer-to-peer (P2P) neighborhood solar energy trading and microgrid management platform built with a **React + Vite** frontend and a **Python + FastAPI** backend connected to an existing **MySQL** database (`solar_microgrid_db`).

---

## System Architecture

```text
┌──────────────────────────────┐        HTTPS / HTTP (Credentials + X-XSRF-TOKEN)        ┌─────────────────────────────────┐
│   React 18 + Vite Frontend   │ ◄─────────────────────────────────────────────────────► │   Python FastAPI Backend        │
│   http://localhost:5173      │      Axios (withCredentials, HttpOnly solargrid_token)  │   http://localhost:5000/api     │
└──────────────────────────────┘                                                         └────────────────┬────────────────┘
                                                                                                          │ SQLAlchemy 2.0
                                                                                                          │ + PyMySQL
                                                                                                          ▼
                                                                                         ┌─────────────────────────────────┐
                                                                                         │   MySQL 8 (solar_microgrid_db)  │
                                                                                         │   7 Tables + 3 Triggers         │
                                                                                         └─────────────────────────────────┘
```

No Node.js backend is required—the React frontend communicates directly with the FastAPI backend.

---

## Technology Stack

### Backend (`backend_python/`)
- **Python 3.11+**, **FastAPI**, **Uvicorn**
- **SQLAlchemy 2.0**, **PyMySQL**, **MySQL 8**
- **Pydantic v2**, **Pydantic Settings**
- **PyJWT**, **bcrypt** (`$2b$` / `$2a$` compatible), HttpOnly JWT cookies (`solargrid_token`), Double-Submit CSRF (`XSRF-TOKEN` / `X-XSRF-TOKEN`), Login Rate Limiting
- **Pytest**, **HTTPX**

### Frontend (`frontend/`)
- **React 18**, **Vite**, **React Router v6**
- **Axios**, **Tailwind CSS**, **Recharts**, **Lucide React**

---

## Main Features

- **Role-Based Portals**:
  - **ADMIN**: Neighborhood overview, Household CRUD, 1:1 Smart Meter CRUD, User Account provisioning/activation, system-wide energy logs, P2P contracts, monthly settlements, and analytics.
  - **PROSUMER**: Household solar generation & consumption monitoring, period-matched surplus balance, P2P selling/buying marketplace, contract completion/cancellation, and household analytics.
  - **CONSUMER**: Household demand & deficit tracking, discovery of eligible sellers with active meters, P2P purchase contracts, settlement viewing, and analytics.
- **Database Integrity**: Preserves existing MySQL constraints, `ON DELETE CASCADE` / `ON DELETE RESTRICT` foreign keys, and triggers (`CHECK_SELLER`, `TRG_USER_ACCOUNT_BI`, `TRG_USER_ACCOUNT_BU`), plus transactional `SELECT ... FOR UPDATE` enforcement of cumulative non-`FAILED` monthly settlement limits.

---

## Repository Structure

```text
SOLARGRID/
├── backend_python/              # Complete Python FastAPI backend
│   ├── app/
│   │   ├── main.py              # FastAPI app, middleware, exception handlers
│   │   ├── config.py            # Environment settings
│   │   ├── database.py          # SQLAlchemy 2.0 engine & pooling
│   │   ├── models/              # ORM mappings for the 7 existing tables
│   │   ├── schemas/             # Pydantic validation & response schemas
│   │   ├── routers/             # API routes (/api/*)
│   │   ├── controllers/         # Request/response controllers
│   │   ├── services/            # Business logic & transactions
│   │   ├── middleware/          # Auth, RBAC, CSRF/Origin, rate limiting
│   │   └── utils/               # Security, logging, exceptions, pagination
│   ├── scripts/
│   │   ├── check_db.py          # Read-only DB connectivity verification
│   │   └── bootstrap_admin.py   # CLI helper to create ADMIN users
│   ├── tests/                   # Automated Pytest suite
│   ├── pytest.ini
│   ├── requirements.txt
│   ├── .env.example
│   └── README.md                # Detailed backend & API reference
├── frontend/                    # React + Vite frontend
│   ├── src/
│   ├── .env.example
│   ├── package.json
│   └── vite.config.js
├── *.sql                        # Existing project SQL scripts & reference backup
├── .gitignore
└── README.md
```

---

## Setup & Installation

### 1. Backend Setup (`backend_python/`)

```powershell
cd backend_python
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

Update `backend_python/.env` with your local MySQL credentials (`DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASSWORD`, `DB_NAME=solar_microgrid_db`) and a strong `JWT_SECRET_KEY`. Never commit `.env`.

Verify database connectivity (read-only):

```powershell
python scripts/check_db.py
```

If you need an initial administrator login in `user_account`:

```powershell
python scripts/bootstrap_admin.py --name "Grid Admin" --email "admin@solargrid.local"
```

### 2. Frontend Setup (`frontend/`)

Ensure `frontend/.env` exists (copy from `frontend/.env.example` if needed):

```env
VITE_API_BASE_URL=http://localhost:5000/api
```

Install frontend dependencies:

```powershell
cd frontend
npm install
```

---

## Running Locally

### Terminal 1 — Start FastAPI Backend (port `5000`)

```powershell
cd backend_python
.\.venv\Scripts\Activate.ps1
uvicorn app.main:app --reload --host 127.0.0.1 --port 5000
```

API interactive documentation:
- Swagger UI: `http://localhost:5000/docs`
- ReDoc: `http://localhost:5000/redoc`
- Health Check: `http://localhost:5000/api/health`

### Terminal 2 — Start React Frontend (port `5173`)

```powershell
cd frontend
npm run dev
```

*(On Windows PowerShell if `npm.ps1` script execution is disabled, run `npm.cmd run dev`.)*

Open `http://localhost:5173` in your browser.

---

## Testing & Verification Commands

### Backend Automated Tests

```powershell
cd backend_python
.\.venv\Scripts\python.exe -m pytest tests/
```

### Frontend Production Build

```powershell
cd frontend
npm run build
```

*(Or `npm.cmd run build` on Windows PowerShell.)*

---

## Environment Variables Reference

| File | Variable | Purpose |
|---|---|---|
| `backend_python/.env` | `DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASSWORD`, `DB_NAME` | Existing MySQL `solar_microgrid_db` connection |
| `backend_python/.env` | `JWT_SECRET_KEY`, `JWT_ALGORITHM`, `ACCESS_TOKEN_EXPIRE_MINUTES` | JWT signing & expiration |
| `backend_python/.env` | `FRONTEND_URL`, `ENVIRONMENT`, `HOST`, `PORT` | CORS origin, cookie security mode, server bind (`5000`) |
| `frontend/.env` | `VITE_API_BASE_URL` | FastAPI base URL (`http://localhost:5000/api`) |

See [backend_python/README.md](backend_python/README.md) for the complete endpoint reference and security details.
