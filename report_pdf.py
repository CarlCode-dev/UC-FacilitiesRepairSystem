"""
Pure-Python PDF 1.4 generator for FixFlow UC Main Facilities reports.
Produces crisp, text-selectable vector PDFs with zero external dependencies.
"""

from datetime import datetime
import math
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

# Chart colors (same as the on-screen Chart.js dashboard in templates/reports.html)
CHART_BAR_BLUE = (0.118, 0.251, 0.686)   # #1e40af
STATUS_COLORS = {
    "Pending": (0.961, 0.620, 0.043),     # #f59e0b
    "Assigned": (0.145, 0.388, 0.922),    # #2563eb
    "In Progress": (0.576, 0.200, 0.918), # #9333ea
    "Completed": (0.020, 0.588, 0.412),   # #059669
    "Cancelled": (0.580, 0.639, 0.722),   # #94a3b8
}


def _tint(color, alpha):
    """Color drawn at `alpha` opacity over white (PDF 1.4 base has no simple transparency)."""
    return tuple(1.0 - alpha * (1.0 - c) for c in color)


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

    # --- Vector shape primitives (top-down coordinates) used by the dashboard charts ---

    @staticmethod
    def _rgb(color, op):
        return f"{color[0]:.3f} {color[1]:.3f} {color[2]:.3f} {op}"

    def path(self, segments, fill=None, stroke=None, width=1.0, close=False):
        """
        Draws a path. segments: ("m", x, y), ("l", x, y) or ("c", x1, y1, x2, y2, x3, y3).
        Wrapped in q/Q so line style changes do not leak into later drawing.
        """
        parts = ["q", f"{width:.2f} w", "1 j 1 J"]
        if fill is not None:
            parts.append(self._rgb(fill, "rg"))
        if stroke is not None:
            parts.append(self._rgb(stroke, "RG"))
        for seg in segments:
            nums = seg[1:]
            coords = " ".join(
                f"{nums[i]:.2f} {self.height - nums[i + 1]:.2f}" for i in range(0, len(nums), 2)
            )
            parts.append(f"{coords} {seg[0]}")
        if close:
            parts.append("h")
        if fill is not None and stroke is not None:
            parts.append("B")
        elif fill is not None:
            parts.append("f")
        else:
            parts.append("S")
        parts.append("Q")
        self.cmds.append(" ".join(parts))

    def circle(self, cx, cy, r, fill=None, stroke=None, width=1.0):
        k = 0.5523 * r
        self.path([
            ("m", cx + r, cy),
            ("c", cx + r, cy + k, cx + k, cy + r, cx, cy + r),
            ("c", cx - k, cy + r, cx - r, cy + k, cx - r, cy),
            ("c", cx - r, cy - k, cx - k, cy - r, cx, cy - r),
            ("c", cx + k, cy - r, cx + r, cy - k, cx + r, cy),
        ], fill=fill, stroke=stroke, width=width, close=True)

    def rounded_rect(self, x, y, w, h, r, fill=None, stroke=None, width=0.7):
        r = max(0.0, min(r, w / 2.0, h / 2.0))
        k = 0.5523 * r
        self.path([
            ("m", x + r, y),
            ("l", x + w - r, y),
            ("c", x + w - r + k, y, x + w, y + r - k, x + w, y + r),
            ("l", x + w, y + h - r),
            ("c", x + w, y + h - r + k, x + w - r + k, y + h, x + w - r, y + h),
            ("l", x + r, y + h),
            ("c", x + r - k, y + h, x, y + h - r + k, x, y + h - r),
            ("l", x, y + r),
            ("c", x, y + r - k, x + r - k, y, x + r, y),
        ], fill=fill, stroke=stroke, width=width, close=True)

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


# ==============================================================================
# SUMMARY REPORT CARDS (mirror the on-screen Summary tab layout)
# ==============================================================================

