"""
Database Service Layer for FixFlowDB
Project: Repair Request and Tracking System for UC Main Facilities

Two backends, picked by the DATABASE_URL environment variable:
  - not set (default)        -> local SQL Server Express via pyodbc (SSMS 22)
  - postgres://... URL       -> PostgreSQL (Supabase) via psycopg, used on Vercel

Queries are written once in SQL Server syntax; in PostgreSQL mode they are
translated on the fly by to_postgres_sql().
"""

import hashlib
import os
import re
import secrets

from datetime import datetime

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
IS_POSTGRES = DATABASE_URL.startswith(("postgres://", "postgresql://"))

# Local time zone used for GETDATE() when running on PostgreSQL (Supabase runs in UTC).
APP_TIMEZONE = os.environ.get("APP_TIMEZONE", "Asia/Manila").strip()
if not re.fullmatch(r"[A-Za-z0-9_/+\-]+", APP_TIMEZONE):
    APP_TIMEZONE = "Asia/Manila"

if IS_POSTGRES:
    import psycopg
    IntegrityError = psycopg.IntegrityError
else:
    import pyodbc
    IntegrityError = pyodbc.IntegrityError

# Connection string for Microsoft SQL Server Express
DB_CONFIG = {
    "server": r"localhost\SQLEXPRESS",
    "database": "FixFlowDB",
    "driver": "{ODBC Driver 18 for SQL Server}",
    "trusted_connection": "yes",
    "trust_server_certificate": "yes"
}

# ------------------------------------------------------------------------------
# PostgreSQL compatibility layer
# ------------------------------------------------------------------------------

_OUTPUT_INSERTED_RE = re.compile(r"\s*OUTPUT\s+INSERTED\.(\w+)", re.IGNORECASE)
_CONVERT_DATETIME_RE = re.compile(r"CONVERT\(\s*VARCHAR\(16\)\s*,\s*([\w.]+)\s*,\s*120\s*\)", re.IGNORECASE)
_GETDATE_RE = re.compile(r"\bGETDATE\(\)", re.IGNORECASE)
_ISNULL_RE = re.compile(r"\bISNULL\(", re.IGNORECASE)

def to_postgres_sql(sql, has_params=True):
    """Translate the SQL Server dialect used in this file into PostgreSQL."""
    returning = None
    match = _OUTPUT_INSERTED_RE.search(sql)
    if match:
        returning = match.group(1)
        sql = sql[:match.start()] + sql[match.end():]

    sql = _CONVERT_DATETIME_RE.sub(r"TO_CHAR(\1, 'YYYY-MM-DD HH24:MI')", sql)
    sql = _GETDATE_RE.sub(f"(NOW() AT TIME ZONE '{APP_TIMEZONE}')", sql)
    sql = _ISNULL_RE.sub("COALESCE(", sql)
    if has_params:
        sql = sql.replace("%", "%%").replace("?", "%s")

    if returning:
        sql = sql.rstrip().rstrip(";") + f" RETURNING {returning}"
    return sql

class _PgCursor:
    """Wraps a psycopg cursor so pyodbc-style code (? params, T-SQL) runs unchanged."""

    def __init__(self, cursor):
        self._cursor = cursor

    def execute(self, sql, params=None):
        params = tuple(params) if params else None
        self._cursor.execute(to_postgres_sql(sql, params is not None), params)
        return self

    def executemany(self, sql, seq_of_params):
        self._cursor.executemany(to_postgres_sql(sql), [tuple(p) for p in seq_of_params])
        return self

    @property
    def description(self):
        if self._cursor.description is None:
            return None
        return [(col.name,) for col in self._cursor.description]

    def __getattr__(self, name):
        return getattr(self._cursor, name)

class _PgConnection:
    def __init__(self, conn):
        self._conn = conn

    def cursor(self):
        return _PgCursor(self._conn.cursor())

    def __getattr__(self, name):
        return getattr(self._conn, name)

def get_connection():
    """Establish and return an active connection to FixFlowDB (SQL Server or PostgreSQL)."""
    if IS_POSTGRES:
        # prepare_threshold=None keeps it compatible with Supabase's transaction pooler.
        return _PgConnection(psycopg.connect(DATABASE_URL, prepare_threshold=None, connect_timeout=10))

    conn_str = (
        f"DRIVER={DB_CONFIG['driver']};"
        f"SERVER={DB_CONFIG['server']};"
        f"DATABASE={DB_CONFIG['database']};"
        f"Trusted_Connection={DB_CONFIG['trusted_connection']};"
        f"TrustServerCertificate={DB_CONFIG['trust_server_certificate']};"
    )
    return pyodbc.connect(conn_str)

def row_to_dict(cursor, row):
    """Convert pyodbc.Row to a standard Python dictionary."""
    if not row:
        return None
    columns = [column[0] for column in cursor.description]
    return dict(zip(columns, row))

def rows_to_dicts(cursor, rows):
    """Convert a list of pyodbc.Row to standard Python dictionaries."""
    if not rows:
        return []
    columns = [column[0] for column in cursor.description]
    return [dict(zip(columns, row)) for row in rows]

def hash_password(password):
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 120000).hex()
    return f"{salt}${digest}"

def verify_password(password, stored):
    if not stored or "$" not in str(stored):
        return False
    salt, digest = str(stored).split("$", 1)
    check = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 120000).hex()
    return secrets.compare_digest(check, digest)

def floor_sort_key(name):
    """Natural floor sorting: Ground Floor -> Mezzanine -> 2nd -> 3rd -> ... -> 12th."""
    lower = str(name or "").lower().strip()
    if 'ground' in lower or 'g/f' in lower:
        return (0, 0)
    if 'mezzanine' in lower or 'mezz' in lower:
        return (1, 0)
    import re
    match = re.search(r'\d+', lower)
    if match:
        return (2, int(match.group()))
    return (3, lower)

