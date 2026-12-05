"""
Report aggregation, CSV export, and PDF dispatch for FixFlow UC Main Facilities.
Supports Detailed, Summary, and Dashboard (Statistical) report modes.
"""

from collections import Counter, defaultdict
import csv
from datetime import date, datetime, timedelta
import io
import report_pdf


STATUS_ORDER = ["Pending", "Assigned", "In Progress", "Completed", "Cancelled"]
PRIORITY_ORDER = ["Urgent", "High", "Medium", "Low"]


def _parse_dt(val):
    if not val:
        return None
    s = str(val).strip()
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(s[:len(fmt) + 2 if fmt == "%Y-%m-%d %H:%M:%S" else len(s)], fmt)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(s[:19])
    except ValueError:
        return None


def _parse_date(val):
    if not val:
        return None
    try:
        return datetime.strptime(str(val).strip()[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _format_resolution(hours):
    if hours is None:
        return "-"
    if hours < 1.0:
        return f"{int(round(hours * 60))} mins"
    if hours < 24.0:
        return f"{hours:.1f} hrs"
    return f"{hours / 24.0:.1f} days"


def default_date_presets(today=None):
    """Return quick date-range presets relative to today."""
    today = today or date.today()
    this_month_start = today.replace(day=1)
    if today.month == 12:
        this_month_end = date(today.year, 12, 31)
    else:
        this_month_end = date(today.year, today.month + 1, 1) - timedelta(days=1)

    last_month_end = this_month_start - timedelta(days=1)
    last_month_start = last_month_end.replace(day=1)
    last_30_start = today - timedelta(days=29)

    return {
        "this_month_start": this_month_start.isoformat(),
        "this_month_end": this_month_end.isoformat(),
        "last_month_start": last_month_start.isoformat(),
        "last_month_end": last_month_end.isoformat(),
        "last_30_start": last_30_start.isoformat(),
        "today": today.isoformat(),
    }


def _enrich_and_filter_requests(raw_requests, start_date=None, end_date=None, search="", status="", category="", priority=""):
    start_d = _parse_date(start_date)
    end_d = _parse_date(end_date)
    search_q = (search or "").strip().lower()
    status_q = (status or "").strip()
    category_q = (category or "").strip()
    priority_q = (priority or "").strip()

    filtered = []
    for req in raw_requests or []:
        req_dt = _parse_dt(req.get("request_date"))
        req_day = req_dt.date() if req_dt else None

        if start_d and req_day and req_day < start_d:
            continue
        if end_d and req_day and req_day > end_d:
            continue
        if status_q and (req.get("status_name") or "") != status_q:
            continue
        if category_q and (req.get("category_name") or "") != category_q:
            continue
        if priority_q and (req.get("priority") or "") != priority_q:
            continue

        reporter_name = f"{req.get('first_name') or ''} {req.get('last_name') or ''}".strip() or "Anonymous"
        staff_display = (req.get("staff_name") or "").strip() or "Unassigned"

        if search_q:
            haystack = " ".join([
                f"req-{req.get('request_id', '')}",
                str(req.get("request_id", "")),
                str(req.get("building") or ""),
                str(req.get("floor_name") or ""),
                str(req.get("room") or ""),
                str(req.get("category_name") or ""),
                str(req.get("description_label") or ""),
                str(req.get("description") or ""),
                reporter_name,
                str(req.get("school_id_no") or ""),
                str(req.get("department_name") or ""),
                staff_display,
            ]).lower()
            if search_q not in haystack:
                continue

        comp_dt = _parse_dt(req.get("date_completed"))
        res_hours = None
        if req_dt and comp_dt and comp_dt >= req_dt:
            res_hours = round((comp_dt - req_dt).total_seconds() / 3600.0, 2)

        enriched = dict(req)
        enriched["reporter_name"] = reporter_name
        enriched["staff_display"] = staff_display
        enriched["resolution_hours"] = res_hours
        enriched["resolution_label"] = _format_resolution(res_hours)
        enriched["request_day"] = req_day.isoformat() if req_day else ""
        filtered.append(enriched)

    return filtered


def _breakdown_rows(counter_map, total, ordered_keys=None):
    rows = []
    if ordered_keys:
        keys = list(ordered_keys) + [k for k in sorted(counter_map.keys()) if k not in ordered_keys]
    else:
        keys = [k for k, _ in sorted(counter_map.items(), key=lambda kv: (-kv[1], str(kv[0])))]

    max_count = max(counter_map.values(), default=0) or 1
    for key in keys:
        count = counter_map.get(key, 0)
        if ordered_keys is None and count == 0:
            continue
        pct = (count / total * 100.0) if total else 0.0
        bar_pct = (count / max_count * 100.0) if count else 0.0
        rows.append({
            "label": key,
            "count": count,
            "pct": round(pct, 1),
            "bar_pct": round(bar_pct, 1),
        })
    return rows


def _last_12_months_series(requests_rows, anchor_date=None):
    anchor = _parse_date(anchor_date) or date.today()
    months = []
    y, m = anchor.year, anchor.month
    for _ in range(12):
        months.append((y, m))
        m -= 1
        if m == 0:
            m = 12
            y -= 1
    months.reverse()

    submitted_counts = Counter()
    completed_counts = Counter()
    for r in requests_rows:
        req_dt = _parse_dt(r.get("request_date"))
        if req_dt:
            submitted_counts[(req_dt.year, req_dt.month)] += 1
        comp_dt = _parse_dt(r.get("date_completed"))
        if comp_dt:
            completed_counts[(comp_dt.year, comp_dt.month)] += 1

    series = []
    for ym in months:
        label = date(ym[0], ym[1], 1).strftime("%b %y")
        series.append({
            "key": f"{ym[0]:04d}-{ym[1]:02d}",
            "label": label,
            "submitted": submitted_counts.get(ym, 0),
            "completed": completed_counts.get(ym, 0),
        })
    return series


def build_report_payload(raw_requests, start_date=None, end_date=None, search="", status="", category="", priority="", all_total=None):
    """Build unified data payload powering Detailed, Summary, Dashboard views and CSV/PDF exports."""
    filtered = _enrich_and_filter_requests(
        raw_requests,
        start_date=start_date,
        end_date=end_date,
        search=search,
        status=status,
        category=category,
        priority=priority,
    )

    total = len(filtered)
    completed_list = [r for r in filtered if r.get("status_name") == "Completed"]
    completed_count = len(completed_list)
    active_backlog = sum(1 for r in filtered if r.get("status_name") in ("Pending", "Assigned", "In Progress"))
    pending_count = sum(1 for r in filtered if r.get("status_name") == "Pending")
    urgent_count = sum(1 for r in filtered if r.get("priority") == "Urgent")
    recurring_count = sum(1 for r in filtered if int(r.get("occurrence") or 1) > 1)

    res_times = [r["resolution_hours"] for r in completed_list if r.get("resolution_hours") is not None]
    avg_res_hours = round(sum(res_times) / len(res_times), 2) if res_times else None

    completion_rate = round((completed_count / total * 100.0), 1) if total else 0.0

    # Counters for Summary
    day_counts = Counter()
    category_counts = Counter()
    status_counts = Counter()
    priority_counts = Counter()
    building_counts = Counter()
    department_counts = Counter()
    staff_stats = defaultdict(lambda: {"assigned_total": 0, "in_progress": 0, "completed": 0})

    for r in filtered:
        if r.get("request_day"):
            day_counts[r["request_day"]] += 1
        category_counts[r.get("category_name") or "Uncategorized"] += 1
        status_counts[r.get("status_name") or "Unknown"] += 1
        priority_counts[r.get("priority") or "Medium"] += 1
        building_counts[r.get("building") or "Unspecified"] += 1
        department_counts[r.get("department_name") or "Unspecified"] += 1

        staff_name = r.get("staff_display") or "Unassigned"
        if staff_name != "Unassigned":
            staff_stats[staff_name]["assigned_total"] += 1
            if r.get("status_name") == "In Progress":
                staff_stats[staff_name]["in_progress"] += 1
            elif r.get("status_name") == "Completed":
                staff_stats[staff_name]["completed"] += 1

    # By day sorted newest first
    max_day = max(day_counts.values(), default=0) or 1
    by_day = [
        {
            "label": day,
            "count": count,
            "pct": round((count / total * 100.0), 1) if total else 0.0,
            "bar_pct": round((count / max_day * 100.0), 1),
        }
        for day, count in sorted(day_counts.items(), key=lambda kv: kv[0], reverse=True)
    ]

    by_staff = []
    for name, st in sorted(staff_stats.items(), key=lambda kv: (-kv[1]["assigned_total"], kv[0])):
        assigned_t = st["assigned_total"]
        comp = st["completed"]
        by_staff.append({
            "staff_name": name,
            "assigned_total": assigned_t,
            "in_progress": st["in_progress"],
            "completed": comp,
            "completion_rate": round((comp / assigned_t * 100.0), 1) if assigned_t else 0.0,
        })

    if start_date and end_date:
        period_label = f"{start_date} to {end_date}"
    elif start_date:
        period_label = f"From {start_date}"
    elif end_date:
        period_label = f"Up to {end_date}"
    else:
        period_label = "All Dates"

    return {
        "period_label": period_label,
        "filters": {
            "start_date": start_date or "",
            "end_date": end_date or "",
            "search": search or "",
            "status": status or "",
            "category": category or "",
            "priority": priority or "",
        },
        "all_total": all_total if all_total is not None else len(raw_requests or []),
        "kpis": {
            "total_requests": total,
            "completed_count": completed_count,
            "completion_rate": completion_rate,
            "avg_resolution_hours": avg_res_hours,
            "avg_resolution_label": _format_resolution(avg_res_hours),
            "active_backlog": active_backlog,
            "pending_count": pending_count,
            "urgent_count": urgent_count,
            "recurring_count": recurring_count,
        },
        "requests": filtered,
        "summary": {
            "by_day": by_day,
            "by_category": _breakdown_rows(category_counts, total),
            "by_status": _breakdown_rows(status_counts, total, ordered_keys=STATUS_ORDER),
            "by_priority": _breakdown_rows(priority_counts, total, ordered_keys=PRIORITY_ORDER),
            "by_building": _breakdown_rows(building_counts, total),
            "by_department": _breakdown_rows(department_counts, total),
            "by_staff": by_staff,
        },
        "dashboard": {
            "monthly_series": _last_12_months_series(filtered, anchor_date=end_date or None),
        },
    }


def generate_report_csv(report_type, payload):
    """Generate UTF-8 BOM CSV bytes for detailed, summary, or dashboard reports."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    rtype = (report_type or "detailed").lower()
    kpis = payload["kpis"]
    summary = payload["summary"]

    if rtype == "detailed":
        writer.writerow([
            "Ticket ID", "Request Date", "Building", "Floor", "Room",
            "Category", "Issue Label", "Description", "Priority", "Status",
            "Occurrence", "Reporter", "School ID", "Department",
            "Assigned Staff", "Date Assigned", "Date Started", "Date Completed",
            "Resolution Time", "Remarks",
        ])
        for r in payload["requests"]:
            writer.writerow([
                f"REQ-{r.get('request_id', '')}",
                r.get("request_date") or "",
                r.get("building") or "",
                r.get("floor_name") or "",
                r.get("room") or "",
                r.get("category_name") or "",
                r.get("description_label") or "",
                r.get("description") or "",
                r.get("priority") or "",
                r.get("status_name") or "",
                r.get("occurrence") or 1,
                r.get("reporter_name") or "",
                r.get("school_id_no") or "",
                r.get("department_name") or "",
                r.get("staff_display") or "Unassigned",
                r.get("date_assigned") or "",
                r.get("date_started") or "",
                r.get("date_completed") or "",
                r.get("resolution_label") or "-",
                r.get("remarks") or "",
            ])
    elif rtype == "summary":
        writer.writerow(["FixFlow UC Main Facilities - Summary Report"])
        writer.writerow(["Period", payload["period_label"], "Total Requests", kpis["total_requests"], "Completion Rate", f"{kpis['completion_rate']}%"])
        writer.writerow([])

        for section_title, rows in [
            ("Requests by Category", summary["by_category"]),
            ("Requests by Status", summary["by_status"]),
            ("Requests by Priority", summary["by_priority"]),
            ("Requests by Building", summary["by_building"]),
            ("Requests by Department", summary["by_department"]),
            ("Requests by Day", summary["by_day"]),
        ]:
            writer.writerow([section_title, "Count", "Share (%)"])
            for row in rows:
                writer.writerow([row["label"], row["count"], f"{row['pct']}%"])
            writer.writerow([])

        writer.writerow(["Technician Workload", "Assigned", "In Progress", "Completed", "Completion Rate"])
        for st in summary["by_staff"]:
            writer.writerow([st["staff_name"], st["assigned_total"], st["in_progress"], st["completed"], f"{st['completion_rate']}%"])
    else:
        writer.writerow(["FixFlow UC Main Facilities - Statistical Dashboard Report"])
        writer.writerow(["Period", payload["period_label"]])
        writer.writerow([])
        writer.writerow(["KPI Metric", "Value"])
        writer.writerow(["Total Requests", kpis["total_requests"]])
        writer.writerow(["Completed Requests", kpis["completed_count"]])
        writer.writerow(["Completion Rate", f"{kpis['completion_rate']}%"])
        writer.writerow(["Average Resolution Time", kpis["avg_resolution_label"]])
        writer.writerow(["Active Backlog", kpis["active_backlog"]])
        writer.writerow(["Urgent Tickets", kpis["urgent_count"]])
        writer.writerow(["Recurring Issues (>1 occurrence)", kpis["recurring_count"]])
        writer.writerow([])

        writer.writerow(["Monthly Trend", "Submitted Requests", "Completed Repairs"])
        for m in payload["dashboard"]["monthly_series"]:
            writer.writerow([m["label"], m["submitted"], m["completed"]])
        writer.writerow([])

        writer.writerow(["Category Distribution", "Count", "Share (%)"])
        for row in summary["by_category"]:
            writer.writerow([row["label"], row["count"], f"{row['pct']}%"])
        writer.writerow([])

        writer.writerow(["Technician Performance", "Total Assigned", "Completed", "Resolution Rate"])
        for st in summary["by_staff"]:
            writer.writerow([st["staff_name"], st["assigned_total"], st["completed"], f"{st['completion_rate']}%"])

    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def generate_report_pdf(report_type, payload):
    """Dispatch to the appropriate PDF builder for detailed, summary, or dashboard reports."""
    rtype = (report_type or "detailed").lower()
    if rtype == "summary":
        return report_pdf.build_summary_pdf(payload)
    if rtype in ("dashboard", "statistical"):
        return report_pdf.build_dashboard_pdf(payload)
    return report_pdf.build_detailed_pdf(payload)
