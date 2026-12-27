"""SOLARGRID - Simple Flask + MySQL DBMS Mini-Project Application."""

from datetime import date
from decimal import Decimal, InvalidOperation
import os

from flask import Flask, flash, redirect, render_template, request, url_for
import mysql.connector

from config import FLASK_PORT, FLASK_SECRET_KEY
from db import execute_query, fetch_all, fetch_one

app = Flask(__name__)
app.secret_key = FLASK_SECRET_KEY


def parse_decimal(value, field_name):
    """Parse a form number into a Decimal for parameterized SQL queries."""
    try:
        return Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        raise ValueError(f"{field_name} must be a valid number.")


@app.route("/")
def index():
    """Home page showing project overview and MySQL database connectivity status."""
    db_connected = False
    db_name = None
    try:
        row = fetch_one("SELECT DATABASE() AS db_name")
        if row:
            db_connected = True
            db_name = row["db_name"]
    except mysql.connector.Error as err:
        flash(f"Could not connect to MySQL: {err.msg}", "error")

    return render_template("index.html", db_connected=db_connected, db_name=db_name)


@app.route("/dashboard")
def dashboard():
    """Dashboard displaying SQL aggregate counts and household summary from MySQL."""
    summary = {
        "total_households": 0,
        "total_meters": 0,
        "total_generated": 0,
        "total_consumed": 0,
        "total_contracts": 0,
        "total_settlements": 0,
    }
    household_summary = []
    users = []

    try:
        summary["total_households"] = fetch_one(
            "SELECT COUNT(*) AS total FROM household"
        )["total"]
        summary["total_meters"] = fetch_one(
            "SELECT COUNT(*) AS total FROM microgrid_meter"
        )["total"]
        summary["total_generated"] = fetch_one(
            "SELECT COALESCE(SUM(UnitsGenerated), 0) AS total FROM energy_generation"
        )["total"]
        summary["total_consumed"] = fetch_one(
            "SELECT COALESCE(SUM(UnitsConsumed), 0) AS total FROM energy_consumption"
        )["total"]
        summary["total_contracts"] = fetch_one(
            "SELECT COUNT(*) AS total FROM p2p_contract"
        )["total"]
        summary["total_settlements"] = fetch_one(
            "SELECT COUNT(*) AS total FROM monthly_settlement"
        )["total"]

        # Aggregate generation and consumption separately before joining to avoid double-counting
        household_summary = fetch_all(
            """
            SELECT
                h.HouseID,
                h.OwnerName,
                h.Role,
                m.MeterNumber,
                m.MeterStatus,
                COALESCE(g.total_gen, 0) AS total_gen,
                COALESCE(c.total_cons, 0) AS total_cons
            FROM household h
            LEFT JOIN microgrid_meter m ON h.HouseID = m.HouseID
            LEFT JOIN (
                SELECT MeterID, SUM(UnitsGenerated) AS total_gen
                FROM energy_generation
                GROUP BY MeterID
            ) g ON m.MeterID = g.MeterID
            LEFT JOIN (
                SELECT MeterID, SUM(UnitsConsumed) AS total_cons
                FROM energy_consumption
                GROUP BY MeterID
            ) c ON m.MeterID = c.MeterID
            ORDER BY h.HouseID
            """
        )

        # Read user_account safely without selecting PasswordHash
        users = fetch_all(
            """
            SELECT UserID, HouseID, Name, Email, UserRole, AccountStatus
            FROM user_account
            ORDER BY UserID
            """
        )
    except mysql.connector.Error as err:
        flash(f"Database error: {err.msg}", "error")

    return render_template(
        "dashboard.html",
        summary=summary,
        household_summary=household_summary,
        users=users,
    )


@app.route("/households")
def households():
    """View households and smart meters, with optional ?edit=<id> prefill."""
    edit_id = request.args.get("edit", type=int)
    editing_household = None
    household_rows = []
    meter_rows = []

    try:
        household_rows = fetch_all(
            """
            SELECT
                h.HouseID,
                h.OwnerName,
                h.Address,
                h.Role,
                m.MeterID,
                m.MeterNumber,
                m.MeterStatus
            FROM household h
            LEFT JOIN microgrid_meter m ON h.HouseID = m.HouseID
            ORDER BY h.HouseID
            """
        )
        meter_rows = fetch_all(
            """
            SELECT
                m.MeterID,
                m.HouseID,
                m.MeterNumber,
                m.InstallationDate,
                m.MeterStatus,
                h.OwnerName
            FROM microgrid_meter m
            LEFT JOIN household h ON m.HouseID = h.HouseID
            ORDER BY m.MeterID
            """
        )
        if edit_id:
            editing_household = fetch_one(
                "SELECT HouseID, OwnerName, Address, Role FROM household WHERE HouseID = %s",
                (edit_id,),
            )
    except mysql.connector.Error as err:
        flash(f"Database error: {err.msg}", "error")

    return render_template(
        "households.html",
        households=household_rows,
        meters=meter_rows,
        editing_household=editing_household,
        today=date.today().isoformat(),
    )