def apply_schema_updates(cur):
    """Bring an existing FixFlowDB in line with the current schema and location rules."""
    # Column migrations for older SQL Server databases.
    # The PostgreSQL schema (database/schema_postgres.sql) already has these columns.
    if not IS_POSTGRES:
        cur.execute("SELECT COL_LENGTH('USERS', 'employment_type')")
        if cur.fetchone()[0] is None:
            cur.execute("ALTER TABLE USERS ADD employment_type VARCHAR(20) NULL")

        cur.execute("""
            SELECT IS_NULLABLE FROM INFORMATION_SCHEMA.COLUMNS
            WHERE TABLE_NAME = 'REQUEST' AND COLUMN_NAME = 'priority'
        """)
        priority_col = cur.fetchone()
        if priority_col and priority_col[0] == "YES":
            cur.execute("UPDATE REQUEST SET priority = 'Medium' WHERE priority IS NULL OR LTRIM(RTRIM(priority)) = ''")
            cur.execute("ALTER TABLE REQUEST ALTER COLUMN priority VARCHAR(10) NOT NULL")

    cur.execute("SELECT role_id FROM ROLE WHERE role_name = 'Faculty'")
    faculty = cur.fetchone()
    cur.execute("SELECT role_id FROM ROLE WHERE role_name = 'Student'")
    student = cur.fetchone()
    if student and faculty:
        cur.execute("UPDATE USERS SET role_id = ? WHERE role_id = ?", (faculty[0], student[0]))
        cur.execute("DELETE FROM ROLE WHERE role_id = ?", (student[0],))

    demo_passwords = {
        "rsantos@uc.edu.ph": "Admin123",
        "amercado@uc.edu.ph": "Faculty123",
        "mfernandez@uc.edu.ph": "Staff123",
        "dgomez@uc.edu.ph": "Staff123",
    }
    for email, password in demo_passwords.items():
        cur.execute("SELECT password_hash FROM USERS WHERE email = ?", (email,))
        row = cur.fetchone()
        if row and "$" not in str(row[0]):
            cur.execute("UPDATE USERS SET password_hash = ? WHERE email = ?", (hash_password(password), email))

    # --- MAIN BUILDING FLOORS ---
    # Convert '1st Floor' in Main Building to 'Mezzanine'
    cur.execute("UPDATE FLOOR SET floor_name = 'Mezzanine' WHERE building = 'Main Building' AND floor_name = '1st Floor'")
    main_floors = (
        "Ground Floor", "Mezzanine", "2nd Floor", "3rd Floor",
        "4th Floor", "5th Floor", "6th Floor", "7th Floor"
    )
    for floor_name in main_floors:
        cur.execute("SELECT 1 FROM FLOOR WHERE building = 'Main Building' AND floor_name = ?", (floor_name,))
        if not cur.fetchone():
            cur.execute("INSERT INTO FLOOR (building, floor_name) VALUES ('Main Building', ?)", (floor_name,))

    # --- ENGINEERING BUILDING FLOORS ---
    # Ensure Ground Floor exists for Engineering Building
    cur.execute("SELECT floor_id FROM FLOOR WHERE building = 'Engineering Building' AND floor_name = 'Ground Floor'")
    row_eng_gf = cur.fetchone()
    if not row_eng_gf:
        cur.execute("INSERT INTO FLOOR (building, floor_name) VALUES ('Engineering Building', 'Ground Floor')")
        cur.execute("SELECT floor_id FROM FLOOR WHERE building = 'Engineering Building' AND floor_name = 'Ground Floor'")
        row_eng_gf = cur.fetchone()
    eng_gf_id = row_eng_gf[0]

    # Convert '2nd Floor' in Engineering Building to 'Mezzanine' (no 2nd floor, just mezzanine)
    cur.execute("UPDATE FLOOR SET floor_name = 'Mezzanine' WHERE building = 'Engineering Building' AND floor_name = '2nd Floor'")

    # If '1st Floor' exists for Engineering Building, re-point any locations to Ground Floor and remove '1st Floor'
    cur.execute("SELECT floor_id FROM FLOOR WHERE building = 'Engineering Building' AND floor_name = '1st Floor'")
    row_eng_1f = cur.fetchone()
    if row_eng_1f:
        cur.execute("UPDATE LOCATION SET floor_id = ? WHERE floor_id = ?", (eng_gf_id, row_eng_1f[0]))
        cur.execute("DELETE FROM FLOOR WHERE floor_id = ?", (row_eng_1f[0],))

    # Ensure Engineering Building floors Ground Floor, Mezzanine, 3rd to 12th floor exist
    eng_floors = (
        "Ground Floor", "Mezzanine", "3rd Floor", "4th Floor", "5th Floor",
        "6th Floor", "7th Floor", "8th Floor", "9th Floor", "10th Floor",
        "11th Floor", "12th Floor"
    )
    for floor_name in eng_floors:
        cur.execute("SELECT 1 FROM FLOOR WHERE building = 'Engineering Building' AND floor_name = ?", (floor_name,))
        if not cur.fetchone():
            cur.execute("INSERT INTO FLOOR (building, floor_name) VALUES ('Engineering Building', ?)", (floor_name,))

def get_role_id(cur, role_name):
    cur.execute("SELECT role_id FROM ROLE WHERE role_name = ?", (role_name,))
    row = cur.fetchone()
    if not row:
        raise ValueError(f"Role '{role_name}' is not configured.")
    return row[0]

# ==============================================================================
# SEED INITIAL DATA IF TABLES ARE EMPTY
# ==============================================================================

