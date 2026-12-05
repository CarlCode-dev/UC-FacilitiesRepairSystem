# Repair Request and Tracking System for UC Main Facilities
**Database:** `FixFlowDB` (Microsoft SQL Server / SSMS 22)  
**Theme:** University of Cebu (UC) Royal Blue & Clean White  
**Stack:** Python (Flask) + Modern HTML5, Tailwind CSS, FontAwesome  

---

## 🏛️ Project Overview
This web-based system facilitates maintenance reporting and real-time repair tracking for facilities across the **University of Cebu (UC) Main Campus**. 

The system maps directly to the exact database schema:
* `DEPARTMENT` — Academic and administrative divisions (CCS, Engineering, Facilities Office).
* `ROLE` — User permissions (Admin, Staff, Faculty, Student).
* `CATEGORIES` — Aircon/HVAC, Electrical, Plumbing, Carpentry, IT/AV, General Facilities.
* `STATUS` — Pending, Assigned, In Progress, Completed, Cancelled.
* `FLOOR` & `LOCATION` — Building, floor level, and specific classroom/lab rooms.
* `USERS` — Campus reporters and physical plant maintenance technicians.
* `REQUEST` — Repair ticket information, urgency/priority, issue labels, and occurrence counters.
* `ASSIGNMENT` — Work order dispatching, assigned technician, timestamps, and resolution remarks.

---

## 🎨 Core Interfaces & 5 Primary Admin Panels

1. **User Authentication & Access Control**
   * **Login (`/login`)**: Role-based authentication (Faculty, Staff, Admin) with password verification against `USERS.password_hash`.
   * **Admin-Only Account Provisioning**: Public registration is disabled. User accounts are created and managed exclusively by Facilities Administration through the **Account Management** panel.
   * **Logout (`/logout`)**: Clears active session.

2. **Campus User Portal (`/`)**
   * Accessible by authenticated **Faculty** and **Admin**.
   * **Dynamic Building & Floor Selection**:
     * **Main Building**: Auto-reveals **Ground Floor**, **Mezzanine** (replaces 1st floor), and **2nd to 7th Floor**.
     * **Engineering Building**: Auto-reveals **Ground Floor**, **Mezzanine** (replaces 2nd floor, no 2nd floor), and **3rd to 12th Floor**.
     * **Custom Buildings**: Dynamically renders any newly added building and floor created in Data Management.
   * **Real-time Ticket Tracker**: Enter Request ID (e.g. `101`) to view a live 4-step progress timeline (*Submitted → Assigned → In Progress → Completed*).
   * **Edit Pending Tickets**: Requesters can modify ticket details, building, floor, room, and images while status is still Pending.

3. **Panel 1: Admin Dispatch (`/admin`)**
   * Operational KPI metrics (Total Requests, Pending Review, In Progress, Resolved).
   * Search and filter by Building, Room, Urgency, Category, and Status.
   * **Staff Assignment Modal**: Dispatch work orders directly to technicians (`ASSIGNMENT` table).

4. **Panel 2: Staff Work Orders (`/staff-dashboard`)**
   * Active work orders list for maintenance staff.
   * Action triggers: *"Start Repair Work"* (logs start time) and *"Mark as Completed"* (logs resolution remarks).

5. **Panel 3: Data Management (`/admin/data-management`)**
   * Dynamic building and floor configuration.
   * Predefined room and location registry.
   * Automatically updates FixFlowDB and dynamically syncs to the issue reporting and tracking selectors.

6. **Panel 4: Account Management (`/admin/account-management`)**
   * Comprehensive user provisioning for Faculty, Staff technicians, and Administrators.
   * PBKDF2-HMAC-SHA256 salted password hashing.
   * Edit profile details, reset user passwords, and manage access privileges.

7. **Panel 5: Reports & Analytics (`/admin/reports`)**
   * **Detailed Report**: Searchable and filterable log of campus repair tickets with location, requester, technician, and resolution duration.
   * **Summary Report**: Aggregated breakdowns by Day, Category, Building, Department, Status, Priority, and Technician Workload.
   * **Dashboard (Statistical)**: Executive KPI cards and interactive Chart.js analytics (12-month submission/completion trends, category distribution, status breakdown, and technician performance).
   * **Exports**: Downloadable **PDF** and **CSV** exports across Detailed, Summary, and Dashboard views with date-range filtering.

---

## 🚀 How to Run the System

1. Open your terminal in this project folder:
   ```powershell
   cd C:\Users\Jurelyn\OneDrive\Desktop\DBYSYS-PROJECT
   ```

2. Start the server:
   ```powershell
   python app.py
   ```
   *(Or double-click `run.bat`)*

3. Open your browser and navigate to:
   * **Login Portal:** [http://127.0.0.1:5000/login](http://127.0.0.1:5000/login)
   * **Campus Portal (Submit & Track):** [http://127.0.0.1:5000](http://127.0.0.1:5000)
   * **Admin Dispatch:** [http://127.0.0.1:5000/admin](http://127.0.0.1:5000/admin)
   * **Staff Work Orders:** [http://127.0.0.1:5000/staff-dashboard](http://127.0.0.1:5000/staff-dashboard)
   * **Data Management:** [http://127.0.0.1:5000/admin/data-management](http://127.0.0.1:5000/admin/data-management)
   * **Account Management:** [http://127.0.0.1:5000/admin/account-management](http://127.0.0.1:5000/admin/account-management)
   * **Reports & Analytics:** [http://127.0.0.1:5000/admin/reports](http://127.0.0.1:5000/admin/reports)
