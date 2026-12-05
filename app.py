"""
Repair Request and Tracking System for UC Main Facilities
Database: FixFlowDB on Microsoft SQL Server (SSMS 22)
Theme: University of Cebu Royal Blue & Clean White
"""

from functools import wraps
from flask import Flask, render_template, request, jsonify, send_from_directory, session, redirect, url_for, Response
import os
import env_loader  # noqa: F401  (loads .env before db reads DATABASE_URL)
import db
import report_service
import storage

app = Flask(__name__)
app.secret_key = os.environ.get("FIXFLOW_SECRET", "uc-main-fixflow-dev-key")
if os.environ.get("VERCEL") and app.secret_key == "uc-main-fixflow-dev-key":
    print("[WARN] FIXFLOW_SECRET is not set on Vercel; set it so login sessions are secure.")

# Photos are resized in the browser before upload; this cap stops oversized requests.
MAX_IMAGE_BYTES = 2 * 1024 * 1024
app.config["MAX_CONTENT_LENGTH"] = 4 * 1024 * 1024

# DEMO_MODE=1 is for the public portfolio site: visitors can try everything with the
# demo logins, but cannot delete data or lock the demo accounts.
DEMO_MODE = os.environ.get("DEMO_MODE", "").strip().lower() in ("1", "true", "yes", "on")
DEMO_ACCOUNT_EMAILS = {"rsantos@uc.edu.ph", "amercado@uc.edu.ph"}
DEMO_BLOCKED_MESSAGE = "Disabled in the public demo so the sample data stays intact."
DB_LABEL = "PostgreSQL (Supabase)" if getattr(db, "IS_POSTGRES", False) else "FixFlowDB on SSMS 22"

@app.context_processor
def inject_current_user():
    return {"current_user": session.get("user"), "demo_mode": DEMO_MODE, "db_label": DB_LABEL}

@app.errorhandler(413)
def request_too_large(_err):
    message = "That photo is too large. Please choose an image under 2 MB."
    if request.path.startswith("/api/"):
        return jsonify({"success": False, "message": message}), 413
    return message, 413

def _protect_demo_login(reporter_info):
    """In the public demo, the ticket form must not change a demo account's login email."""
    user = session.get("user") or {}
    if DEMO_MODE and str(user.get("email", "")).lower() in DEMO_ACCOUNT_EMAILS:
        reporter_info["email"] = ""

def blocked_in_demo(view):
    """Refuses the action when the app runs as the public demo."""
    @wraps(view)
    def wrapper(*args, **kwargs):
        if DEMO_MODE:
            return jsonify({"success": False, "message": DEMO_BLOCKED_MESSAGE}), 403
        return view(*args, **kwargs)
    return wrapper

def login_required(*allowed_roles):
    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            user = session.get("user")
            if not user:
                if request.path.startswith("/api/"):
                    return jsonify({"success": False, "message": "Please log in."}), 401
                return redirect(url_for("login"))
            if allowed_roles and user.get("role_name") not in allowed_roles:
                if request.path.startswith("/api/"):
                    return jsonify({"success": False, "message": "You do not have access to this action."}), 403
                role = user.get("role_name")
                if role == "Admin":
                    return redirect(url_for("admin_dashboard"))
                elif role == "Staff":
                    return redirect(url_for("staff_dashboard"))
                return redirect(url_for("index"))
            return view(*args, **kwargs)
        return wrapper
    return decorator

# Ensure seed data is present in SSMS on startup
try:
    db.init_db_seed()
except Exception as e:
    print("[WARN] Database init check:", e)

@app.route('/uc-logo.png')
def serve_root_logo():
    """Serves uc-logo.png directly if requested from root."""
    return send_from_directory(os.path.dirname(__file__), 'uc-logo.png')