def init_db_seed():
    """Seeds lookup tables and initial records into SSMS if empty."""
    conn = get_connection()
    cur = conn.cursor()
    try:
        # Check if DEPARTMENT is empty
        cur.execute("SELECT COUNT(*) FROM DEPARTMENT")
        if cur.fetchone()[0] == 0:
            print("[SEED] Seeding DEPARTMENT table...")
            departments = [
                ("College of Allied Engineering", "CAE Department at UC Main"),
                ("College of Arts and Sciences", "CAS Department at UC Main"),
                ("College of Business and Accountancy", "CBA Department at UC Main"),
                ("College of Computer Studies", "CCS Department at UC Main"),
                ("College of Criminal Justice", "CCJ Department at UC Main"),
                ("College of Customs and Administration", "CCA Department at UC Main"),
                ("College of Engineering", "COE Department at UC Main"),
                ("College of Hospitality Management", "CHM Department at UC Main"),
                ("College of Nursing", "CON Department at UC Main"),
                ("College of Social Work", "CSW Department at UC Main"),
                ("College of Teacher Education", "CTE Department at UC Main"),
                ("Facilities & Physical Plant Office", "Maintenance and Campus Operations"),
                ("General Services Office", "Custodial and Campus Services"),
            ]
            cur.executemany("INSERT INTO DEPARTMENT (department_name, department_desc) VALUES (?, ?)", departments)

        # Check if ROLE is empty
        cur.execute("SELECT COUNT(*) FROM ROLE")
        if cur.fetchone()[0] == 0:
            print("[SEED] Seeding ROLE table...")
            roles = [("Admin",), ("Staff",), ("Faculty",)]
            cur.executemany("INSERT INTO ROLE (role_name) VALUES (?)", roles)

        # Check if CATEGORIES is empty
        cur.execute("SELECT COUNT(*) FROM CATEGORIES")
        if cur.fetchone()[0] == 0:
            print("[SEED] Seeding CATEGORIES table...")
            categories = [
                ("Air Conditioning / HVAC", "Aircon repair, maintenance, cleaning, and temperature control"),
                ("Electrical", "Lighting, power outlets, circuit breakers, wiring issues"),
                ("Plumbing & Restroom", "Water leaks, clogged pipes, broken faucets, CR fixtures"),
                ("Carpentry & Furniture", "Broken desks, chairs, doors, locks, whiteboards, windows"),
                ("IT & AV Equipment", "Projectors, sound system, lab computers, network cabling"),
                ("General Facilities", "Wall paint, floor damage, ceiling leaks, physical hazards"),
            ]
            cur.executemany("INSERT INTO CATEGORIES (category_name, description) VALUES (?, ?)", categories)

        # Check if STATUS is empty
        cur.execute("SELECT COUNT(*) FROM STATUS")
        if cur.fetchone()[0] == 0:
            print("[SEED] Seeding STATUS table...")
            statuses = [
                ("Pending", "Request submitted and awaiting review/assignment"),
                ("Assigned", "Assigned to a maintenance technician"),
                ("In Progress", "Technician is actively working on the repair"),
                ("Completed", "Repair has been verified and resolved"),
                ("Cancelled", "Request was cancelled or marked as duplicate"),
            ]
            cur.executemany("INSERT INTO STATUS (status_name, description) VALUES (?, ?)", statuses)

        # Check if FLOOR is empty
        cur.execute("SELECT COUNT(*) FROM FLOOR")
        if cur.fetchone()[0] == 0:
            print("[SEED] Seeding FLOOR table...")
            floors = [
                ("Main Building", "Ground Floor"),
                ("Main Building", "Mezzanine"),
                ("Main Building", "2nd Floor"),
                ("Main Building", "3rd Floor"),
                ("Main Building", "4th Floor"),
                ("Main Building", "5th Floor"),
                ("Main Building", "6th Floor"),
                ("Main Building", "7th Floor"),
                ("Engineering Building", "Ground Floor"),
                ("Engineering Building", "Mezzanine"),
                ("Engineering Building", "3rd Floor"),
                ("Engineering Building", "4th Floor"),
                ("Engineering Building", "5th Floor"),
                ("Engineering Building", "6th Floor"),
                ("Engineering Building", "7th Floor"),
                ("Engineering Building", "8th Floor"),
                ("Engineering Building", "9th Floor"),
                ("Engineering Building", "10th Floor"),
                ("Engineering Building", "11th Floor"),
                ("Engineering Building", "12th Floor"),
            ]
            cur.executemany("INSERT INTO FLOOR (building, floor_name) VALUES (?, ?)", floors)

        # Check if LOCATION is empty
        cur.execute("SELECT COUNT(*) FROM LOCATION")
        if cur.fetchone()[0] == 0:
            print("[SEED] Seeding LOCATION table...")
            locations = [
                ("Main Building", "Room 101", 1),
                ("Main Building", "Faculty Room G/F", 1),
                ("Main Building", "Room 205 (Lecture)", 2),
                ("Main Building", "Room 208", 2),
                ("Main Building", "CCS Computer Lab 1", 3),
                ("Main Building", "CCS Computer Lab 2", 3),
                ("Main Building", "Male Comfort Room 3F", 3),
                ("Main Building", "Room 401", 4),
                ("Main Building", "Audio Visual Hall", 4),
                ("Engineering Building", "Circuits Lab 1F", 6),
                ("Engineering Building", "Drawing Room 2F", 7),
            ]
            cur.executemany("INSERT INTO LOCATION (building, room, floor_id) VALUES (?, ?, ?)", locations)

        # Check if USERS is empty
        cur.execute("SELECT COUNT(*) FROM USERS")
        if cur.fetchone()[0] == 0:
            print("[SEED] Seeding USERS table...")
            users = [
                ("Engr. Roberto", "Santos", "EMP-0012", "rsantos@uc.edu.ph", "hash_admin", "09171112233", 4, 1), # Admin
                ("Mark", "Fernandez", "TECH-104", "mfernandez@uc.edu.ph", "hash_staff1", "09185556677", 4, 2), # Electrician Staff
                ("Danilo", "Gomez", "TECH-109", "dgomez@uc.edu.ph", "hash_staff2", "09198889900", 4, 2), # HVAC Staff
                ("Althea", "Mercado", "22-0491-102", "amercado@uc.edu.ph", "hash_faculty", "09204445566", 1, 3), # Faculty
            ]
            cur.executemany(
                "INSERT INTO USERS (first_name, last_name, school_id_no, email, password_hash, contact_no, department_id, role_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                users
            )

        # Check if REQUEST is empty
        cur.execute("SELECT COUNT(*) FROM REQUEST")
        if cur.fetchone()[0] == 0:
            print("[SEED] Seeding sample REQUEST tickets...")
            sample_requests = [
                (4, 1, 5, 3, 1, datetime.now(), "Wall-mounted AC unit not blowing cold air", "The split-type aircon in front row only blows room temperature air.", "High"),
                (4, 2, 3, 1, 1, datetime.now(), "Fluorescent lighting flickering continuously", "Two fixtures keep blinking and buzzing during lectures.", "Medium"),
                (4, 3, 7, 1, 2, datetime.now(), "Severe faucet leak flooding floor", "Third faucet won't shut off completely; water spilling to hallway.", "Urgent"),
                (4, 4, 4, 4, 1, datetime.now(), "Broken wooden armchairs (5 units)", "Writing tablets detached from student chairs.", "Low"),
            ]
            cur.executemany(
                "INSERT INTO REQUEST (user_id, category_id, location_id, status_id, occurrence, request_date, description_label, description, priority) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                sample_requests
            )

        # Check if ASSIGNMENT is empty
        cur.execute("SELECT COUNT(*) FROM ASSIGNMENT")
        if cur.fetchone()[0] == 0:
            print("[SEED] Seeding sample ASSIGNMENT records...")
            sample_assignments = [
                (datetime.now(), datetime.now(), None, "Inspect capacitor and clean clogged coil.", 1, 3), # req 1 -> Danilo Gomez
                (datetime.now(), datetime.now(), datetime.now(), "Reinforced brackets and re-screwed tablets.", 4, 2), # req 4 -> Mark Fernandez
            ]
            cur.executemany(
                "INSERT INTO ASSIGNMENT (date_assigned, date_started, date_completed, remarks, request_id, staff_id) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                sample_assignments
            )

        apply_schema_updates(cur)
        conn.commit()
        print("[SUCCESS] FixFlowDB initial seed check complete.")
    except Exception as e:
        conn.rollback()
        print("[ERROR] Seed check error:", e)
    finally:
        cur.close()
        conn.close()

# ==============================================================================
# DATA QUERY FUNCTIONS (1-to-1 WITH FixFlowDB SCHEMA)
# ==============================================================================

def get_departments():
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT department_id, department_name, department_desc FROM DEPARTMENT ORDER BY department_id")
    res = rows_to_dicts(cur, cur.fetchall())
    conn.close()
    return res

def get_categories():
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT category_id, category_name, description FROM CATEGORIES ORDER BY category_id")
    res = rows_to_dicts(cur, cur.fetchall())
    conn.close()
    return res

def get_floors(building=None):
    conn = get_connection()
    cur = conn.cursor()
    try:
        if building:
            cur.execute("SELECT floor_id, building, floor_name FROM FLOOR WHERE building = ?", (building,))
        else:
            cur.execute("SELECT floor_id, building, floor_name FROM FLOOR")
        rows = rows_to_dicts(cur, cur.fetchall())
        rows.sort(key=lambda f: (f["building"], floor_sort_key(f["floor_name"])))
        return rows
    finally:
        cur.close()
        conn.close()

def get_buildings():
    conn = get_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT DISTINCT building FROM FLOOR ORDER BY building")
        return [row[0] for row in cur.fetchall()]
    finally:
        cur.close()
        conn.close()

def get_all_buildings_and_floors():
    """Returns a dict mapping building -> list of floor dicts in natural sorted order."""
    floors = get_floors()
    mapping = {}
    for f in floors:
        b = f["building"]
        if b not in mapping:
            mapping[b] = []
        mapping[b].append({
            "floor_id": f["floor_id"],
            "floor_name": f["floor_name"]
        })
    return mapping

