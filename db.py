"""
Database Service Layer for FixFlowDB (SSMS 22 / SQL Server)
Project: Repair Request and Tracking System for UC Main Facilities
"""

import hashlib
import secrets

import pyodbc
from datetime import datetime

# Connection string for Microsoft SQL Server Express
DB_CONFIG = {
    "server": r"localhost\SQLEXPRESS",
    "database": "FixFlowDB",
    "driver": "{ODBC Driver 18 for SQL Server}",
    "trusted_connection": "yes",
    "trust_server_certificate": "yes"
}

def get_connection():
    """Establish and return an active pyodbc connection to FixFlowDB."""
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

def apply_schema_updates(cur):
    """Bring an existing FixFlowDB in line with the current schema."""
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
    }
    for email, password in demo_passwords.items():
        cur.execute("SELECT password_hash FROM USERS WHERE email = ?", (email,))
        row = cur.fetchone()
        if row and "$" not in str(row[0]):
            cur.execute("UPDATE USERS SET password_hash = ? WHERE email = ?", (hash_password(password), email))

    floor_names = (
        "Ground Floor", "1st Floor", "2nd Floor", "3rd Floor",
        "4th Floor", "5th Floor", "6th Floor", "7th Floor",
    )
    cur.execute("SELECT DISTINCT building FROM FLOOR")
    for (building,) in cur.fetchall():
        for floor_name in floor_names:
            cur.execute(
                "SELECT 1 FROM FLOOR WHERE building = ? AND floor_name = ?",
                (building, floor_name)
            )
            if not cur.fetchone():
                cur.execute(
                    "INSERT INTO FLOOR (building, floor_name) VALUES (?, ?)",
                    (building, floor_name)
                )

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
                ("Main Building", "2nd Floor"),
                ("Main Building", "3rd Floor"),
                ("Main Building", "4th Floor"),
                ("Main Building", "5th Floor"),
                ("Engineering Building", "1st Floor"),
                ("Engineering Building", "2nd Floor"),
                ("Main Building", "1st Floor"),
                ("Main Building", "6th Floor"),
                ("Main Building", "7th Floor"),
                ("Engineering Building", "3rd Floor"),
                ("Engineering Building", "4th Floor"),
                ("Engineering Building", "5th Floor"),
                ("Engineering Building", "6th Floor"),
                ("Engineering Building", "7th Floor"),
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

def get_floors():
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT floor_id, building, floor_name FROM FLOOR ORDER BY floor_id")
    res = rows_to_dicts(cur, cur.fetchall())
    conn.close()
    return res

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

def get_locations():
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT location_id, building, room, floor_id FROM LOCATION ORDER BY floor_id, room")
    res = rows_to_dicts(cur, cur.fetchall())
    conn.close()
    return res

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

def get_all_requests():
    """Fetches all repair requests with full joins to display on Admin & Public Portal."""
    conn = get_connection()
    cur = conn.cursor()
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
        ORDER BY r.request_id DESC
    """
    cur.execute(query)
    res = rows_to_dicts(cur, cur.fetchall())
    conn.close()
    return res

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

def get_requests_by_query(query_str):
    """Returns matching tickets: one by request_id, or all tickets for a school ID."""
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

    try:
        if clean_id.isdigit():
            cur.execute(base_query + " WHERE r.request_id = ?", (int(clean_id),))
            rows = cur.fetchall()
            if rows:
                return rows_to_dicts(cur, rows)

        cur.execute(base_query + " WHERE u.school_id_no = ? ORDER BY r.request_id DESC", (query_str.strip(),))
        return rows_to_dicts(cur, cur.fetchall())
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

        user_id = reporter_info.get("user_id")
        if user_id:
            user_id = int(user_id)

        # Reuse an existing reporter by school ID or email (email is UNIQUE in USERS)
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

        if user_id:
            cur.execute(
                """
                UPDATE USERS
                SET first_name = ?, last_name = ?, contact_no = ?, department_id = ?, employment_type = ?,
                    school_id_no = CASE WHEN ? <> '' THEN ? ELSE school_id_no END,
                    email = CASE WHEN ? <> '' THEN ? ELSE email END
                WHERE user_id = ?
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
    except pyodbc.IntegrityError as e:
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
                        remarks = CONCAT(ISNULL(remarks, ''), ' | Resolution: ', ?)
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
