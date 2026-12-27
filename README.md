# SOLARGRID – P2P Neighborhood Solar Microgrid Management System

A simple, academic DBMS mini-project built with **Python Flask**, **MySQL (`mysql-connector-python`)**, **HTML5**, **CSS3**, and minimal **Vanilla JavaScript**. It connects directly to the existing `solar_microgrid_db` MySQL database using parameterized SQL queries and preserves all existing tables, primary/foreign keys, `CHECK` and `UNIQUE` constraints, and database triggers.

## Technology Stack

- **Backend**: Python, Flask, `mysql-connector-python`, `python-dotenv`
- **Frontend**: HTML5 (Jinja2 templates), CSS3, Vanilla JavaScript
- **Database**: MySQL (`solar_microgrid_db`)

## Project Structure

```text
SOLARGRID/
├── app.py                        # Flask routes and direct parameterized SQL queries
├── db.py                         # MySQL connection and query helpers (mysql.connector)
├── config.py                     # Environment variable configuration
├── database/
│   └── solar_microgrid_db.sql    # Reference export of the existing schema and triggers
├── templates/
│   ├── index.html                # Home page and MySQL connection status
│   ├── dashboard.html            # Aggregate summary dashboard
│   ├── households.html           # Household & meter CRUD management
│   ├── energy.html               # Energy generation & consumption records
│   ├── contracts.html            # P2P energy contracts management
│   └── settlements.html          # Monthly settlement records
├── static/
│   ├── style.css                 # Clean light theme styling
│   └── script.js                 # Simple delete confirmation helper
├── requirements.txt
├── .env.example
├── .gitignore
└── README.md
```

## Database Design (Existing `solar_microgrid_db`)

The application reads from and writes directly to the existing MySQL database without recreating tables or overriding database rules. See `database/solar_microgrid_db.sql` for the reference schema export (not executed automatically on startup).

- **Tables (7)**:
  - `household` (`Role` CHECK: `PROSUMER`, `CONSUMER`, `BOTH`)
  - `microgrid_meter` (`HouseID` UNIQUE 1:1 FK with `ON DELETE CASCADE`, `MeterNumber` UNIQUE, `MeterStatus` CHECK: `ACTIVE`, `INACTIVE`, `MAINTENANCE`)
  - `energy_generation` (`UnitsGenerated >= 0`, FK to `microgrid_meter` with `ON DELETE CASCADE`)
  - `energy_consumption` (`UnitsConsumed >= 0`, FK to `microgrid_meter` with `ON DELETE CASCADE`)
  - `p2p_contract` (`SellerHouseID <> BuyerHouseID`, `UnitsAgreed > 0`, `PricePerUnit > 0`, `ContractStatus` CHECK: `ACTIVE`, `COMPLETED`, `CANCELLED`, FKs with `ON DELETE RESTRICT`)
  - `monthly_settlement` (`UnitsTransferred >= 0`, `SettlementStatus` CHECK: `PENDING`, `PAID`, `FAILED`, FK to `p2p_contract` with `ON DELETE CASCADE`)
  - `user_account` (`Email` UNIQUE, `UserRole` CHECK: `ADMIN`, `PROSUMER`, `CONSUMER`, `AccountStatus` CHECK: `ACTIVE`, `INACTIVE`)
- **Database Triggers (3)**:
  - `CHECK_SELLER` (`BEFORE INSERT` on `p2p_contract`) — ensures the seller household has role `PROSUMER` or `BOTH` and an `ACTIVE` meter.
  - `TRG_USER_ACCOUNT_BI` (`BEFORE INSERT` on `user_account`) — enforces `HouseID IS NULL` for `ADMIN` and non-null `HouseID` for `PROSUMER`/`CONSUMER`.
  - `TRG_USER_ACCOUNT_BU` (`BEFORE UPDATE` on `user_account`) — enforces the same `HouseID`/role invariant on updates.

## Prerequisites

- Python 3.10+
- Running MySQL Server containing `solar_microgrid_db` (accessible via MySQL Workbench as well)

## Setup & Run Instructions

1. **Create your local `.env` file** (do not commit `.env` to Git):

   ```bash
   copy .env.example .env
   ```

   Update `.env` with your local MySQL credentials:

   ```env
   DB_HOST=localhost
   DB_PORT=3306
   DB_USER=root
   DB_PASSWORD=your_mysql_password
   DB_NAME=solar_microgrid_db
   FLASK_SECRET_KEY=replace-with-a-random-local-secret
   FLASK_PORT=5000
   ```

2. **Install Python dependencies**:

   ```bash
   pip install -r requirements.txt
   ```

3. **Start the Flask application**:

   ```bash
   python app.py
   ```

4. Open `http://localhost:5000` (or `http://127.0.0.1:5000`) in your browser. Changes made in the web UI appear immediately in MySQL Workbench, and rows edited in MySQL Workbench appear on page refresh.

## Application Routes

| Route | Purpose |
| --- | --- |
| `GET /` | Home overview & live MySQL connection verification |
| `GET /dashboard` | SQL aggregate summary across households, meters, energy, contracts, and settlements |
| `GET /households` | View, add, edit, and delete households; add meters and update meter status |
| `GET /energy` | View and record solar energy generation and consumption entries |
| `GET /contracts` | View P2P energy contracts, create contracts (validated by `CHECK_SELLER`), and update status |
| `GET /settlements` | View monthly settlements, add settlement entries, and update settlement status |