def get_floor_id(building, floor_name):
    conn = get_connection()
    cur = conn.cursor()
    try:
        cur.execute(
            "SELECT floor_id FROM FLOOR WHERE building = ? AND floor_name = ?",
            (building, floor_name)
        )
        row = cur.fetchone()
        return row[0] if row else None
    finally:
        cur.close()
        conn.close()

def get_locations(building=None, floor_id=None):
    conn = get_connection()
    cur = conn.cursor()
    try:
        query = "SELECT location_id, building, room, floor_id FROM LOCATION WHERE 1=1"
        params = []
        if building:
            query += " AND building = ?"
            params.append(building)
        if floor_id:
            query += " AND floor_id = ?"
            params.append(int(floor_id))
        query += " ORDER BY building, floor_id, room"
        cur.execute(query, params)
        res = rows_to_dicts(cur, cur.fetchall())
        return res
    finally:
        cur.close()
        conn.close()

def get_or_create_location(floor_id, room_no):
    """
    Finds or creates a LOCATION record for a room number (1-800) on a given floor.
    Ensures any room number from 1 to 800 links cleanly into FixFlowDB.
    """
    conn = get_connection()
    cur = conn.cursor()
    try:
        # Normalize room label (e.g. '304' -> 'Room 304')
        room_str = f"Room {room_no}" if not str(room_no).lower().startswith("room") else str(room_no)
        
        # Look up building from FLOOR table
        cur.execute("SELECT building FROM FLOOR WHERE floor_id = ?", (floor_id,))
        floor_row = cur.fetchone()
        building = floor_row[0] if floor_row else "Main Building"

        # Check if already exists in LOCATION table
        cur.execute("SELECT location_id FROM LOCATION WHERE floor_id = ? AND (room = ? OR room = ?)", 
                    (floor_id, room_str, str(room_no)))
        loc_row = cur.fetchone()
        if loc_row:
            return loc_row[0]

        # Insert new room into LOCATION table
        cur.execute(
            """
            INSERT INTO LOCATION (building, room, floor_id)
            OUTPUT INSERTED.location_id
            VALUES (?, ?, ?)
            """,
            (building, room_str, floor_id)
        )
        new_loc_id = cur.fetchone()[0]
        conn.commit()
        return new_loc_id
    finally:
        cur.close()
        conn.close()

def get_staff_users():
    conn = get_connection()
    cur = conn.cursor()
    query = """
        SELECT u.user_id, u.first_name, u.last_name, u.school_id_no, u.email, u.contact_no,
               u.department_id, d.department_name, u.role_id, r.role_name
        FROM USERS u
        JOIN DEPARTMENT d ON u.department_id = d.department_id
        JOIN ROLE r ON u.role_id = r.role_id
        WHERE r.role_name IN ('Staff', 'Admin')
        ORDER BY u.first_name
    """
    cur.execute(query)
    res = rows_to_dicts(cur, cur.fetchall())
    conn.close()
    return res

def get_all_requests(start_date=None, end_date=None):
    """Fetches repair requests with full joins, optionally filtered by request_date range."""
    conn = get_connection()
    cur = conn.cursor()
    try:
        query = """
            SELECT 
                r.request_id,
                CONVERT(VARCHAR(16), r.request_date, 120) AS request_date,
                r.description_label,
                r.description,
                r.priority,
                r.occurrence,
                r.image_url,
                s.status_id,
                s.status_name,
                c.category_id,
                c.category_name,
                l.location_id,
                l.room,
                l.building,
                f.floor_name,
                u.user_id,
                ISNULL(u.first_name, 'Anonymous') AS first_name,
                ISNULL(u.last_name, '') AS last_name,
                ISNULL(u.school_id_no, 'N/A') AS school_id_no,
                ISNULL(d.department_name, 'Unassigned') AS department_name,
                a.assignment_id,
                a.staff_id,
                CONCAT(staff.first_name, ' ', staff.last_name) AS staff_name,
                CONVERT(VARCHAR(16), a.date_assigned, 120) AS date_assigned,
                CONVERT(VARCHAR(16), a.date_started, 120) AS date_started,
                CONVERT(VARCHAR(16), a.date_completed, 120) AS date_completed,
                a.remarks
            FROM REQUEST r
            JOIN CATEGORIES c ON r.category_id = c.category_id
            JOIN LOCATION l ON r.location_id = l.location_id
            JOIN FLOOR f ON l.floor_id = f.floor_id
            JOIN STATUS s ON r.status_id = s.status_id
            LEFT JOIN USERS u ON r.user_id = u.user_id
            LEFT JOIN DEPARTMENT d ON u.department_id = d.department_id
            LEFT JOIN ASSIGNMENT a ON r.request_id = a.request_id
            LEFT JOIN USERS staff ON a.staff_id = staff.user_id
            WHERE 1=1
        """
        params = []
        if start_date:
            query += " AND CAST(r.request_date AS DATE) >= CAST(? AS DATE)"
            params.append(start_date)
        if end_date:
            query += " AND CAST(r.request_date AS DATE) <= CAST(? AS DATE)"
            params.append(end_date)
        query += " ORDER BY r.request_id DESC"
        cur.execute(query, params)
        return rows_to_dicts(cur, cur.fetchall())
    finally:
        cur.close()
        conn.close()

def get_request_by_id(query_str):
    """Finds a single request by Request ID or School ID number."""
    conn = get_connection()
    cur = conn.cursor()
    clean_id = query_str.replace("REQ-", "").replace("req-", "").strip()

    base_query = """
        SELECT 
            r.request_id,
            CONVERT(VARCHAR(16), r.request_date, 120) AS request_date,
            r.description_label,
            r.description,
            r.priority,
            r.occurrence,
            r.image_url,
            s.status_id,
            s.status_name,
            c.category_id,
            c.category_name,
            l.location_id,
            l.room,
            l.building,
            f.floor_id,
            f.floor_name,
            u.user_id,
            u.first_name,
            u.last_name,
            u.school_id_no,
            u.email,
            u.contact_no,
            u.department_id,
            u.employment_type,
            d.department_name,
            a.assignment_id,
            a.staff_id,
            CONCAT(staff.first_name, ' ', staff.last_name) AS staff_name,
            CONVERT(VARCHAR(16), a.date_assigned, 120) AS date_assigned,
            CONVERT(VARCHAR(16), a.date_started, 120) AS date_started,
            CONVERT(VARCHAR(16), a.date_completed, 120) AS date_completed,
            a.remarks
        FROM REQUEST r
        JOIN CATEGORIES c ON r.category_id = c.category_id
        JOIN LOCATION l ON r.location_id = l.location_id
        JOIN FLOOR f ON l.floor_id = f.floor_id
        JOIN STATUS s ON r.status_id = s.status_id
        LEFT JOIN USERS u ON r.user_id = u.user_id
        LEFT JOIN DEPARTMENT d ON u.department_id = d.department_id
        LEFT JOIN ASSIGNMENT a ON r.request_id = a.request_id
        LEFT JOIN USERS staff ON a.staff_id = staff.user_id
    """

    if clean_id.isdigit():
        cur.execute(base_query + " WHERE r.request_id = ?", (int(clean_id),))
        row = cur.fetchone()
        if row:
            res = row_to_dict(cur, row)
            conn.close()
            return res

    # Otherwise query by school_id_no
    cur.execute(base_query + " WHERE u.school_id_no = ? ORDER BY r.request_id DESC", (query_str.strip(),))
    row = cur.fetchone()
    res = row_to_dict(cur, row) if row else None
    conn.close()
    return res

