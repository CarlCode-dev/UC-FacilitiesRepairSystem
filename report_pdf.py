"""
Pure-Python PDF 1.4 generator for FixFlow UC Main Facilities reports.
Produces crisp, text-selectable vector PDFs with zero external dependencies.
"""

from datetime import datetime
import zlib


# Color palette (R, G, B in 0..1)
UC_BLUE = (0.000, 0.220, 0.510)       # #003882
UC_BLUE_DARK = (0.035, 0.137, 0.294)  # #09234b
UC_BLUE_LIGHT = (0.937, 0.965, 1.000) # #eff6ff
UC_GOLD = (0.961, 0.620, 0.043)       # #f59e0b
EMERALD = (0.020, 0.588, 0.412)       # #059669
EMERALD_BG = (0.925, 0.992, 0.961)
AMBER = (0.851, 0.467, 0.024)
AMBER_BG = (1.000, 0.984, 0.922)
ROSE = (0.882, 0.114, 0.282)
ROSE_BG = (1.000, 0.945, 0.949)
SLATE_900 = (0.059, 0.090, 0.165)
SLATE_600 = (0.278, 0.333, 0.412)
SLATE_400 = (0.580, 0.639, 0.722)
SLATE_200 = (0.886, 0.910, 0.941)
SLATE_50 = (0.973, 0.980, 0.988)
WHITE = (1.0, 1.0, 1.0)


def _sanitize_text(value):
    """Normalize text to WinAnsi-safe ASCII for built-in Type1 Helvetica fonts."""
    if value is None:
        return ""
    text = str(value)
    replacements = {
        "\u2022": "-",
        "\u2014": "-",
        "\u2013": "-",
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u20b1": "PHP ",
        "\u00a0": " ",
        "\r": " ",
        "\n": " ",
        "\t": " ",
    }
    for src, dst in replacements.items():
        text = text.replace(src, dst)
    cleaned = "".join(ch if 32 <= ord(ch) <= 126 else "?" for ch in text)
    return " ".join(cleaned.split())


def _escape_pdf_str(text):
    return _sanitize_text(text).replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _wrap_text(text, max_width_pt, font_size=8.5, bold=False):
    """Wrap text into lines that fit comfortably within max_width_pt."""
    clean = _sanitize_text(text)
    if not clean:
        return [""]
    avg_char = font_size * (0.56 if bold else 0.51)
    max_chars = max(4, int(max_width_pt / avg_char))

    words = clean.split(" ")
    lines = []
    current = ""
    for word in words:
        while len(word) > max_chars:
            if current:
                lines.append(current)
                current = ""
            lines.append(word[:max_chars - 1] + "-")
            word = word[max_chars - 1:]
        candidate = f"{current} {word}".strip() if current else word
        if len(candidate) <= max_chars:
            current = candidate
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines or [""]