# ==============================================================================
# FLASK WEB ROUTES
# ==============================================================================

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        user = db.authenticate_user(request.form.get('email', ''), request.form.get('password', ''))
        if not user:
            return render_template('login.html', error='Email or password is incorrect, or this account cannot log in.',
                                   email=request.form.get('email', '').strip())
        session['user'] = user
        if user['role_name'] == 'Admin':
            return redirect(url_for('admin_dashboard'))
        return redirect(url_for('index'))
    if session.get('user'):
        role = session['user'].get('role_name')
        if role == 'Admin':
            return redirect(url_for('admin_dashboard'))
        return redirect(url_for('index'))
    return render_template('login.html')

@app.route('/register', defaults={'role_name': 'faculty'}, methods=['GET', 'POST'])
@app.route('/register/<role_name>', methods=['GET', 'POST'])
def register(role_name):
    """
    Public registration is disabled.
    Accounts are created exclusively by Administrators in Account Management.
    """
    user = session.get('user')
    if user and user.get('role_name') == 'Admin':
        return redirect(url_for('account_management'))
    return render_template('login.html', error='Public registration is closed. Accounts are provisioned and managed exclusively by Facilities Administration in Account Management.')

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

@app.route('/')
@login_required('Faculty', 'Admin')
def index():
    """Campus User Portal - Submit Repair Request & Track Status"""
    requests_list = db.get_all_requests()
    pending_count = sum(1 for r in requests_list if r["status_name"] == "Pending")
    completed_count = sum(1 for r in requests_list if r["status_name"] == "Completed")
    buildings_and_floors = db.get_all_buildings_and_floors()
    buildings = sorted(buildings_and_floors.keys())
    floors = db.get_floors()

    return render_template(
        'index.html',
        active_page='portal',
        departments=db.get_departments(),
        categories=db.get_categories(),
        floors=floors,
        buildings=buildings,
        buildings_and_floors=buildings_and_floors,
        locations=db.get_locations(),
        requests=requests_list,
        pending_count=pending_count,
        completed_count=completed_count
    )

@app.route('/admin')
@login_required('Admin')
def admin_dashboard():
    """Facilities Admin & Dispatch Dashboard"""
    requests_list = db.get_all_requests()
    staff_users = db.get_staff_users()

    pending_count = sum(1 for r in requests_list if r["status_name"] == "Pending")
    in_progress_count = sum(1 for r in requests_list if r["status_name"] == "In Progress")
    completed_count = sum(1 for r in requests_list if r["status_name"] == "Completed")

    return render_template(
        'admin_dashboard.html',
        active_page='admin',
        requests=requests_list,
        categories=db.get_categories(),
        staff_users=staff_users,
        pending_count=pending_count,
        in_progress_count=in_progress_count,
        completed_count=completed_count
    )

@app.route('/staff-dashboard')
@login_required('Admin')
def staff_dashboard():
    """Technician / Maintenance Staff View (Managed by Admin)"""
    staff_users = db.get_staff_users()
    default_staff_id = staff_users[0]["user_id"] if staff_users else 2
    staff_id_param = request.args.get('staff_id', default=default_staff_id, type=int)
    assigned_jobs = db.get_staff_jobs(staff_id_param)

    return render_template(
        'staff_dashboard.html',
        active_page='staff',
        assigned_jobs=assigned_jobs,
        staff_users=staff_users,
        current_staff_id=staff_id_param
    )

@app.route('/admin/data-management')
@login_required('Admin')
def data_management():
    """Facilities Data Management Panel: Buildings, Floors, and Predefined Locations"""
    buildings_and_floors = db.get_all_buildings_and_floors()
    buildings = sorted(buildings_and_floors.keys())
    locations = db.get_locations_with_stats()
    categories = db.get_categories()

    return render_template(
        'data_management.html',
        active_page='data_management',
        buildings=buildings,
        buildings_and_floors=buildings_and_floors,
        locations=locations,
        categories=categories
    )

@app.route('/admin/account-management')
@login_required('Admin')
def account_management():
    """Facilities Account Management Panel: User provisioning & credentials administration"""
    users = db.get_all_users()
    roles = db.get_roles()
    departments = db.get_departments()

    faculty_count = sum(1 for u in users if u.get("role_name") == "Faculty")
    staff_count = sum(1 for u in users if u.get("role_name") == "Staff")
    admin_count = sum(1 for u in users if u.get("role_name") == "Admin")

    return render_template(
        'account_management.html',
        active_page='account_management',
        users=users,
        roles=roles,
        departments=departments,
        faculty_count=faculty_count,
        staff_count=staff_count,
        admin_count=admin_count
    )