def get_requests_by_query(query_str, owner_user_id=None):
    """
    Returns matching tickets: one by request_id, or all tickets for a school ID.
    When owner_user_id is given (non-admin users), only that user's own tickets are returned.
    """
    conn = get_connection()
    cur = conn.cursor()
    clean_id = query_str.replace("REQ-", "").replace("req-", "").strip()
    owner_filter = ""
    owner_params = ()
    if owner_user_id is not None:
        owner_filter = " AND r.user_id = ?"
        owner_params = (int(owner_user_id),)

    base_query = """
        SELECT 
            r.request_id,
            CONVERT(VARCHAR(16), r.request_date, 120) AS request_date,
            r.description_label,
            r.description,
            r.priority,
            r.occurrence,
            r.image_url,
            s.status_id,
            s.status_name,
            c.category_id,
            c.category_name,
            l.location_id,
            l.room,
            l.building,
            f.floor_id,
            f.floor_name,
            u.user_id,
            u.first_name,
            u.last_name,
            u.school_id_no,
            u.email,
            u.contact_no,
            u.department_id,
            u.employment_type,
            d.department_name,
            a.assignment_id,
            a.staff_id,
            CONCAT(staff.first_name, ' ', staff.last_name) AS staff_name,
            CONVERT(VARCHAR(16), a.date_assigned, 120) AS date_assigned,
            CONVERT(VARCHAR(16), a.date_started, 120) AS date_started,
            CONVERT(VARCHAR(16), a.date_completed, 120) AS date_completed,
            a.remarks
        FROM REQUEST r
        JOIN CATEGORIES c ON r.category_id = c.category_id
        JOIN LOCATION l ON r.location_id = l.location_id
        JOIN FLOOR f ON l.floor_id = f.floor_id
        JOIN STATUS s ON r.status_id = s.status_id
        LEFT JOIN USERS u ON r.user_id = u.user_id
        LEFT JOIN DEPARTMENT d ON u.department_id = d.department_id
        LEFT JOIN ASSIGNMENT a ON r.request_id = a.request_id
        LEFT JOIN USERS staff ON a.staff_id = staff.user_id
    """

    try:
        if clean_id.isdigit():
            cur.execute(base_query + " WHERE r.request_id = ?" + owner_filter, (int(clean_id),) + owner_params)
            rows = cur.fetchall()
            if rows:
                return rows_to_dicts(cur, rows)

        cur.execute(
            base_query + " WHERE u.school_id_no = ?" + owner_filter + " ORDER BY r.request_id DESC",
            (query_str.strip(),) + owner_params
        )
        return rows_to_dicts(cur, cur.fetchall())
    finally:
        cur.close()
        conn.close()

def get_requests_for_user(user_id):
    """Returns every ticket filed by one user, newest first (powers 'My Tickets')."""
    conn = get_connection()
    cur = conn.cursor()
    try:
        cur.execute(
            """
            SELECT
                r.request_id,
                CONVERT(VARCHAR(16), r.request_date, 120) AS request_date,
                r.description_label,
                r.description,
                r.priority,
                r.occurrence,
                r.image_url,
                s.status_id,
                s.status_name,
                c.category_id,
                c.category_name,
                l.location_id,
                l.room,
                l.building,
                f.floor_id,
                f.floor_name,
                u.user_id,
                u.first_name,
                u.last_name,
                u.school_id_no,
                u.email,
                u.contact_no,
                u.department_id,
                u.employment_type,
                d.department_name,
                a.assignment_id,
                a.staff_id,
                CONCAT(staff.first_name, ' ', staff.last_name) AS staff_name,
                CONVERT(VARCHAR(16), a.date_assigned, 120) AS date_assigned,
                CONVERT(VARCHAR(16), a.date_started, 120) AS date_started,
                CONVERT(VARCHAR(16), a.date_completed, 120) AS date_completed,
                a.remarks
            FROM REQUEST r
            JOIN CATEGORIES c ON r.category_id = c.category_id
            JOIN LOCATION l ON r.location_id = l.location_id
            JOIN FLOOR f ON l.floor_id = f.floor_id
            JOIN STATUS s ON r.status_id = s.status_id
            LEFT JOIN USERS u ON r.user_id = u.user_id
            LEFT JOIN DEPARTMENT d ON u.department_id = d.department_id
            LEFT JOIN ASSIGNMENT a ON r.request_id = a.request_id
            LEFT JOIN USERS staff ON a.staff_id = staff.user_id
            WHERE r.user_id = ?
            ORDER BY r.request_id DESC
            """,
            (int(user_id),)
        )
        return rows_to_dicts(cur, cur.fetchall())
    finally:
        cur.close()
        conn.close()

def get_request_owner(request_id):
    """Returns the user_id that filed a ticket, or None if the ticket does not exist / has no owner."""
    conn = get_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT user_id FROM REQUEST WHERE request_id = ?", (int(request_id),))
        row = cur.fetchone()
        return row[0] if row else None
    finally:
        cur.close()
        conn.close()

def update_pending_request(request_id, reporter_info, request_info):
    """
    Updates a requester's ticket only while STATUS is Pending.
    Returns (updated_row, error_message).
    """
    conn = get_connection()
    cur = conn.cursor()
    try:
        cur.execute(
            """
            SELECT r.user_id, s.status_name
            FROM REQUEST r
            JOIN STATUS s ON r.status_id = s.status_id
            WHERE r.request_id = ?
            """,
            (request_id,)
        )
        status_row = cur.fetchone()
        if not status_row:
            return None, "Ticket not found."

        user_id, status_name = status_row
        if status_name != "Pending":
            return None, "This ticket can no longer be edited. Editing is only allowed while status is Pending."

        cur.execute(
            """
            UPDATE REQUEST
            SET category_id = ?, location_id = ?, description_label = ?, description = ?, priority = ?, image_url = ?
            WHERE request_id = ?
              AND status_id = (SELECT status_id FROM STATUS WHERE status_name = 'Pending')
            """,
            (
                int(request_info.get("category_id")),
                int(request_info.get("location_id")),
                request_info.get("description_label"),
                request_info.get("description"),
                request_info.get("priority", "Medium"),
                request_info.get("image_url"),
                request_id,
            )
        )
        if cur.rowcount == 0:
            conn.rollback()
            return None, "This ticket can no longer be edited. Editing is only allowed while status is Pending."

        if user_id and reporter_info:
            cur.execute(
                """
                UPDATE USERS
                SET first_name = ?, last_name = ?, email = ?, contact_no = ?, department_id = ?, employment_type = ?
                WHERE user_id = ?
                  AND role_id = (SELECT role_id FROM ROLE WHERE role_name = 'Faculty')
                """,
                (
                    reporter_info.get("first_name", "").strip(),
                    reporter_info.get("last_name", "").strip(),
                    reporter_info.get("email", "").strip(),
                    reporter_info.get("contact_no", "").strip(),
                    int(reporter_info.get("department_id", 1)),
                    reporter_info.get("employment_type") or None,
                    int(user_id),
                )
            )

        conn.commit()
        return get_request_by_id(str(request_id)), None
    except Exception as e:
        conn.rollback()
        raise e
    finally:
        cur.close()
        conn.close()