TRACK_GREY = (0.945, 0.961, 0.976)          # slate-100 bar track
BAR_UC_BLUE_700 = (0.114, 0.306, 0.847)     # #1d4ed8
TILE_STYLES = {
    # label: (background, border, text)
    "Pending": ((1.000, 0.984, 0.922), (0.992, 0.902, 0.541), (0.573, 0.251, 0.055)),
    "Assigned": ((0.937, 0.965, 1.000), (0.749, 0.859, 0.996), UC_BLUE),
    "In Progress": ((0.980, 0.961, 1.000), (0.914, 0.835, 1.000), (0.420, 0.129, 0.659)),
    "Completed": ((0.925, 0.992, 0.961), (0.655, 0.953, 0.816), (0.024, 0.373, 0.275)),
    "Cancelled": (SLATE_50, SLATE_200, SLATE_600),
    "Urgent": ((1.000, 0.945, 0.949), (0.996, 0.804, 0.827), (0.624, 0.071, 0.224)),
    "High": ((1.000, 0.984, 0.922), (0.992, 0.902, 0.541), (0.573, 0.251, 0.055)),
    "Medium": ((0.937, 0.965, 1.000), (0.749, 0.859, 0.996), UC_BLUE),
    "Low": (SLATE_50, SLATE_200, (0.200, 0.255, 0.333)),
}
_CARD_HEAD = 30.0
_CARD_PAD = 12.0
_BAR_ROW_H = 22.0
_TILE_H = 42.0
_TILE_GAP = 6.0


def _bar_list_height(rows):
    return _CARD_HEAD + max(1, len(rows)) * _BAR_ROW_H + _CARD_PAD


def _bar_list_card(pdf, x, y, w, h, title, note, rows, color):
    """Card with label / 'count (pct%)' over a rounded progress bar per row."""
    pdf.rounded_rect(x, y, w, h, 7, fill=WHITE, stroke=SLATE_200, width=0.7)
    pdf.text(x + _CARD_PAD, y + 18, title, size=8.5, bold=True, color=SLATE_900)
    if note:
        pdf.text(x + w - _CARD_PAD, y + 17, note, size=6.2, color=SLATE_400, align="right")
    inner_x, inner_w = x + _CARD_PAD, w - 2 * _CARD_PAD
    ry = y + _CARD_HEAD
    if not rows:
        pdf.text(x + w / 2.0, ry + 12, "No data in selected period.", size=7, color=SLATE_400, align="center")
        return
    for row in rows:
        value_txt = f"{row.get('count', 0)} ({row.get('pct', 0)}%)"
        value_w = _text_width(value_txt, 6.8, bold=True)
        pdf.text(inner_x, ry + 7, _fit_label(row.get("label", "-"), inner_w - value_w - 10, 6.8), size=6.8, bold=True, color=SLATE_600)
        pdf.text(inner_x + inner_w, ry + 7, value_txt, size=6.8, bold=True, color=SLATE_900, align="right")
        pdf.rounded_rect(inner_x, ry + 11, inner_w, 4.5, 2.25, fill=TRACK_GREY)
        fill_w = inner_w * max(0.0, min(100.0, float(row.get("bar_pct", 0)))) / 100.0
        if fill_w > 0:
            pdf.rounded_rect(inner_x, ry + 11, max(fill_w, 4.5), 4.5, 2.25, fill=color)
        ry += _BAR_ROW_H


def _tile_rows(count, cols):
    return max(1, int(math.ceil(count / float(cols))))


def _tile_card_height(rows, cols):
    n = _tile_rows(len(rows), cols)
    return _CARD_HEAD + n * _TILE_H + (n - 1) * _TILE_GAP + _CARD_PAD