def _get_report_payload_from_request():
    """Shared helper to build filtered report payload from URL query parameters."""
    start_date = request.args.get('start_date', '').strip() or None
    end_date = request.args.get('end_date', '').strip() or None
    search = request.args.get('search', '').strip()
    status = request.args.get('status', '').strip()
    category = request.args.get('category', '').strip()
    priority = request.args.get('priority', '').strip()

    raw_requests = db.get_all_requests(start_date=start_date, end_date=end_date)
    return report_service.build_report_payload(
        raw_requests,
        start_date=start_date,
        end_date=end_date,
        search=search,
        status=status,
        category=category,
        priority=priority,
        all_total=len(raw_requests),
    )


@app.route('/admin/reports')
@login_required('Admin')
def reports_dashboard():
    """Facilities Reports Panel: Detailed, Summary, and Statistical Dashboard reports."""
    payload = _get_report_payload_from_request()
    return render_template(
        'reports.html',
        active_page='reports',
        payload=payload,
        categories=db.get_categories(),
        presets=report_service.default_date_presets(),
        initial_tab=request.args.get('tab', 'detailed')
    )


@app.route('/api/admin/reports/data', methods=['GET'])
@login_required('Admin')
def api_reports_data():
    """Returns live JSON report payload for Detailed, Summary, and Dashboard views."""
    try:
        payload = _get_report_payload_from_request()
        return jsonify({"success": True, "payload": payload})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500


def _report_export_filename(report_type, ext, payload):
    rtype = report_type if report_type in ('detailed', 'summary', 'dashboard') else 'detailed'
    f_start = payload["filters"].get("start_date") or "all"
    f_end = payload["filters"].get("end_date") or "present"
    return f"fixflow_{rtype}_report_{f_start}_to_{f_end}.{ext}"