def create_request(reporter_info, request_info):
    """
    Inserts reporter into USERS (if not yet registered)
    and logs a new record into REQUEST.
    """
    conn = get_connection()
    cur = conn.cursor()
    try:
        school_id_no = reporter_info.get("school_id_no", "").strip()
        first_name = reporter_info.get("first_name", "").strip()
        last_name = reporter_info.get("last_name", "").strip()
        email = reporter_info.get("email", "").strip()
        contact_no = reporter_info.get("contact_no", "").strip()
        department_id = int(reporter_info.get("department_id", 1))
        employment_type = reporter_info.get("employment_type") or None

        # A logged-in Faculty files tickets under their own account; their profile is
        # managed in Account Management, so the ticket form never overwrites it.
        owner_user_id = reporter_info.get("owner_user_id")
        if owner_user_id:
            user_id = int(owner_user_id)
        else:
            user_id = None

        # Admin filing on behalf of someone: reuse an existing reporter by school ID or email (email is UNIQUE in USERS)
        if not user_id and school_id_no:
            cur.execute("SELECT user_id FROM USERS WHERE school_id_no = ?", (school_id_no,))
            user_row = cur.fetchone()
            if user_row:
                user_id = user_row[0]

        if not user_id and email:
            cur.execute("SELECT user_id FROM USERS WHERE LOWER(email) = LOWER(?)", (email,))
            user_row = cur.fetchone()
            if user_row:
                user_id = user_row[0]

        if owner_user_id:
            pass  # own account: leave the profile untouched
        elif user_id:
            # Only refresh details of Faculty reporters, never Admin or Staff accounts.
            cur.execute(
                """
                UPDATE USERS
                SET first_name = ?, last_name = ?, contact_no = ?, department_id = ?, employment_type = ?,
                    school_id_no = CASE WHEN ? <> '' THEN ? ELSE school_id_no END,
                    email = CASE WHEN ? <> '' THEN ? ELSE email END
                WHERE user_id = ?
                  AND role_id = (SELECT role_id FROM ROLE WHERE role_name = 'Faculty')
                  AND NOT EXISTS (
                      SELECT 1 FROM USERS
                      WHERE user_id <> ?
                        AND ? <> ''
                        AND LOWER(email) = LOWER(?)
                  )
                """,
                (
                    first_name, last_name, contact_no, department_id, employment_type,
                    school_id_no, school_id_no,
                    email, email,
                    user_id,
                    user_id, email, email,
                )
            )
        else:
            cur.execute(
                """
                INSERT INTO USERS (first_name, last_name, school_id_no, email, password_hash, contact_no, department_id, role_id, employment_type)
                OUTPUT INSERTED.user_id
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (first_name, last_name, school_id_no, email, hash_password(secrets.token_hex(16)), contact_no, department_id, get_role_id(cur, "Faculty"), employment_type)
            )
            user_id = cur.fetchone()[0]

        # Insert REQUEST
        cur.execute(
            """
            INSERT INTO REQUEST (user_id, category_id, location_id, status_id, occurrence, request_date, description_label, description, priority, image_url)
            OUTPUT INSERTED.request_id
            VALUES (?, ?, ?, 1, 1, GETDATE(), ?, ?, ?, ?)
            """,
            (
                user_id,
                int(request_info.get("category_id")),
                int(request_info.get("location_id")),
                request_info.get("description_label"),
                request_info.get("description"),
                request_info.get("priority", "Medium"),
                request_info.get("image_url")
            )
        )
        new_request_id = cur.fetchone()[0]
        conn.commit()
        return new_request_id
    except IntegrityError as e:
        conn.rollback()
        err = str(e)
        if "UQ__USERS" in err or "duplicate key" in err.lower():
            raise ValueError(
                "This School ID or email is already on file. Submit using the same School ID and email as your previous request."
            ) from e
        raise e
    except Exception as e:
        conn.rollback()
        raise e
    finally:
        cur.close()
        conn.close()

def assign_staff(request_id, staff_id, remarks):
    """Assigns staff in ASSIGNMENT and sets REQUEST status to 'Assigned' (status_id = 2)."""
    conn = get_connection()
    cur = conn.cursor()
    try:
        # Update Request Status to Assigned (2)
        cur.execute("UPDATE REQUEST SET status_id = 2 WHERE request_id = ?", (request_id,))

        # Check if an assignment record already exists
        cur.execute("SELECT assignment_id FROM ASSIGNMENT WHERE request_id = ?", (request_id,))
        existing = cur.fetchone()

        if existing:
            cur.execute(
                """
                UPDATE ASSIGNMENT 
                SET staff_id = ?, remarks = ?, date_assigned = GETDATE()
                WHERE request_id = ?
                """,
                (staff_id, remarks, request_id)
            )
        else:
            cur.execute(
                """
                INSERT INTO ASSIGNMENT (date_assigned, remarks, request_id, staff_id)
                VALUES (GETDATE(), ?, ?, ?)
                """,
                (remarks, request_id, staff_id)
            )

        conn.commit()
    except Exception as e:
        conn.rollback()
        raise e
    finally:
        cur.close()
        conn.close()

def update_job_status(assignment_id, request_id, action, remarks=None):
    """Updates work order progress: 'start' (In Progress = 3) or 'complete' (Completed = 4)."""
    conn = get_connection()
    cur = conn.cursor()
    try:
        if action == "start":
            cur.execute("UPDATE REQUEST SET status_id = 3 WHERE request_id = ?", (request_id,))
            cur.execute("UPDATE ASSIGNMENT SET date_started = GETDATE() WHERE assignment_id = ?", (assignment_id,))
        elif action == "complete":
            cur.execute("UPDATE REQUEST SET status_id = 4 WHERE request_id = ?", (request_id,))
            if remarks:
                cur.execute(
                    """
                    UPDATE ASSIGNMENT 
                    SET date_completed = GETDATE(), 
                        remarks = CONCAT(ISNULL(remarks, ''), ' | Resolution: ', CAST(? AS VARCHAR(255)))
                    WHERE assignment_id = ?
                    """,
                    (remarks, assignment_id)
                )
            else:
                cur.execute("UPDATE ASSIGNMENT SET date_completed = GETDATE() WHERE assignment_id = ?", (assignment_id,))

        conn.commit()
    except Exception as e:
        conn.rollback()
        raise e
    finally:
        cur.close()
        conn.close()

def get_staff_jobs(staff_id):
    """Fetches all work orders assigned to a specific technician."""
    conn = get_connection()
    cur = conn.cursor()
    query = """
        SELECT 
            r.request_id,
            CONVERT(VARCHAR(16), r.request_date, 120) AS request_date,
            r.description_label,
            r.description,
            r.priority,
            r.image_url,
            s.status_name,
            c.category_name,
            l.room,
            l.building,
            f.floor_name,
            a.assignment_id,
            a.staff_id,
            CONVERT(VARCHAR(16), a.date_assigned, 120) AS date_assigned,
            CONVERT(VARCHAR(16), a.date_started, 120) AS date_started,
            CONVERT(VARCHAR(16), a.date_completed, 120) AS date_completed,
            a.remarks
        FROM ASSIGNMENT a
        JOIN REQUEST r ON a.request_id = r.request_id
        JOIN STATUS s ON r.status_id = s.status_id
        JOIN CATEGORIES c ON r.category_id = c.category_id
        JOIN LOCATION l ON r.location_id = l.location_id
        JOIN FLOOR f ON l.floor_id = f.floor_id
        WHERE a.staff_id = ?
        ORDER BY a.assignment_id DESC
    """
    cur.execute(query, (staff_id,))
    res = rows_to_dicts(cur, cur.fetchall())
    conn.close()
    return res

def _user_session(row):
    return {
        "user_id": row["user_id"],
        "first_name": row["first_name"],
        "last_name": row["last_name"],
        "email": row["email"],
        "school_id_no": row["school_id_no"],
        "contact_no": row["contact_no"] or "",
        "department_id": row["department_id"],
        "employment_type": row["employment_type"] or "",
        "role_name": row["role_name"],
    }

def authenticate_user(email, password):
    conn = get_connection()
    cur = conn.cursor()
    try:
        cur.execute(
            """
            SELECT u.user_id, u.first_name, u.last_name, u.school_id_no, u.email, u.password_hash,
                   u.contact_no, u.department_id, u.employment_type, r.role_name
            FROM USERS u
            JOIN ROLE r ON u.role_id = r.role_id
            WHERE LOWER(u.email) = LOWER(?)
            """,
            (email.strip(),)
        )
        row = row_to_dict(cur, cur.fetchone())
        if not row or row["role_name"] not in ("Faculty", "Admin"):
            return None
        if not verify_password(password, row["password_hash"]):
            return None
        return _user_session(row)
    finally:
        cur.close()
        conn.close()

def create_account(account):
    """Creates a Faculty or Admin login. Returns the session user or an error string."""
    role_name = account.get("role_name")
    if role_name not in ("Faculty", "Admin"):
        return None, "Choose a Faculty or Admin account."

    email = account.get("email", "").strip()
    school_id_no = account.get("school_id_no", "").strip()
    password = account.get("password", "")
    if not email or not school_id_no or len(password) < 6:
        return None, "ID Number, email, and a password of at least 6 characters are required."

    conn = get_connection()
    cur = conn.cursor()
    try:
        cur.execute(
            "SELECT user_id FROM USERS WHERE LOWER(email) = LOWER(?) OR school_id_no = ?",
            (email, school_id_no)
        )
        if cur.fetchone():
            return None, "An account with this email or ID Number already exists. Log in instead."

        cur.execute(
            """
            INSERT INTO USERS (first_name, last_name, school_id_no, email, password_hash, contact_no, department_id, role_id, employment_type)
            OUTPUT INSERTED.user_id
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                account.get("first_name", "").strip(),
                account.get("last_name", "").strip(),
                school_id_no,
                email,
                hash_password(password),
                account.get("contact_no", "").strip(),
                int(account.get("department_id", 1)),
                get_role_id(cur, role_name),
                account.get("employment_type") or None,
            )
        )
        conn.commit()
        return authenticate_user(email, password), None
    except Exception as e:
        conn.rollback()
        raise e
    finally:
        cur.close()
        conn.close()