@app.route("/households/add", methods=["POST"])
def add_household():
    """Insert a new household record into MySQL."""
    owner_name = request.form.get("owner_name", "").strip()
    address = request.form.get("address", "").strip()
    role = request.form.get("role", "").strip().upper()

    if not owner_name or not address or not role:
        flash("Owner name, address, and role are required.", "error")
        return redirect(url_for("households"))

    try:
        execute_query(
            "INSERT INTO household (OwnerName, Address, Role) VALUES (%s, %s, %s)",
            (owner_name, address, role),
        )
        flash("Household added successfully.", "success")
    except mysql.connector.Error as err:
        flash(f"Database error: {err.msg}", "error")

    return redirect(url_for("households"))


@app.route("/households/edit/<int:house_id>", methods=["POST"])
def edit_household(house_id):
    """Update an existing household record in MySQL."""
    owner_name = request.form.get("owner_name", "").strip()
    address = request.form.get("address", "").strip()
    role = request.form.get("role", "").strip().upper()

    if not owner_name or not address or not role:
        flash("Owner name, address, and role are required.", "error")
        return redirect(url_for("households", edit=house_id))

    try:
        execute_query(
            "UPDATE household SET OwnerName = %s, Address = %s, Role = %s WHERE HouseID = %s",
            (owner_name, address, role, house_id),
        )
        flash(f"Household #{house_id} updated successfully.", "success")
    except mysql.connector.Error as err:
        flash(f"Database error: {err.msg}", "error")

    return redirect(url_for("households"))


@app.route("/households/delete/<int:house_id>", methods=["POST"])
def delete_household(house_id):
    """Delete a household record (enforces MySQL ON DELETE RESTRICT / CASCADE)."""
    try:
        execute_query("DELETE FROM household WHERE HouseID = %s", (house_id,))
        flash(f"Household #{house_id} deleted successfully.", "success")
    except mysql.connector.Error as err:
        flash(f"Cannot delete Household #{house_id}: {err.msg}", "error")

    return redirect(url_for("households"))


@app.route("/meters/add", methods=["POST"])
def add_meter():
    """Assign a new smart meter to a household (1:1 UQ_METER_HOUSEHOLD constraint)."""
    house_id_raw = request.form.get("house_id", "").strip()
    meter_number = request.form.get("meter_number", "").strip()
    installation_date = request.form.get("installation_date", "").strip()
    meter_status = request.form.get("meter_status", "ACTIVE").strip().upper()

    if not meter_number or not installation_date:
        flash("Meter number and installation date are required.", "error")
        return redirect(url_for("households"))

    house_id = int(house_id_raw) if house_id_raw else None

    try:
        execute_query(
            """
            INSERT INTO microgrid_meter (HouseID, MeterNumber, InstallationDate, MeterStatus)
            VALUES (%s, %s, %s, %s)
            """,
            (house_id, meter_number, installation_date, meter_status),
        )
        flash(f"Smart meter {meter_number} added successfully.", "success")
    except mysql.connector.Error as err:
        flash(f"Database error: {err.msg}", "error")

    return redirect(url_for("households"))


@app.route("/meters/status/<int:meter_id>", methods=["POST"])
def update_meter_status(meter_id):
    """Update a smart meter's operational status."""
    meter_status = request.form.get("meter_status", "").strip().upper()
    try:
        execute_query(
            "UPDATE microgrid_meter SET MeterStatus = %s WHERE MeterID = %s",
            (meter_status, meter_id),
        )
        flash(f"Meter #{meter_id} status updated to {meter_status}.", "success")
    except mysql.connector.Error as err:
        flash(f"Database error: {err.msg}", "error")

    return redirect(url_for("households"))