@app.route('/admin/reports/export/csv', methods=['GET'])
@login_required('Admin')
def export_reports_csv():
    """Downloads filtered Detailed, Summary, or Dashboard report as CSV."""
    report_type = request.args.get('type', 'detailed').strip().lower()
    payload = _get_report_payload_from_request()
    csv_bytes = report_service.generate_report_csv(report_type, payload)
    filename = _report_export_filename(report_type, 'csv', payload)
    return Response(
        csv_bytes,
        mimetype='text/csv; charset=utf-8',
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


@app.route('/admin/reports/export/pdf', methods=['GET'])
@login_required('Admin')
def export_reports_pdf():
    """Downloads filtered Detailed, Summary, or Dashboard report as PDF."""
    report_type = request.args.get('type', 'detailed').strip().lower()
    payload = _get_report_payload_from_request()
    pdf_bytes = report_service.generate_report_pdf(report_type, payload)
    filename = _report_export_filename(report_type, 'pdf', payload)
    return Response(
        pdf_bytes,
        mimetype='application/pdf',
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )

# ==============================================================================
# REST API ENDPOINTS (CONNECTED DIRECTLY TO SQL SERVER FixFlowDB)
# ==============================================================================

@app.route('/api/submit-request', methods=['POST'])
@login_required('Faculty', 'Admin')
def api_submit_request():
    """Submits a new repair request directly into SQL Server FixFlowDB."""
    data = request.get_json() or {}
    logged_in = session.get("user") or {}

    reporter_info = {
        "first_name": data.get("first_name", "").strip(),
        "last_name": data.get("last_name", "").strip(),
        "school_id_no": data.get("school_id_no", "").strip(),
        "email": data.get("email", "").strip(),
        "contact_no": data.get("contact_no", "").strip(),
        "department_id": data.get("department_id", 1),
        "employment_type": data.get("employment_type", "").strip(),
        # Faculty always file under their own account; Admins may file on behalf of someone.
        "owner_user_id": None if logged_in.get("role_name") == "Admin" else logged_in.get("user_id")
    }
    _protect_demo_login(reporter_info)

    location_id = resolve_location_id(data)
    image_url = save_issue_image(data.get("image_data"), location_id)

    request_info = {
        "location_id": location_id,
        "category_id": data.get("category_id"),
        "description_label": data.get("description_label", "").strip(),
        "description": data.get("description", "").strip(),
        "priority": data.get("priority", "Medium"),
        "image_url": image_url
    }

    if not request_info["description_label"] or not request_info["description"]:
        return jsonify({"success": False, "message": "Problem label and detailed description are required."}), 400

    try:
        new_request_id = db.create_request(reporter_info, request_info)
        return jsonify({
            "success": True,
            "request_id": new_request_id,
            "message": "Repair request successfully recorded in FixFlowDB."
        })
    except ValueError as e:
        return jsonify({"success": False, "message": str(e)}), 400
    except Exception as e:
        return jsonify({"success": False, "message": f"Database error: {str(e)}"}), 500

def save_issue_image(image_data, location_id):
    """Saves a base64 data-URL image (static/uploads locally, Supabase Storage online) and returns its URL."""
    if not image_data or not str(image_data).startswith("data:image/"):
        return None

    import base64
    import time
    try:
        header, encoded = image_data.split(",", 1)
        if len(encoded) * 3 // 4 > MAX_IMAGE_BYTES:
            return None
        ext, content_type = "jpg", "image/jpeg"
        if "png" in header:
            ext, content_type = "png", "image/png"
        elif "webp" in header:
            ext, content_type = "webp", "image/webp"
        filename = f"issue_{int(time.time())}_{location_id or 1}.{ext}"
        return storage.save_bytes(filename, base64.b64decode(encoded), content_type)
    except Exception as img_err:
        print("[WARN] Image save failed:", img_err)
        return None


def resolve_location_id(data):
    location_id = data.get("location_id")
    room_no = data.get("room") or data.get("room_no")
    floor_id = data.get("floor_id")
    if not floor_id and data.get("building") and data.get("floor_name"):
        floor_id = db.get_floor_id(data.get("building"), data.get("floor_name"))

    if room_no and floor_id:
        try:
            return db.get_or_create_location(int(floor_id), str(room_no).strip())
        except Exception as loc_err:
            print("[WARN] Error resolving location:", loc_err)
            return 1
    return location_id or 1


def _ticket_owner_scope():
    """None for Admins (may see every ticket); otherwise the logged-in user's own user_id."""
    user = session.get("user") or {}
    return None if user.get("role_name") == "Admin" else user.get("user_id")


@app.route('/api/my-tickets', methods=['GET'])
@login_required('Faculty', 'Admin')
def api_my_tickets():
    """Lists every ticket the logged-in user filed, so nobody needs to remember a ticket number."""
    try:
        user = session.get("user") or {}
        return jsonify({"success": True, "requests": db.get_requests_for_user(user.get("user_id"))})
    except Exception as e:
        return jsonify({"success": False, "message": f"Query error: {str(e)}"}), 500


@app.route('/api/track/<query>', methods=['GET'])
@login_required('Faculty', 'Admin')
def api_track_request(query):
    """Queries FixFlowDB by request_id (e.g. 1) or school_id_no. Faculty only see their own tickets."""
    try:
        matches = db.get_requests_by_query(query, owner_user_id=_ticket_owner_scope())
        if not matches:
            return jsonify({"success": False, "message": f"No ticket of yours matches '{query}'. Use 'My Tickets' to see all your requests."}), 404

        return jsonify({
            "success": True,
            "request": matches[0],
            "requests": matches
        })
    except Exception as e:
        return jsonify({"success": False, "message": f"Query error: {str(e)}"}), 500

@app.route('/api/update-request', methods=['POST'])
@login_required('Faculty', 'Admin')
def api_update_request():
    """Lets a student/faculty edit a ticket only while it is still Pending."""
    data = request.get_json() or {}
    try:
        request_id = int(data.get("request_id"))
    except (TypeError, ValueError):
        return jsonify({"success": False, "message": "A valid request ID is required."}), 400

    owner_scope = _ticket_owner_scope()
    if owner_scope is not None and db.get_request_owner(request_id) != owner_scope:
        return jsonify({"success": False, "message": "You can only edit your own tickets."}), 403

    reporter_info = {
        "first_name": data.get("first_name", "").strip(),
        "last_name": data.get("last_name", "").strip(),
        "email": data.get("email", "").strip(),
        "contact_no": data.get("contact_no", "").strip(),
        "department_id": data.get("department_id", 1),
        "employment_type": data.get("employment_type", "").strip()
    }

    location_id = resolve_location_id(data)
    image_url = data.get("existing_image_url")
    if data.get("remove_image"):
        image_url = None
    saved_image = save_issue_image(data.get("image_data"), location_id)
    if saved_image:
        image_url = saved_image

    request_info = {
        "location_id": location_id,
        "category_id": data.get("category_id"),
        "description_label": data.get("description_label", "").strip(),
        "description": data.get("description", "").strip(),
        "priority": data.get("priority", "Medium"),
        "image_url": image_url
    }

    if not request_info["description_label"] or not request_info["description"]:
        return jsonify({"success": False, "message": "Problem label and detailed description are required."}), 400

    try:
        _protect_demo_login(reporter_info)
        updated, error = db.update_pending_request(request_id, reporter_info, request_info)
        if error:
            status_code = 404 if error == "Ticket not found." else 403
            return jsonify({"success": False, "message": error}), status_code
        return jsonify({
            "success": True,
            "request": updated,
            "message": "Repair request updated successfully."
        })
    except Exception as e:
        return jsonify({"success": False, "message": f"Database error: {str(e)}"}), 500

# ==============================================================================
# DATA MANAGEMENT API ENDPOINTS
# ==============================================================================

@app.route('/api/locations-data', methods=['GET'])
def api_locations_data():
    """Returns current live buildings, floors, and locations from FixFlowDB."""
    try:
        b_and_f = db.get_all_buildings_and_floors()
        return jsonify({
            "success": True,
            "buildings": sorted(b_and_f.keys()),
            "buildings_and_floors": b_and_f,
            "locations": db.get_locations()
        })
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500

@app.route('/api/admin/buildings/add', methods=['POST'])
@login_required('Admin')
def api_add_building():
    data = request.get_json() or {}
    building_name = data.get("building_name", "").strip()
    floors = data.get("floors", "")
    if not building_name:
        return jsonify({"success": False, "message": "Building name is required."}), 400
    try:
        ok, msg = db.add_building(building_name, floors)
        return jsonify({"success": ok, "message": msg})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500

@app.route('/api/admin/floors/add', methods=['POST'])
@login_required('Admin')
def api_add_floor():
    data = request.get_json() or {}
    building_name = data.get("building_name", "").strip()
    floor_name = data.get("floor_name", "").strip()
    if not building_name or not floor_name:
        return jsonify({"success": False, "message": "Both building and floor name are required."}), 400
    try:
        ok, msg = db.add_floor(building_name, floor_name)
        return jsonify({"success": ok, "message": msg}), (200 if ok else 400)
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500

@app.route('/api/admin/floors/delete', methods=['POST'])
@login_required('Admin')
@blocked_in_demo
def api_delete_floor():
    data = request.get_json() or {}
    try:
        floor_id = int(data.get("floor_id"))
        ok, msg = db.delete_floor(floor_id)
        return jsonify({"success": ok, "message": msg}), (200 if ok else 400)
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500

@app.route('/api/admin/locations/add', methods=['POST'])
@login_required('Admin')
def api_add_location():
    data = request.get_json() or {}
    building = data.get("building", "").strip()
    floor_id = data.get("floor_id")
    room = data.get("room", "").strip()
    if not floor_id or not room:
        return jsonify({"success": False, "message": "Floor and room name are required."}), 400
    try:
        ok, msg = db.add_location_record(building, int(floor_id), room)
        return jsonify({"success": ok, "message": msg}), (200 if ok else 400)
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500

@app.route('/api/admin/locations/delete', methods=['POST'])
@login_required('Admin')
@blocked_in_demo
def api_delete_location():
    data = request.get_json() or {}
    try:
        location_id = int(data.get("location_id"))
        ok, msg = db.delete_location_record(location_id)
        return jsonify({"success": ok, "message": msg}), (200 if ok else 400)
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500

# ==============================================================================
# ACCOUNT MANAGEMENT API ENDPOINTS
# ==============================================================================

@app.route('/api/admin/users/create', methods=['POST'])
@login_required('Admin')
def api_admin_create_user():
    data = request.get_json() or {}
    try:
        new_user, err = db.admin_create_user(data)
        if err:
            return jsonify({"success": False, "message": err}), 400
        return jsonify({
            "success": True,
            "message": f"Account for {new_user['first_name']} {new_user['last_name']} created successfully.",
            "user": new_user
        })
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500

@app.route('/api/admin/users/update', methods=['POST'])
@login_required('Admin')
def api_admin_update_user():
    data = request.get_json() or {}
    try:
        user_id = int(data.get("user_id"))
        if DEMO_MODE:
            target = db.get_user_by_id(user_id) or {}
            if str(target.get("email", "")).lower() in DEMO_ACCOUNT_EMAILS:
                return jsonify({"success": False, "message": "The demo login accounts can't be edited in the public demo."}), 403
        ok, msg = db.admin_update_user(user_id, data)
        return jsonify({"success": ok, "message": msg}), (200 if ok else 400)
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500

@app.route('/api/admin/users/reset-password', methods=['POST'])
@login_required('Admin')
@blocked_in_demo
def api_admin_reset_password():
    data = request.get_json() or {}
    try:
        user_id = int(data.get("user_id"))
        new_password = str(data.get("new_password", ""))
        ok, msg = db.admin_reset_password(user_id, new_password)
        return jsonify({"success": ok, "message": msg}), (200 if ok else 400)
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500

@app.route('/api/admin/users/delete', methods=['POST'])
@login_required('Admin')
@blocked_in_demo
def api_admin_delete_user():
    data = request.get_json() or {}
    try:
        user_id = int(data.get("user_id"))
        current_admin = session.get("user") or {}
        ok, msg = db.admin_delete_user(user_id, current_admin.get("user_id"))
        return jsonify({"success": ok, "message": msg}), (200 if ok else 400)
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500

@app.route('/api/assign', methods=['POST'])
@login_required('Admin')
def api_assign_staff():
    """Updates ASSIGNMENT table and sets REQUEST status to 'Assigned' in SQL Server."""
    data = request.get_json() or {}
    try:
        request_id = int(data.get("request_id"))
        staff_id = int(data.get("staff_id"))
        remarks = data.get("remarks", "")

        db.assign_staff(request_id, staff_id, remarks)
        return jsonify({"success": True, "message": "Technician successfully assigned in FixFlowDB."})
    except Exception as e:
        return jsonify({"success": False, "message": f"Assignment error: {str(e)}"}), 500

@app.route('/api/update-job-status', methods=['POST'])
@login_required('Admin')
def api_update_job_status():
    """Updates work order progress in SQL Server FixFlowDB."""
    data = request.get_json() or {}
    try:
        assignment_id = int(data.get("assignment_id"))
        request_id = int(data.get("request_id"))
        action = data.get("action") # 'start' or 'complete'
        remarks = data.get("remarks", "")

        db.update_job_status(assignment_id, request_id, action, remarks)
        return jsonify({"success": True, "message": "Work order status updated in FixFlowDB."})
    except Exception as e:
        return jsonify({"success": False, "message": f"Update error: {str(e)}"}), 500

# ==============================================================================
# MAIN ENTRYPOINT
# ==============================================================================

if __name__ == '__main__':
    print("=" * 70)
    print("  Repair Request and Tracking System for UC Main Facilities")
    print("  Database: FixFlowDB (LIVE ON SSMS / SQLEXPRESS)")
    print("  Theme: UC Royal Blue & Clean White")
    print("  Server running at: http://127.0.0.1:5000")
    print("=" * 70)
    app.run(debug=True, port=5000)