def _tile_card(pdf, x, y, w, h, title, rows, cols):
    """Card with colored count tiles (Requests by Status / Priority)."""
    pdf.rounded_rect(x, y, w, h, 7, fill=WHITE, stroke=SLATE_200, width=0.7)
    pdf.text(x + _CARD_PAD, y + 18, title, size=8.5, bold=True, color=SLATE_900)
    inner_w = w - 2 * _CARD_PAD
    tile_w = (inner_w - (cols - 1) * _TILE_GAP) / float(cols)
    for i, row in enumerate(rows):
        bg, border, fg = TILE_STYLES.get(row["label"], (SLATE_50, SLATE_200, SLATE_900))
        tx = x + _CARD_PAD + (i % cols) * (tile_w + _TILE_GAP)
        ty = y + _CARD_HEAD + (i // cols) * (_TILE_H + _TILE_GAP)
        center = tx + tile_w / 2.0
        pdf.rounded_rect(tx, ty, tile_w, _TILE_H, 6, fill=bg, stroke=border, width=0.7)
        pdf.text(center, ty + 16, str(row["count"]), size=12, bold=True, color=fg, align="center")
        pdf.text(center, ty + 27, row["label"], size=6.8, bold=True, color=fg, align="center")
        pdf.text(center, ty + 36, f"{row['pct']}%", size=6, color=fg, align="center")


def _card_pair(pdf, left, right):
    """Draws two cards side by side at the same height, starting a new page when they do not fit."""
    usable_w = pdf.width - 2 * pdf.margin
    gap = 10
    half_w = (usable_w - gap) / 2.0
    h = max(left[0], right[0])
    if pdf.y + h > pdf.height - 40:
        pdf.new_page()
    left[1](pdf.margin, pdf.y, half_w, h)
    right[1](pdf.margin + half_w + gap, pdf.y, half_w, h)
    pdf.y += h + gap


def _staff_workload_card(pdf, staff):
    """Technician Workload Summary table inside a card, continuing on new pages if needed."""
    usable_w = pdf.width - 2 * pdf.margin
    x = pdf.margin
    cols = [("Technician", 0.36, "left"), ("Total Assigned", 0.16, "left"), ("In Progress", 0.16, "left"),
            ("Completed", 0.16, "left"), ("Completion Rate", 0.16, "right")]
    row_h, head_h = 20.0, 22.0
    purple = (0.494, 0.133, 0.808)
    emerald_700 = (0.016, 0.471, 0.341)
    remaining = list(staff)
    first = True
    while True:
        space = pdf.height - 40 - pdf.y - (_CARD_HEAD + head_h + _CARD_PAD)
        fit = max(1, int(space // row_h))
        if space < row_h:
            pdf.new_page()
            continue
        chunk, remaining = remaining[:fit], remaining[fit:]
        body_rows = max(1, len(chunk))
        h = _CARD_HEAD + head_h + body_rows * row_h + 6
        y = pdf.y
        pdf.rounded_rect(x, y, usable_w, h, 7, fill=WHITE, stroke=SLATE_200, width=0.7)
        title = "Technician Workload Summary" + ("" if first else " (cont.)")
        pdf.text(x + _CARD_PAD, y + 18, title, size=8.5, bold=True, color=SLATE_900)
        pdf.text(x + usable_w - _CARD_PAD, y + 17, "Assigned vs Resolved", size=6.2, color=SLATE_400, align="right")
        hy = y + _CARD_HEAD
        pdf.rect(x + 0.7, hy, usable_w - 1.4, head_h, fill=SLATE_50)
        pdf.line(x, hy, x + usable_w, hy, color=SLATE_200, width=0.6)
        pdf.line(x, hy + head_h, x + usable_w, hy + head_h, color=SLATE_200, width=0.6)
        cx = x + _CARD_PAD
        col_x = []
        for name, frac, align in cols:
            cw = (usable_w - 2 * _CARD_PAD) * frac
            col_x.append((cx, cw, align))
            label = name.upper()
            # Capital letters are wider than text()'s width estimate, so right-align manually.
            tx = cx + cw - len(label) * 6.3 * 0.68 if align == "right" else cx
            pdf.text(tx, hy + 14, label, size=6.3, bold=True, color=SLATE_600)
            cx += cw
        ry = hy + head_h
        if not chunk:
            pdf.text(x + usable_w / 2.0, ry + 13, "No technician assignments in this period.", size=7, color=SLATE_400, align="center")
        for i, s in enumerate(chunk):
            if i > 0:
                pdf.line(x + _CARD_PAD, ry, x + usable_w - _CARD_PAD, ry, color=TRACK_GREY, width=0.5)
            values = [
                (s["staff_name"], SLATE_900, True),
                (str(s["assigned_total"]), SLATE_600, True),
                (str(s["in_progress"]), purple, True),
                (str(s["completed"]), emerald_700, True),
                (f"{s['completion_rate']}%", UC_BLUE, True),
            ]
            for (cx, cw, align), (val, color, bold) in zip(col_x, values):
                tx = cx + cw if align == "right" else cx
                pdf.text(tx, ry + 13, _fit_label(val, cw - 6, 7.2), size=7.2, bold=bold, color=color, align=align)
            ry += row_h
        pdf.y = y + h + 10
        first = False
        if not remaining:
            break
        pdf.new_page()


def build_summary_pdf(payload):
    """Render Portrait A4 PDF for the Summary Analytics report (same cards as the Summary tab)."""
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

    def bars(title, note, rows, color):
        return (_bar_list_height(rows),
                lambda x, y, w, h: _bar_list_card(pdf, x, y, w, h, title, note, rows, color))

    def tiles(title, rows, cols):
        return (_tile_card_height(rows, cols),
                lambda x, y, w, h: _tile_card(pdf, x, y, w, h, title, rows, cols))

    _card_pair(pdf,
               bars("Requests by Day", "Sorted by latest", summary["by_day"][:12], UC_BLUE),
               bars("Requests by Category", "Volume & Share", summary["by_category"], BAR_UC_BLUE_700))
    _card_pair(pdf,
               bars("Requests by Building", "", summary["by_building"], EMERALD),
               bars("Requests by Department", "", summary["by_department"][:8], UC_GOLD))
    _card_pair(pdf,
               tiles("Requests by Status", summary["by_status"], 3),
               tiles("Requests by Priority", summary["by_priority"], 4))
    _staff_workload_card(pdf, summary["by_staff"])
    return pdf.finalize()


# ==============================================================================
# DASHBOARD CHARTS (vector drawings that mirror the on-screen Chart.js charts)
# ==============================================================================

def _text_width(text, size, bold=False):
    return len(_sanitize_text(text)) * size * (0.54 if bold else 0.49)


def _fit_label(text, max_width, size):
    text = _sanitize_text(text)
    while text and _text_width(text, size) > max_width:
        text = text[:-2] + "." if len(text) > 3 else text[:-1]
    return text


def _nice_scale(max_value, target_ticks=6):
    """Returns (axis_top, step) with whole-number steps, like Chart.js integer axes."""
    if max_value <= 0:
        return 1, 1
    raw = max_value / float(target_ticks)
    magnitude = 10 ** math.floor(math.log10(raw)) if raw > 0 else 1
    step = magnitude
    for m in (1, 2, 5, 10):
        step = m * magnitude
        if step >= raw:
            break
    step = max(1, int(round(step)))
    top = int(math.ceil(max_value / float(step)) * step)
    return max(top, step), step


def _chart_card(pdf, x, y, w, h, title, note):
    """White rounded card with a title and a small grey note, like the dashboard tiles."""
    pdf.rounded_rect(x, y, w, h, 7, fill=WHITE, stroke=SLATE_200, width=0.7)
    pdf.text(x + 12, y + 17, title, size=8.5, bold=True, color=SLATE_900)
    if note:
        pdf.text(x + w - 12, y + 16, note, size=6.2, color=SLATE_400, align="right")
    return x + 12, y + 28, w - 24, h - 38


def _draw_y_axis(pdf, px, py, pw, ph, top, step):
    tick = 0
    while tick <= top:
        ty = py + ph - (tick / float(top)) * ph
        pdf.line(px, ty, px + pw, ty, color=SLATE_200, width=0.4)
        pdf.text(px - 4, ty + 2, str(tick), size=5.8, color=SLATE_600, align="right")
        tick += step


def _line_chart(pdf, box, labels, values, color):
    """Smoothed line chart with a shaded area and point markers (Chart.js tension 0.25)."""
    x, y, w, h = box
    px, py, pw, ph = x + 16, y + 4, w - 22, h - 18
    n = len(values)
    top, step = _nice_scale(max(values) if values else 0)
    _draw_y_axis(pdf, px, py, pw, ph, top, step)

    if n == 0:
        return
    xs = [px + (i * pw / float(n - 1) if n > 1 else pw / 2.0) for i in range(n)]
    ys = [py + ph - (v / float(top)) * ph for v in values]

    for i, lx in enumerate(xs):
        pdf.line(lx, py, lx, py + ph, color=SLATE_50, width=0.4)
        pdf.text(lx, py + ph + 9, labels[i], size=5.2, color=SLATE_600, align="center")
    pdf.line(px, py + ph, px + pw, py + ph, color=SLATE_400, width=0.5)

    # Bezier control points (Chart.js splineCurve), clamped to the plot area
    tension = 0.25
    ctrl = []
    for i in range(n):
        prev_pt = (xs[i - 1], ys[i - 1]) if i > 0 else (xs[i], ys[i])
        next_pt = (xs[i + 1], ys[i + 1]) if i < n - 1 else (xs[i], ys[i])
        d01 = math.hypot(xs[i] - prev_pt[0], ys[i] - prev_pt[1])
        d12 = math.hypot(next_pt[0] - xs[i], next_pt[1] - ys[i])
        s01 = d01 / (d01 + d12) if (d01 + d12) else 0.0
        s12 = d12 / (d01 + d12) if (d01 + d12) else 0.0
        dx, dy = next_pt[0] - prev_pt[0], next_pt[1] - prev_pt[1]
        clamp = lambda v: min(max(v, py), py + ph)
        ctrl.append((
            (xs[i] - tension * s01 * dx, clamp(ys[i] - tension * s01 * dy)),
            (xs[i] + tension * s12 * dx, clamp(ys[i] + tension * s12 * dy)),
        ))

    curve = [("m", xs[0], ys[0])]
    for i in range(n - 1):
        c1 = ctrl[i][1]
        c2 = ctrl[i + 1][0]
        curve.append(("c", c1[0], c1[1], c2[0], c2[1], xs[i + 1], ys[i + 1]))

    area = curve + [("l", xs[-1], py + ph), ("l", xs[0], py + ph)]
    pdf.path(area, fill=_tint(color, 0.12), close=True)
    pdf.path(curve, stroke=color, width=1.3)
    for lx, ly in zip(xs, ys):
        pdf.circle(lx, ly, 1.9, fill=WHITE, stroke=color, width=0.8)


def _hbar_chart(pdf, box, labels, values, color):
    """Horizontal bar chart (Requests by Category)."""
    x, y, w, h = box
    label_w = min(95.0, w * 0.36)
    px, py, pw, ph = x + label_w, y + 2, w - label_w - 6, h - 14
    top, step = _nice_scale(max(values) if values else 0)

    tick = 0
    while tick <= top:
        tx = px + (tick / float(top)) * pw
        pdf.line(tx, py, tx, py + ph, color=SLATE_200, width=0.4)
        pdf.text(tx, py + ph + 9, str(tick), size=5.8, color=SLATE_600, align="center")
        tick += step

    if not values:
        pdf.text(px + pw / 2.0, py + ph / 2.0, "No data", size=8, color=SLATE_400, align="center")
        return

    n = len(values)
    slot = ph / float(n)
    bar_h = min(18.0, slot * 0.72)
    for i, (label, value) in enumerate(zip(labels, values)):
        cy = py + slot * i + slot / 2.0
        pdf.text(px - 8, cy + 2, _fit_label(label, label_w - 14, 6.3), size=6.3, color=SLATE_900, align="right")
        bw = (value / float(top)) * pw
        if bw > 0:
            pdf.rounded_rect(px, cy - bar_h / 2.0, bw, bar_h, 2.0, fill=color)


def _donut_chart(pdf, box, rows, colors):
    """Donut chart with legend (Ticket Status Breakdown), drawn clockwise from 12 o'clock."""
    x, y, w, h = box
    total = sum(r["count"] for r in rows)
    r_out = min(h / 2.0 - 4, w * 0.27)
    r_in = r_out * 0.52
    cx, cy = x + w * 0.38, y + h / 2.0

    def point(r, a):
        return cx + r * math.sin(a), cy - r * math.cos(a)

    def arc(r, a0, a1):
        segs = []
        pieces = max(1, int(math.ceil(abs(a1 - a0) / (math.pi / 2))))
        delta = (a1 - a0) / pieces
        for p in range(pieces):
            s, e = a0 + p * delta, a0 + (p + 1) * delta
            k = 4.0 / 3.0 * math.tan((e - s) / 4.0) * r
            sx, sy = point(r, s)
            ex, ey = point(r, e)
            segs.append(("c",
                         sx + k * math.cos(s), sy + k * math.sin(s),
                         ex - k * math.cos(e), ey - k * math.sin(e),
                         ex, ey))
        return segs

    if total <= 0:
        pdf.circle(cx, cy, r_out, fill=SLATE_200)
        pdf.circle(cx, cy, r_in, fill=WHITE)
        pdf.text(cx, cy + 3, "No data", size=7, color=SLATE_400, align="center")
    else:
        angle = 0.0
        for r in rows:
            if r["count"] <= 0:
                continue
            sweep = 2 * math.pi * r["count"] / float(total)
            a0, a1 = angle, angle + sweep
            start_out = point(r_out, a0)
            end_in = point(r_in, a1)
            segs = [("m", start_out[0], start_out[1])] + arc(r_out, a0, a1)
            segs += [("l", end_in[0], end_in[1])] + arc(r_in, a1, a0)
            pdf.path(segs, fill=colors.get(r["label"], SLATE_400), stroke=WHITE, width=1.2, close=True)
            angle = a1

    lx = x + w * 0.70
    ly = cy - (len(rows) * 12) / 2.0
    for i, r in enumerate(rows):
        row_y = ly + i * 12
        pdf.rect(lx, row_y, 14, 5.5, fill=colors.get(r["label"], SLATE_400))
        pdf.text(lx + 18, row_y + 5, f"{r['label']} ({r['count']})", size=6.3, color=SLATE_900)


def _grouped_bar_chart(pdf, box, groups, series):
    """Vertical grouped bars (Technician Assignment vs Completion). series = [(name, color, values)]."""
    x, y, w, h = box

    # Legend, centered on top
    legend_items = [(name, color) for name, color, _ in series]
    legend_w = sum(18 + _text_width(name, 6.5) + 12 for name, _ in legend_items)
    lx = x + (w - legend_w) / 2.0
    for name, color in legend_items:
        pdf.rect(lx, y + 1, 14, 6, fill=color)
        pdf.text(lx + 18, y + 6.5, name, size=6.5, color=SLATE_600)
        lx += 18 + _text_width(name, 6.5) + 12

    px, py, pw, ph = x + 16, y + 16, w - 20, h - 30
    all_values = [v for _, _, vals in series for v in vals]
    top, step = _nice_scale(max(all_values) if all_values else 0)
    _draw_y_axis(pdf, px, py, pw, ph, top, step)
    pdf.line(px, py + ph, px + pw, py + ph, color=SLATE_400, width=0.5)

    if not groups:
        pdf.text(px + pw / 2.0, py + ph / 2.0, "No technician assignments in this period", size=8, color=SLATE_400, align="center")
        return

    slot = pw / float(len(groups))
    inner = slot * 0.72
    bar_w = inner / float(len(series))
    for g, name in enumerate(groups):
        gx = px + slot * g + (slot - inner) / 2.0
        if g > 0:
            sep_x = px + slot * g
            pdf.line(sep_x, py, sep_x, py + ph, color=SLATE_50, width=0.4)
        for s, (_, color, vals) in enumerate(series):
            bh = (vals[g] / float(top)) * ph
            if bh > 0:
                pdf.rect(gx + s * bar_w + 1.5, py + ph - bh, bar_w - 3, bh, fill=color)
        pdf.text(px + slot * g + slot / 2.0, py + ph + 9, _fit_label(name, slot - 6, 6.3), size=6.3, color=SLATE_900, align="center")


def build_dashboard_pdf(payload):
    """
    Render Portrait A4 PDF for the Dashboard / Statistical Report.
    Page 1 mirrors the on-screen dashboard charts; page 2 holds the exact numbers as tables.
    """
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
        {"label": "Total Requests", "value": kpis["total_requests"], "sub": f"{kpis['urgent_count']} urgent tickets", "accent": UC_BLUE, "bg": UC_BLUE_LIGHT},
        {"label": "Completion Rate", "value": f"{kpis['completion_rate']:.1f}%", "sub": f"{kpis['completed_count']} resolved", "accent": EMERALD, "bg": EMERALD_BG},
        {"label": "Avg Resolution Time", "value": kpis["avg_resolution_label"], "sub": "Submit to completion", "accent": AMBER, "bg": AMBER_BG},
        {"label": "Open Backlog", "value": kpis["active_backlog"], "sub": f"{kpis['recurring_count']} recurring issues", "accent": ROSE, "bg": ROSE_BG},
    ])

    usable_w = pdf.width - 2 * pdf.margin
    gap = 10
    half_w = (usable_w - gap) / 2.0
    left_x = pdf.margin
    right_x = pdf.margin + half_w + gap
    row_h = 190
    month_labels = [m["label"] for m in monthly]

    # Row 1: monthly submitted / completed line charts
    top_y = pdf.y
    box = _chart_card(pdf, left_x, top_y, half_w, row_h, "Monthly Requests Submitted", "Last 12 months")
    _line_chart(pdf, box, month_labels, [m["submitted"] for m in monthly], UC_BLUE)
    box = _chart_card(pdf, right_x, top_y, half_w, row_h, "Monthly Completed Repairs", "Last 12 months")
    _line_chart(pdf, box, month_labels, [m["completed"] for m in monthly], EMERALD)

    # Row 2: category bars / status donut
    top_y += row_h + gap
    categories = [r for r in summary["by_category"] if r.get("count", 0) > 0][:6]
    box = _chart_card(pdf, left_x, top_y, half_w, row_h, "Requests by Category", "Distribution")
    _hbar_chart(pdf, box, [r["label"] for r in categories], [r["count"] for r in categories], CHART_BAR_BLUE)
    box = _chart_card(pdf, right_x, top_y, half_w, row_h, "Ticket Status Breakdown", "Current distribution")
    _donut_chart(pdf, box, summary["by_status"], STATUS_COLORS)

    # Row 3: technician grouped bars (full width)
    top_y += row_h + gap
    staff = summary["by_staff"][:8]
    box = _chart_card(pdf, left_x, top_y, usable_w, 214, "Technician Assignment vs Completion", "Active staff workload")
    _grouped_bar_chart(
        pdf, box,
        [s["staff_name"] for s in staff],
        [("Assigned", UC_BLUE, [s["assigned_total"] for s in staff]),
         ("Completed", EMERALD, [s["completed"] for s in staff])],
    )

    # Page 2: the exact figures behind the charts
    pdf.new_page()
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