class _PdfCanvas:
    """Multi-page PDF 1.4 layout builder using top-down coordinates."""

    def __init__(self, width=595.0, height=842.0, margin=34.0):
        self.width = float(width)
        self.height = float(height)
        self.margin = float(margin)
        self.pages = []
        self.cmds = []
        self.y = margin
        self.new_page()

    def new_page(self):
        if self.cmds:
            self.pages.append("\n".join(self.cmds))
        self.cmds = []
        self.y = self.margin

    def _pdf_y(self, top_y):
        return self.height - top_y

    def rect(self, x, top_y, w, h, fill=None, stroke=None, line_width=0.6):
        by = self.height - (top_y + h)
        parts = []
        if line_width is not None:
            parts.append(f"{line_width:.2f} w")
        if fill is not None:
            parts.append(f"{fill[0]:.3f} {fill[1]:.3f} {fill[2]:.3f} rg")
        if stroke is not None:
            parts.append(f"{stroke[0]:.3f} {stroke[1]:.3f} {stroke[2]:.3f} RG")
        op = "B" if (fill is not None and stroke is not None) else ("f" if fill is not None else "S")
        parts.append(f"{x:.2f} {by:.2f} {w:.2f} {h:.2f} re {op}")
        self.cmds.append(" ".join(parts))

    def line(self, x1, top_y1, x2, top_y2, color=SLATE_200, width=0.6):
        py1 = self._pdf_y(top_y1)
        py2 = self._pdf_y(top_y2)
        self.cmds.append(
            f"{width:.2f} w {color[0]:.3f} {color[1]:.3f} {color[2]:.3f} RG "
            f"{x1:.2f} {py1:.2f} m {x2:.2f} {py2:.2f} l S"
        )

    def text(self, x, top_y, value, size=9, bold=False, color=SLATE_900, align="left"):
        font = "F2" if bold else "F1"
        safe = _escape_pdf_str(value)
        if align in ("right", "center"):
            est_w = len(_sanitize_text(value)) * size * (0.54 if bold else 0.49)
            if align == "right":
                x = x - est_w
            else:
                x = x - (est_w / 2.0)
        py = self._pdf_y(top_y)
        self.cmds.append(
            f"BT /{font} {size:.1f} Tf {color[0]:.3f} {color[1]:.3f} {color[2]:.3f} rg "
            f"1 0 0 1 {x:.2f} {py:.2f} Tm ({safe}) Tj ET"
        )

    def draw_header_banner(self, title, subtitle, date_label):
        usable_w = self.width - (2 * self.margin)
        banner_h = 58
        self.rect(self.margin, self.y, usable_w, banner_h, fill=UC_BLUE)
        self.rect(self.margin, self.y + banner_h - 4, usable_w, 4, fill=UC_GOLD)

        self.text(self.margin + 14, self.y + 18, "UNIVERSITY OF CEBU - MAIN CAMPUS", size=8, bold=True, color=UC_GOLD)
        self.text(self.margin + 14, self.y + 34, title, size=14, bold=True, color=WHITE)
        self.text(self.margin + 14, self.y + 47, subtitle, size=8, bold=False, color=(0.82, 0.89, 0.98))

        right_x = self.width - self.margin - 14
        self.text(right_x, self.y + 20, "FixFlow Facilities System", size=8.5, bold=True, color=WHITE, align="right")
        self.text(right_x, self.y + 34, f"Period: {date_label}", size=8, bold=False, color=(0.86, 0.92, 1.0), align="right")
        self.text(
            right_x,
            self.y + 46,
            f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}",
            size=7.5,
            bold=False,
            color=(0.76, 0.85, 0.96),
            align="right",
        )
        self.y += banner_h + 14

    def draw_kpi_strip(self, cards):
        usable_w = self.width - (2 * self.margin)
        gap = 8
        card_w = (usable_w - gap * (len(cards) - 1)) / len(cards)
        card_h = 46
        for idx, card in enumerate(cards):
            cx = self.margin + idx * (card_w + gap)
            bg = card.get("bg", SLATE_50)
            border = card.get("border", SLATE_200)
            accent = card.get("accent", UC_BLUE)
            self.rect(cx, self.y, card_w, card_h, fill=bg, stroke=border, line_width=0.7)
            self.rect(cx, self.y, 4, card_h, fill=accent)
            self.text(cx + 11, self.y + 16, str(card["value"]), size=14, bold=True, color=accent)
            self.text(cx + 11, self.y + 30, card["label"], size=8, bold=True, color=SLATE_900)
            if card.get("sub"):
                self.text(cx + 11, self.y + 40, card["sub"], size=7, bold=False, color=SLATE_600)
        self.y += card_h + 14

    def draw_section_title(self, title):
        if self.y > self.height - 90:
            self.new_page()
        self.text(self.margin, self.y + 10, title, size=10.5, bold=True, color=UC_BLUE_DARK)
        self.line(self.margin, self.y + 15, self.width - self.margin, self.y + 15, color=UC_BLUE, width=1.0)
        self.y += 22

    def draw_bar_breakdown(self, title, rows, label_key="label", count_key="count", max_rows=10):
        self.draw_section_title(title)
        usable_w = self.width - (2 * self.margin)
        if not rows:
            self.text(self.margin, self.y + 10, "No records match the selected date range.", size=8.5, color=SLATE_600)
            self.y += 22
            return

        shown = rows[:max_rows]
        max_val = max((r.get(count_key, 0) for r in shown), default=1) or 1
        label_w = usable_w * 0.36
        bar_w = usable_w * 0.44
        val_x = self.width - self.margin

        for r in shown:
            if self.y > self.height - 52:
                self.new_page()
                self.draw_section_title(f"{title} (cont.)")
            count = r.get(count_key, 0)
            pct = r.get("pct", 0)
            label = str(r.get(label_key, "-"))
            if len(label) > 36:
                label = label[:33] + "..."
            self.text(self.margin + 2, self.y + 9, label, size=8, bold=False, color=SLATE_900)
            bar_x = self.margin + label_w
            self.rect(bar_x, self.y + 2, bar_w, 8, fill=SLATE_200)
            fill_w = max(2.0 if count > 0 else 0.0, (count / max_val) * bar_w)
            if fill_w > 0:
                self.rect(bar_x, self.y + 2, fill_w, 8, fill=UC_BLUE)
            self.text(val_x - 2, self.y + 9, f"{count} ({pct:.1f}%)", size=8, bold=True, color=SLATE_900, align="right")
            self.y += 15
        self.y += 8

    def draw_table(self, headers, col_widths, rows, font_size=7.5):
        usable_w = self.width - (2 * self.margin)
        total_w = sum(col_widths)
        widths = [w * (usable_w / total_w) for w in col_widths]

        def render_header():
            hdr_h = 20
            self.rect(self.margin, self.y, usable_w, hdr_h, fill=UC_BLUE_DARK)
            cx = self.margin
            for idx, title in enumerate(headers):
                self.text(cx + 4, self.y + 13, title, size=font_size, bold=True, color=WHITE)
                cx += widths[idx]
            self.y += hdr_h

        render_header()

        if not rows:
            self.rect(self.margin, self.y, usable_w, 26, fill=SLATE_50, stroke=SLATE_200)
            self.text(self.margin + 8, self.y + 16, "No records found for the selected criteria.", size=8.5, color=SLATE_600)
            self.y += 30
            return

        line_h = font_size + 2.5
        for row_idx, row in enumerate(rows):
            wrapped_cells = [
                _wrap_text(cell, widths[c_idx] - 8, font_size=font_size)
                for c_idx, cell in enumerate(row)
            ]
            max_lines = max(len(c) for c in wrapped_cells)
            row_h = max(18.0, (max_lines * line_h) + 8.0)

            if self.y + row_h > self.height - 40:
                self.new_page()
                render_header()

            bg = WHITE if row_idx % 2 == 0 else SLATE_50
            self.rect(self.margin, self.y, usable_w, row_h, fill=bg, stroke=SLATE_200, line_width=0.4)

            cx = self.margin
            for c_idx, lines in enumerate(wrapped_cells):
                for l_idx, line_txt in enumerate(lines):
                    ty = self.y + 11 + (l_idx * line_h)
                    self.text(cx + 4, ty, line_txt, size=font_size, bold=(c_idx == 0), color=SLATE_900)
                cx += widths[c_idx]
            self.y += row_h

    def finalize(self):
        if self.cmds:
            self.pages.append("\n".join(self.cmds))
            self.cmds = []

        total_pages = len(self.pages)
        numbered_pages = []
        for idx, page_body in enumerate(self.pages, start=1):
            footer_cmds = [page_body]
            footer_y = self.height - 20
            py = self.height - footer_y
            line_py = self.height - (footer_y - 10)
            footer_cmds.append(
                f"0.50 w {SLATE_200[0]:.3f} {SLATE_200[1]:.3f} {SLATE_200[2]:.3f} RG "
                f"{self.margin:.2f} {line_py:.2f} m {self.width - self.margin:.2f} {line_py:.2f} l S"
            )
            footer_cmds.append(
                f"BT /F1 7.5 Tf {SLATE_400[0]:.3f} {SLATE_400[1]:.3f} {SLATE_400[2]:.3f} rg "
                f"1 0 0 1 {self.margin:.2f} {py:.2f} Tm "
                f"(FixFlow UC Main Facilities - Database Management System Report) Tj ET"
            )
            page_label = f"Page {idx} of {total_pages}"
            est_w = len(page_label) * 7.5 * 0.50
            rx = self.width - self.margin - est_w
            footer_cmds.append(
                f"BT /F2 7.5 Tf {SLATE_600[0]:.3f} {SLATE_600[1]:.3f} {SLATE_600[2]:.3f} rg "
                f"1 0 0 1 {rx:.2f} {py:.2f} Tm ({page_label}) Tj ET"
            )
            numbered_pages.append("\n".join(footer_cmds))

        return _build_pdf_bytes(numbered_pages, self.width, self.height)