# ==============================================================================
# DATA MANAGEMENT FUNCTIONS
# ==============================================================================

def add_building(building_name, floor_names=None):
    """Adds a new building and optional initial floors into FLOOR table."""
    building_name = building_name.strip()
    if not building_name:
        raise ValueError("Building name is required.")
    
    if not floor_names:
        floor_names = ["Ground Floor", "Mezzanine", "2nd Floor", "3rd Floor"]
    elif isinstance(floor_names, str):
        floor_names = [f.strip() for f in floor_names.split(",") if f.strip()]
    
    conn = get_connection()
    cur = conn.cursor()
    try:
        added_count = 0
        for fn in floor_names:
            fn = fn.strip()
            if not fn:
                continue
            cur.execute("SELECT 1 FROM FLOOR WHERE building = ? AND floor_name = ?", (building_name, fn))
            if not cur.fetchone():
                cur.execute("INSERT INTO FLOOR (building, floor_name) VALUES (?, ?)", (building_name, fn))
                added_count += 1
        conn.commit()
        return True, f"Building '{building_name}' added with {added_count} floor(s)."
    finally:
        cur.close()
        conn.close()

def add_floor(building_name, floor_name):
    """Adds a single floor to an existing building."""
    building_name = building_name.strip()
    floor_name = floor_name.strip()
    if not building_name or not floor_name:
        raise ValueError("Both building name and floor name are required.")
    
    conn = get_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT floor_id FROM FLOOR WHERE building = ? AND floor_name = ?", (building_name, floor_name))
        row = cur.fetchone()
        if row:
            return False, f"Floor '{floor_name}' already exists for {building_name}."
        
        cur.execute("INSERT INTO FLOOR (building, floor_name) VALUES (?, ?)", (building_name, floor_name))
        conn.commit()
        return True, f"Floor '{floor_name}' successfully added to {building_name}."
    finally:
        cur.close()
        conn.close()

def delete_floor(floor_id):
    """Deletes a floor if no locations or requests reference it."""
    conn = get_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT COUNT(*) FROM LOCATION WHERE floor_id = ?", (floor_id,))
        count = cur.fetchone()[0]
        if count > 0:
            return False, f"Cannot delete floor: {count} location(s) are assigned to it. Remove or reassign them first."
        
        cur.execute("DELETE FROM FLOOR WHERE floor_id = ?", (floor_id,))
        conn.commit()
        return True, "Floor deleted successfully."
    finally:
        cur.close()
        conn.close()

def add_location_record(building, floor_id, room):
    """Creates a predefined location in LOCATION table."""
    building = building.strip()
    room = room.strip()
    if not room:
        raise ValueError("Room name / number is required.")
    
    conn = get_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT building FROM FLOOR WHERE floor_id = ?", (floor_id,))
        floor_row = cur.fetchone()
        if not floor_row:
            return False, "Selected floor does not exist."
        b_name = floor_row[0]
        
        cur.execute("SELECT location_id FROM LOCATION WHERE floor_id = ? AND LOWER(room) = LOWER(?)", (floor_id, room))
        if cur.fetchone():
            return False, f"Location '{room}' already exists on this floor."
        
        cur.execute(
            """
            INSERT INTO LOCATION (building, room, floor_id)
            OUTPUT INSERTED.location_id
            VALUES (?, ?, ?)
            """,
            (b_name, room, floor_id)
        )
        new_loc_id = cur.fetchone()[0]
        conn.commit()
        return True, f"Location '{room}' created successfully."
    finally:
        cur.close()
        conn.close()

def delete_location_record(location_id):
    """Deletes a location if no repair tickets use it."""
    conn = get_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT COUNT(*) FROM REQUEST WHERE location_id = ?", (location_id,))
        req_count = cur.fetchone()[0]
        if req_count > 0:
            return False, f"Cannot delete location: {req_count} repair ticket(s) are linked to it."
        
        cur.execute("DELETE FROM LOCATION WHERE location_id = ?", (location_id,))
        conn.commit()
        return True, "Location deleted successfully."
    finally:
        cur.close()
        conn.close()

