"""
Repair Request and Tracking System for UC Main Facilities
Database: FixFlowDB on Microsoft SQL Server (SSMS 22)
Theme: University of Cebu Royal Blue & Clean White
"""

from functools import wraps
from flask import Flask, render_template, request, jsonify, send_from_directory, session, redirect, url_for
import os
import db

app = Flask(__name__)
app.secret_key = os.environ.get("FIXFLOW_SECRET", "uc-main-fixflow-dev-key")

@app.context_processor
def inject_current_user():
    return {"current_user": session.get("user")}

def login_required(role_name):
    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            user = session.get("user")
            if not user:
                if request.path.startswith("/api/"):
                    return jsonify({"success": False, "message": "Please log in."}), 401
                return redirect(url_for("login"))
            if user.get("role_name") != role_name:
                if request.path.startswith("/api/"):
                    return jsonify({"success": False, "message": "You do not have access to this action."}), 403
                if user.get("role_name") == "Admin":
                    return redirect(url_for("admin_dashboard"))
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
            return render_template('login.html', error='Email or password is incorrect, or this account cannot log in.')
        session['user'] = user
        if user['role_name'] == 'Admin':
            return redirect(url_for('admin_dashboard'))
        return redirect(url_for('index'))
    if session.get('user'):
        role = session['user'].get('role_name')
        return redirect(url_for('admin_dashboard' if role == 'Admin' else 'index'))
    return render_template('login.html')

@app.route('/register/<role_name>', methods=['GET', 'POST'])
def register(role_name):
    role_name = role_name.capitalize()
    if role_name not in ('Faculty', 'Admin'):
        return redirect(url_for('login'))
    error = None
    if request.method == 'POST':
        account = {
            "role_name": role_name,
            "first_name": request.form.get("first_name", ""),
            "last_name": request.form.get("last_name", ""),
            "school_id_no": request.form.get("school_id_no", ""),
            "email": request.form.get("email", ""),
            "password": request.form.get("password", ""),
            "contact_no": request.form.get("contact_no", ""),
            "department_id": request.form.get("department_id", 1),
            "employment_type": request.form.get("employment_type") if role_name == "Faculty" else None,
        }
        try:
            user, error = db.create_account(account)
        except Exception as e:
            user, error = None, f"Could not create the account: {e}"
        if user:
            session['user'] = user
            return redirect(url_for('admin_dashboard' if role_name == 'Admin' else 'index'))
    return render_template('register.html', role_name=role_name, departments=db.get_departments(), error=error)

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

@app.route('/')
@login_required('Faculty')
def index():
    """Campus User Portal - Submit Repair Request & Track Status"""
    requests_list = db.get_all_requests()
    pending_count = sum(1 for r in requests_list if r["status_name"] == "Pending")
    completed_count = sum(1 for r in requests_list if r["status_name"] == "Completed")
    floors = db.get_floors()
    buildings = sorted({f["building"] for f in floors})

    return render_template(
        'index.html',
        active_page='portal',
        departments=db.get_departments(),
        categories=db.get_categories(),
        floors=floors,
        buildings=buildings,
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
    """Technician / Maintenance Staff View"""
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

# ==============================================================================
# REST API ENDPOINTS (CONNECTED DIRECTLY TO SQL SERVER FixFlowDB)
# ==============================================================================

@app.route('/api/submit-request', methods=['POST'])
@login_required('Faculty')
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
        "user_id": logged_in.get("user_id")
    }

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
    """Saves a base64 data-URL image to static/uploads and returns its public path."""
    if not image_data or not str(image_data).startswith("data:image/"):
        return None

    import base64
    import time
    try:
        header, encoded = image_data.split(",", 1)
        ext = "jpg"
        if "png" in header:
            ext = "png"
        elif "webp" in header:
            ext = "webp"
        filename = f"issue_{int(time.time())}_{location_id or 1}.{ext}"
        upload_dir = os.path.join(os.path.dirname(__file__), "static", "uploads")
        os.makedirs(upload_dir, exist_ok=True)
        filepath = os.path.join(upload_dir, filename)
        with open(filepath, "wb") as f:
            f.write(base64.b64decode(encoded))
        return f"/static/uploads/{filename}"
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


@app.route('/api/track/<query>', methods=['GET'])
@login_required('Faculty')
def api_track_request(query):
    """Queries SQL Server FixFlowDB by request_id (e.g. 1) or school_id_no."""
    try:
        matches = db.get_requests_by_query(query)
        if not matches:
            return jsonify({"success": False, "message": f"No ticket found matching '{query}' in FixFlowDB."}), 404

        return jsonify({
            "success": True,
            "request": matches[0],
            "requests": matches
        })
    except Exception as e:
        return jsonify({"success": False, "message": f"Query error: {str(e)}"}), 500

@app.route('/api/update-request', methods=['POST'])
@login_required('Faculty')
def api_update_request():
    """Lets a student/faculty edit a ticket only while it is still Pending."""
    data = request.get_json() or {}
    try:
        request_id = int(data.get("request_id"))
    except (TypeError, ValueError):
        return jsonify({"success": False, "message": "A valid request ID is required."}), 400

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