def _build_pdf_bytes(page_streams, width, height):
    """Assemble valid PDF 1.4 binary bytes with compressed page streams and xref."""
    objects = []

    def add_obj(body_bytes):
        objects.append(body_bytes)
        return len(objects)

    # 1: Catalog (placeholder), 2: Pages (placeholder), 3: F1, 4: F2
    add_obj(b"")
    add_obj(b"")
    add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")

    page_obj_ids = []
    for stream_text in page_streams:
        compressed = zlib.compress(stream_text.encode("latin-1", "replace"))
        stream_obj = (
            f"<< /Length {len(compressed)} /Filter /FlateDecode >>\nstream\n".encode("ascii")
            + compressed
            + b"\nendstream"
        )
        stream_id = add_obj(stream_obj)
        page_obj = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width:.0f} {height:.0f}] "
            f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents {stream_id} 0 R >>"
        ).encode("ascii")
        page_obj_ids.append(add_obj(page_obj))

    kids_str = " ".join(f"{pid} 0 R" for pid in page_obj_ids)
    objects[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objects[1] = f"<< /Type /Pages /Kids [{kids_str}] /Count {len(page_obj_ids)} >>".encode("ascii")

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for obj_id, obj_body in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{obj_id} 0 obj\n".encode("ascii"))
        out.extend(obj_body)
        out.extend(b"\nendobj\n")

    xref_offset = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))

    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)