@app.route("/energy")
def energy():
    """View energy generation and consumption records and log new entries."""
    generations = []
    consumptions = []
    meters = []

    try:
        generations = fetch_all(
            """
            SELECT
                g.GenerationID,
                g.MeterID,
                m.MeterNumber,
                h.OwnerName,
                h.Role,
                g.GenerationDate,
                g.UnitsGenerated
            FROM energy_generation g
            LEFT JOIN microgrid_meter m ON g.MeterID = m.MeterID
            LEFT JOIN household h ON m.HouseID = h.HouseID
            ORDER BY g.GenerationDate DESC, g.GenerationID DESC
            """
        )
        consumptions = fetch_all(
            """
            SELECT
                c.ConsumptionID,
                c.MeterID,
                m.MeterNumber,
                h.OwnerName,
                h.Role,
                c.ConsumptionDate,
                c.UnitsConsumed
            FROM energy_consumption c
            LEFT JOIN microgrid_meter m ON c.MeterID = m.MeterID
            LEFT JOIN household h ON m.HouseID = h.HouseID
            ORDER BY c.ConsumptionDate DESC, c.ConsumptionID DESC
            """
        )
        meters = fetch_all(
            """
            SELECT m.MeterID, m.MeterNumber, m.MeterStatus, h.OwnerName, h.Role
            FROM microgrid_meter m
            LEFT JOIN household h ON m.HouseID = h.HouseID
            ORDER BY m.MeterID
            """
        )
    except mysql.connector.Error as err:
        flash(f"Database error: {err.msg}", "error")

    return render_template(
        "energy.html",
        generations=generations,
        consumptions=consumptions,
        meters=meters,
        today=date.today().isoformat(),
    )


@app.route("/energy/generation/add", methods=["POST"])
def add_generation():
    """Insert a new solar generation record."""
    meter_id = request.form.get("meter_id", type=int)
    gen_date = request.form.get("generation_date", "").strip()
    units_raw = request.form.get("units_generated", "").strip()

    if not meter_id or not gen_date or not units_raw:
        flash("Meter, generation date, and units generated are required.", "error")
        return redirect(url_for("energy"))

    try:
        units = parse_decimal(units_raw, "Units generated")
        execute_query(
            """
            INSERT INTO energy_generation (MeterID, GenerationDate, UnitsGenerated)
            VALUES (%s, %s, %s)
            """,
            (meter_id, gen_date, units),
        )
        flash("Energy generation record added successfully.", "success")
    except ValueError as err:
        flash(str(err), "error")
    except mysql.connector.Error as err:
        flash(f"Database error: {err.msg}", "error")

    return redirect(url_for("energy"))


@app.route("/energy/consumption/add", methods=["POST"])
def add_consumption():
    """Insert a new energy consumption record."""
    meter_id = request.form.get("meter_id", type=int)
    cons_date = request.form.get("consumption_date", "").strip()
    units_raw = request.form.get("units_consumed", "").strip()

    if not meter_id or not cons_date or not units_raw:
        flash("Meter, consumption date, and units consumed are required.", "error")
        return redirect(url_for("energy"))

    try:
        units = parse_decimal(units_raw, "Units consumed")
        execute_query(
            """
            INSERT INTO energy_consumption (MeterID, ConsumptionDate, UnitsConsumed)
            VALUES (%s, %s, %s)
            """,
            (meter_id, cons_date, units),
        )
        flash("Energy consumption record added successfully.", "success")
    except ValueError as err:
        flash(str(err), "error")
    except mysql.connector.Error as err:
        flash(f"Database error: {err.msg}", "error")

    return redirect(url_for("energy"))


@app.route("/contracts")
def contracts():
    """Display P2P contracts and allow creating/updating contracts via MySQL triggers."""
    contract_rows = []
    households_list = []

    try:
        contract_rows = fetch_all(
            """
            SELECT
                c.ContractID,
                c.SellerHouseID,
                s.OwnerName AS SellerName,
                c.BuyerHouseID,
                b.OwnerName AS BuyerName,
                c.ContractDate,
                c.UnitsAgreed,
                c.PricePerUnit,
                c.ContractStatus
            FROM p2p_contract c
            LEFT JOIN household s ON c.SellerHouseID = s.HouseID
            LEFT JOIN household b ON c.BuyerHouseID = b.HouseID
            ORDER BY c.ContractDate DESC, c.ContractID DESC
            """
        )
        households_list = fetch_all(
            """
            SELECT h.HouseID, h.OwnerName, h.Role, m.MeterStatus
            FROM household h
            LEFT JOIN microgrid_meter m ON h.HouseID = m.HouseID
            ORDER BY h.HouseID
            """
        )
    except mysql.connector.Error as err:
        flash(f"Database error: {err.msg}", "error")

    return render_template(
        "contracts.html",
        contracts=contract_rows,
        households=households_list,
        today=date.today().isoformat(),
    )