def get_locations_with_stats():
    """Returns all locations with building, floor_name, and request count."""
    conn = get_connection()
    cur = conn.cursor()
    try:
        query = """
            SELECT l.location_id, l.building, l.room, l.floor_id, f.floor_name,
                   COUNT(r.request_id) AS request_count
            FROM LOCATION l
            JOIN FLOOR f ON l.floor_id = f.floor_id
            LEFT JOIN REQUEST r ON l.location_id = r.location_id
            GROUP BY l.location_id, l.building, l.room, l.floor_id, f.floor_name
            ORDER BY l.building, l.room
        """
        cur.execute(query)
        rows = rows_to_dicts(cur, cur.fetchall())
        rows.sort(key=lambda x: (x["building"], floor_sort_key(x["floor_name"]), x["room"]))
        return rows
    finally:
        cur.close()
        conn.close()

# ==============================================================================
# ACCOUNT MANAGEMENT FUNCTIONS
# ==============================================================================

def get_roles():
    conn = get_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT role_id, role_name FROM ROLE ORDER BY role_id")
        return rows_to_dicts(cur, cur.fetchall())
    finally:
        cur.close()
        conn.close()

def get_all_users():
    """Returns all registered users with role, department, and activity statistics."""
    conn = get_connection()
    cur = conn.cursor()
    try:
        query = """
            SELECT u.user_id, u.first_name, u.last_name, u.school_id_no, u.email,
                   u.contact_no, u.employment_type,
                   CONVERT(VARCHAR(16), u.created_at, 120) AS created_at,
                   d.department_id, d.department_name,
                   r.role_id, r.role_name,
                   (SELECT COUNT(*) FROM REQUEST req WHERE req.user_id = u.user_id) AS tickets_filed,
                   (SELECT COUNT(*) FROM ASSIGNMENT asm WHERE asm.staff_id = u.user_id) AS jobs_assigned
            FROM USERS u
            JOIN DEPARTMENT d ON u.department_id = d.department_id
            JOIN ROLE r ON u.role_id = r.role_id
            ORDER BY u.user_id DESC
        """
        cur.execute(query)
        return rows_to_dicts(cur, cur.fetchall())
    finally:
        cur.close()
        conn.close()

def get_user_by_id(user_id):
    conn = get_connection()
    cur = conn.cursor()
    try:
        query = """
            SELECT u.user_id, u.first_name, u.last_name, u.school_id_no, u.email,
                   u.contact_no, u.employment_type,
                   CONVERT(VARCHAR(16), u.created_at, 120) AS created_at,
                   d.department_id, d.department_name,
                   r.role_id, r.role_name
            FROM USERS u
            JOIN DEPARTMENT d ON u.department_id = d.department_id
            JOIN ROLE r ON u.role_id = r.role_id
            WHERE u.user_id = ?
        """
        cur.execute(query, (user_id,))
        return row_to_dict(cur, cur.fetchone())
    finally:
        cur.close()
        conn.close()

def admin_create_user(account):
    """Admin-only account creation. Supports Faculty, Staff, and Admin."""
    role_name = account.get("role_name", "").strip().capitalize()
    if role_name not in ("Faculty", "Staff", "Admin"):
        return None, "Role must be Faculty, Staff, or Admin."
    
    first_name = account.get("first_name", "").strip()
    last_name = account.get("last_name", "").strip()
    school_id_no = account.get("school_id_no", "").strip()
    email = account.get("email", "").strip()
    password = account.get("password", "")
    contact_no = account.get("contact_no", "").strip()
    department_id = int(account.get("department_id", 1))
    employment_type = account.get("employment_type", "").strip() or None

    if not first_name or not last_name or not school_id_no or not email:
        return None, "First name, last name, School/Employee ID, and email are required."
    
    if len(password) < 6:
        return None, "Password must be at least 6 characters long."
    
    conn = get_connection()
    cur = conn.cursor()
    try:
        cur.execute(
            "SELECT user_id FROM USERS WHERE LOWER(email) = LOWER(?) OR school_id_no = ?",
            (email, school_id_no)
        )
        if cur.fetchone():
            return None, "An account with this email address or School/Employee ID already exists."
        
        role_id = get_role_id(cur, role_name)
        hashed = hash_password(password)

        cur.execute(
            """
            INSERT INTO USERS (first_name, last_name, school_id_no, email, password_hash, contact_no, department_id, role_id, employment_type)
            OUTPUT INSERTED.user_id
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (first_name, last_name, school_id_no, email, hashed, contact_no, department_id, role_id, employment_type)
        )
        new_id = cur.fetchone()[0]
        conn.commit()
        return get_user_by_id(new_id), None
    finally:
        cur.close()
        conn.close()

def admin_update_user(user_id, account):
    """Updates user information."""
    conn = get_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT user_id FROM USERS WHERE user_id = ?", (user_id,))
        if not cur.fetchone():
            return False, "User not found."
        
        email = account.get("email", "").strip()
        school_id_no = account.get("school_id_no", "").strip()
        
        cur.execute(
            "SELECT user_id FROM USERS WHERE (LOWER(email) = LOWER(?) OR school_id_no = ?) AND user_id != ?",
            (email, school_id_no, user_id)
        )
        if cur.fetchone():
            return False, "Another user already has that email or ID number."
        
        role_id = int(account.get("role_id"))
        department_id = int(account.get("department_id"))
        employment_type = account.get("employment_type") or None

        cur.execute(
            """
            UPDATE USERS
            SET first_name = ?, last_name = ?, school_id_no = ?, email = ?,
                contact_no = ?, department_id = ?, role_id = ?, employment_type = ?
            WHERE user_id = ?
            """,
            (
                account.get("first_name", "").strip(),
                account.get("last_name", "").strip(),
                school_id_no,
                email,
                account.get("contact_no", "").strip(),
                department_id,
                role_id,
                employment_type,
                user_id
            )
        )
        conn.commit()
        return True, "User updated successfully."
    finally:
        cur.close()
        conn.close()

def admin_reset_password(user_id, new_password):
    """Admin resets a user's password with PBKDF2 salted hash."""
    if len(new_password) < 6:
        return False, "New password must be at least 6 characters long."
    conn = get_connection()
    cur = conn.cursor()
    try:
        hashed = hash_password(new_password)
        cur.execute("UPDATE USERS SET password_hash = ? WHERE user_id = ?", (hashed, user_id))
        if cur.rowcount == 0:
            return False, "User not found."
        conn.commit()
        return True, "Password has been successfully reset."
    finally:
        cur.close()
        conn.close()

def admin_delete_user(user_id, current_admin_id):
    """Deletes a user account with safety checks."""
    if int(user_id) == int(current_admin_id):
        return False, "You cannot delete your own logged-in admin account."
    
    conn = get_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT COUNT(*) FROM REQUEST WHERE user_id = ?", (user_id,))
        if cur.fetchone()[0] > 0:
            return False, "Cannot delete user: this user has submitted repair requests. Change their role or password instead."
        
        cur.execute("SELECT COUNT(*) FROM ASSIGNMENT WHERE staff_id = ?", (user_id,))
        if cur.fetchone()[0] > 0:
            return False, "Cannot delete user: technician has assigned work order records."
        
        cur.execute("DELETE FROM USERS WHERE user_id = ?", (user_id,))
        conn.commit()
        return True, "User account successfully deleted."
    finally:
        cur.close()
        conn.close()