def build_detailed_pdf(payload):
    """Render Landscape A4 PDF for the Detailed Repair Requests report."""
    pdf = _PdfCanvas(width=842.0, height=595.0, margin=30.0)
    kpis = payload["kpis"]
    pdf.draw_header_banner(
        "Detailed Repair Requests Report",
        "Complete campus work-order log with location, reporter, technician, and status history",
        payload["period_label"],
    )
    pdf.draw_kpi_strip([
        {"label": "Total Requests", "value": kpis["total_requests"], "sub": "Matching current filters", "accent": UC_BLUE, "bg": UC_BLUE_LIGHT},
        {"label": "Completed", "value": kpis["completed_count"], "sub": f"{kpis['completion_rate']:.1f}% completion rate", "accent": EMERALD, "bg": EMERALD_BG},
        {"label": "Active Backlog", "value": kpis["active_backlog"], "sub": "Pending / Assigned / In Progress", "accent": AMBER, "bg": AMBER_BG},
        {"label": "Urgent Tickets", "value": kpis["urgent_count"], "sub": f"Recurring issues: {kpis['recurring_count']}", "accent": ROSE, "bg": ROSE_BG},
    ])

    headers = ["Ticket", "Submitted", "Location", "Issue & Reporter", "Category", "Priority", "Status", "Assigned Staff", "Completed"]
    col_widths = [52, 74, 105, 165, 92, 52, 62, 88, 74]
    table_rows = []
    for r in payload["requests"]:
        table_rows.append([
            f"REQ-{r['request_id']}",
            r.get("request_date") or "-",
            f"{r.get('building', '')} / {r.get('floor_name', '')} / {r.get('room', '')}",
            f"{r.get('description_label', '')} (By: {r.get('reporter_name', '')})",
            r.get("category_name") or "-",
            r.get("priority") or "-",
            r.get("status_name") or "-",
            r.get("staff_display") or "Unassigned",
            r.get("date_completed") or "-",
        ])
    pdf.draw_table(headers, col_widths, table_rows, font_size=7.3)
    return pdf.finalize()