@app.route("/contracts/add", methods=["POST"])
def add_contract():
    """Insert a P2P contract; MySQL CHECK_SELLER trigger and CHECK constraints enforce rules."""
    seller_id = request.form.get("seller_house_id", type=int)
    buyer_id = request.form.get("buyer_house_id", type=int)
    contract_date = request.form.get("contract_date", "").strip()
    units_raw = request.form.get("units_agreed", "").strip()
    price_raw = request.form.get("price_per_unit", "").strip()
    status = request.form.get("contract_status", "ACTIVE").strip().upper()

    if not seller_id or not buyer_id or not contract_date or not units_raw or not price_raw:
        flash("All contract fields are required.", "error")
        return redirect(url_for("contracts"))

    try:
        units_agreed = parse_decimal(units_raw, "Units agreed")
        price_per_unit = parse_decimal(price_raw, "Price per unit")
        execute_query(
            """
            INSERT INTO p2p_contract
                (SellerHouseID, BuyerHouseID, ContractDate, UnitsAgreed, PricePerUnit, ContractStatus)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (seller_id, buyer_id, contract_date, units_agreed, price_per_unit, status),
        )
        flash("P2P contract created successfully.", "success")
    except ValueError as err:
        flash(str(err), "error")
    except mysql.connector.Error as err:
        flash(f"Database rejected contract: {err.msg}", "error")

    return redirect(url_for("contracts"))


@app.route("/contracts/status/<int:contract_id>", methods=["POST"])
def update_contract_status(contract_id):
    """Update a contract's status (ACTIVE, COMPLETED, or CANCELLED)."""
    status = request.form.get("contract_status", "").strip().upper()
    try:
        execute_query(
            "UPDATE p2p_contract SET ContractStatus = %s WHERE ContractID = %s",
            (status, contract_id),
        )
        flash(f"Contract #{contract_id} updated to {status}.", "success")
    except mysql.connector.Error as err:
        flash(f"Database error: {err.msg}", "error")

    return redirect(url_for("contracts"))


@app.route("/settlements")
def settlements():
    """Display monthly settlement records and allow basic status/entry updates."""
    settlement_rows = []
    contract_options = []

    try:
        settlement_rows = fetch_all(
            """
            SELECT
                ms.SettlementID,
                ms.ContractID,
                ms.SettlementMonth,
                ms.UnitsTransferred,
                ms.SettlementStatus,
                s.OwnerName AS SellerName,
                b.OwnerName AS BuyerName,
                c.UnitsAgreed,
                c.PricePerUnit
            FROM monthly_settlement ms
            LEFT JOIN p2p_contract c ON ms.ContractID = c.ContractID
            LEFT JOIN household s ON c.SellerHouseID = s.HouseID
            LEFT JOIN household b ON c.BuyerHouseID = b.HouseID
            ORDER BY ms.SettlementID DESC
            """
        )
        contract_options = fetch_all(
            """
            SELECT
                c.ContractID,
                s.OwnerName AS SellerName,
                b.OwnerName AS BuyerName,
                c.UnitsAgreed,
                c.ContractStatus
            FROM p2p_contract c
            LEFT JOIN household s ON c.SellerHouseID = s.HouseID
            LEFT JOIN household b ON c.BuyerHouseID = b.HouseID
            ORDER BY c.ContractID
            """
        )
    except mysql.connector.Error as err:
        flash(f"Database error: {err.msg}", "error")

    return render_template(
        "settlements.html",
        settlements=settlement_rows,
        contracts=contract_options,
    )


@app.route("/settlements/add", methods=["POST"])
def add_settlement():
    """Insert a monthly settlement record into MySQL."""
    contract_id = request.form.get("contract_id", type=int)
    settlement_month = request.form.get("settlement_month", "").strip()
    units_raw = request.form.get("units_transferred", "").strip()
    status = request.form.get("settlement_status", "PENDING").strip().upper()

    if not contract_id or not settlement_month or not units_raw:
        flash("Contract, settlement month, and units transferred are required.", "error")
        return redirect(url_for("settlements"))

    try:
        units_transferred = parse_decimal(units_raw, "Units transferred")
        execute_query(
            """
            INSERT INTO monthly_settlement
                (ContractID, SettlementMonth, UnitsTransferred, SettlementStatus)
            VALUES (%s, %s, %s, %s)
            """,
            (contract_id, settlement_month, units_transferred, status),
        )
        flash("Monthly settlement recorded successfully.", "success")
    except ValueError as err:
        flash(str(err), "error")
    except mysql.connector.Error as err:
        flash(f"Database error: {err.msg}", "error")

    return redirect(url_for("settlements"))


@app.route("/settlements/status/<int:settlement_id>", methods=["POST"])
def update_settlement_status(settlement_id):
    """Update a monthly settlement's status (PENDING, PAID, or FAILED)."""
    status = request.form.get("settlement_status", "").strip().upper()
    try:
        execute_query(
            "UPDATE monthly_settlement SET SettlementStatus = %s WHERE SettlementID = %s",
            (status, settlement_id),
        )
        flash(f"Settlement #{settlement_id} updated to {status}.", "success")
    except mysql.connector.Error as err:
        flash(f"Database error: {err.msg}", "error")

    return redirect(url_for("settlements"))


if __name__ == "__main__":
    debug_mode = os.getenv("FLASK_DEBUG", "false").lower() == "true"
    app.run(host="127.0.0.1", port=FLASK_PORT, debug=debug_mode)