def build_summary_pdf(payload):
    """Render Portrait A4 PDF for the Summary Analytics report."""
    pdf = _PdfCanvas(width=595.0, height=842.0, margin=32.0)
    kpis = payload["kpis"]
    summary = payload["summary"]

    pdf.draw_header_banner(
        "Summary Maintenance Analytics Report",
        "Aggregated ticket distribution by category, status, priority, building, and technician",
        payload["period_label"],
    )
    pdf.draw_kpi_strip([
        {"label": "Total Requests", "value": kpis["total_requests"], "sub": "In selected range", "accent": UC_BLUE, "bg": UC_BLUE_LIGHT},
        {"label": "Completed", "value": kpis["completed_count"], "sub": f"{kpis['completion_rate']:.1f}% resolved", "accent": EMERALD, "bg": EMERALD_BG},
        {"label": "Avg Resolution", "value": kpis["avg_resolution_label"], "sub": "Submit to completion", "accent": AMBER, "bg": AMBER_BG},
        {"label": "Active Backlog", "value": kpis["active_backlog"], "sub": "Open work orders", "accent": ROSE, "bg": ROSE_BG},
    ])

    pdf.draw_bar_breakdown("Requests by Category", summary["by_category"])
    pdf.draw_bar_breakdown("Requests by Status", summary["by_status"])
    pdf.draw_bar_breakdown("Requests by Priority", summary["by_priority"])
    pdf.draw_bar_breakdown("Requests by Building", summary["by_building"])
    pdf.draw_bar_breakdown("Requests by Department", summary["by_department"], max_rows=8)
    pdf.draw_bar_breakdown("Requests by Day (Recent)", summary["by_day"], max_rows=12)

    pdf.draw_section_title("Technician Workload Summary")
    staff_rows = [
        [
            s["staff_name"],
            str(s["assigned_total"]),
            str(s["in_progress"]),
            str(s["completed"]),
            f"{s['completion_rate']:.1f}%",
        ]
        for s in summary["by_staff"]
    ]
    pdf.draw_table(
        ["Technician", "Assigned", "In Progress", "Completed", "Completion Rate"],
        [190, 75, 85, 85, 95],
        staff_rows,
        font_size=8.0,
    )
    return pdf.finalize()


def build_dashboard_pdf(payload):
    """Render Portrait A4 PDF for the Dashboard / Statistical Report."""
    pdf = _PdfCanvas(width=595.0, height=842.0, margin=32.0)
    kpis = payload["kpis"]
    summary = payload["summary"]
    monthly = payload["dashboard"]["monthly_series"]

    pdf.draw_header_banner(
        "Statistical Dashboard Report",
        "Executive KPIs, 12-month volume trends, and operational performance metrics",
        payload["period_label"],
    )
    pdf.draw_kpi_strip([
        {"label": "Total Requests", "value": kpis["total_requests"], "sub": f"Urgent: {kpis['urgent_count']}", "accent": UC_BLUE, "bg": UC_BLUE_LIGHT},
        {"label": "Completion Rate", "value": f"{kpis['completion_rate']:.1f}%", "sub": f"{kpis['completed_count']} completed", "accent": EMERALD, "bg": EMERALD_BG},
        {"label": "Avg Resolution", "value": kpis["avg_resolution_label"], "sub": "Completed tickets", "accent": AMBER, "bg": AMBER_BG},
        {"label": "Open Backlog", "value": kpis["active_backlog"], "sub": f"Recurring: {kpis['recurring_count']}", "accent": ROSE, "bg": ROSE_BG},
    ])

    # Monthly trend table + visual mini-bars
    pdf.draw_section_title("Monthly Requests & Completion Trend (12 Months)")
    monthly_rows = [
        [
            m["label"],
            str(m["submitted"]),
            str(m["completed"]),
            f"{(m['completed'] / m['submitted'] * 100.0):.1f}%" if m["submitted"] else "0.0%",
        ]
        for m in monthly
    ]
    pdf.draw_table(
        ["Month", "Submitted Requests", "Completed Repairs", "Monthly Resolution Rate"],
        [130, 130, 130, 140],
        monthly_rows,
        font_size=8.0,
    )
    pdf.y += 12

    pdf.draw_bar_breakdown("Top Issue Categories", summary["by_category"], max_rows=6)
    pdf.draw_bar_breakdown("Campus Building Hotspots", summary["by_building"], max_rows=6)

    pdf.draw_section_title("Technician Performance Breakdown")
    staff_rows = [
        [
            s["staff_name"],
            str(s["assigned_total"]),
            str(s["completed"]),
            f"{s['completion_rate']:.1f}%",
        ]
        for s in summary["by_staff"]
    ]
    pdf.draw_table(
        ["Technician", "Total Assigned", "Completed", "Resolution Rate"],
        [220, 100, 100, 110],
        staff_rows,
        font_size=8.0,
    )
    return pdf.finalize()
