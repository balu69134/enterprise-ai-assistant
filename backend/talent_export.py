"""Pure-Python Excel (.xlsx) and 1-page Candidate Scorecard PDF export helpers for Email AI Talent."""

from __future__ import annotations

import io
import re
import zlib
from datetime import datetime, timezone
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


def sanitize_filename_part(value: str, fallback: str = "export") -> str:
    """Return a filesystem-safe slug for Content-Disposition filenames."""
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", (value or "").strip()).strip("._-")
    return (cleaned[:60] or fallback)


def filter_candidates_for_export(
    candidates: list[dict[str, Any]],
    status_filter: str = "all",
) -> list[dict[str, Any]]:
    """Filter serialized job candidates matching the UI HR status filter."""
    norm = (status_filter or "all").strip().lower()
    if norm == "include_deleted":
        return list(candidates)
    out: list[dict[str, Any]] = []
    for cand in candidates:
        hr_status = str(((cand.get("evaluation") or {}).get("hr_status") or "pending_approval")).lower()
        if norm == "all":
            if hr_status != "deleted":
                out.append(cand)
        elif hr_status == norm:
            out.append(cand)
    return out


def _join_list(items: list[Any] | None, sep: str = ", ") -> str:
    if not items:
        return ""
    return sep.join(str(x).strip() for x in items if str(x).strip())


def _format_interview_status(raw: str | None) -> str:
    key = (raw or "not_scheduled").strip().lower()
    if key == "completed":
        return "Done"
    if key in {"invitation_sent", "confirmed", "rescheduled", "scheduled"}:
        return "Scheduled"
    if key == "cancelled":
        return "Cancelled"
    return "Not Yet"


def build_job_candidates_excel(
    job: dict[str, Any],
    candidates: list[dict[str, Any]],
) -> bytes:
    """Generate a styled multi-sheet Excel workbook (`Candidates`, `Rubric Breakdown`, `Job Overview`)."""
    wb = Workbook()
    header_fill = PatternFill(start_color="1C1917", end_color="1C1917", fill_type="solid")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    sub_fill = PatternFill(start_color="F5F5F4", end_color="F5F5F4", fill_type="solid")
    body_font = Font(name="Calibri", size=10, color="1C1917")
    bold_font = Font(name="Calibri", size=10, bold=True, color="1C1917")
    wrap_top = Alignment(vertical="top", wrap_text=True)

    # Sheet 1: Candidates Summary
    ws_cand = wb.active
    ws_cand.title = "Candidates"
    ws_cand.freeze_panes = "A2"
    cand_headers = [
        "Rank",
        "Candidate Name",
        "Email",
        "Phone",
        "Source",
        "Experience (Years)",
        "Overall Score",
        "AI Recommendation",
        "HR Status",
        "Matched Required Skills",
        "Missing Required Skills",
        "Matched Optional Skills",
        "All Extracted Skills",
        "Education",
        "Projects",
        "Certifications",
        "Experience Summary",
        "AI Summary",
        "HR Notes",
        "Call Status",
        "Call Notes",
        "Interview Status",
        "Scheduled Start",
        "Meet URL",
        "Calendar Event URL",
        "Evaluated At",
    ]
    ws_cand.append(cand_headers)
    for col_idx in range(1, len(cand_headers) + 1):
        cell = ws_cand.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    ws_cand.row_dimensions[1].height = 26

    for rank, cand in enumerate(candidates, start=1):
        ev = cand.get("evaluation") or {}
        stage = cand.get("stage") or {}
        row_vals = [
            rank,
            cand.get("name") or "Unknown Candidate",
            cand.get("email") or "",
            cand.get("phone") or "",
            str(cand.get("source_type") or "").upper(),
            cand.get("experience_years") if cand.get("experience_years") is not None else "",
            ev.get("overall_score") if ev else "",
            str(ev.get("ai_recommendation") or "pending").replace("_", " ").title(),
            str(ev.get("hr_status") or "pending_approval").replace("_", " ").title(),
            _join_list(ev.get("matched_required_skills")),
            _join_list(ev.get("missing_required_skills")),
            _join_list(ev.get("matched_optional_skills")),
            _join_list(cand.get("skills")),
            _join_list(cand.get("education"), " | "),
            _join_list(cand.get("projects"), " | "),
            _join_list(cand.get("certifications"), " | "),
            cand.get("experience_summary") or "",
            ev.get("summary") or "",
            ev.get("hr_notes") or "",
            str(stage.get("call_status") or "not_yet_called").replace("_", " ").title(),
            stage.get("call_notes") or "",
            _format_interview_status(stage.get("interview_status")),
            stage.get("scheduled_start") or "",
            stage.get("meet_url") or "",
            stage.get("calendar_event_url") or "",
            ev.get("evaluated_at") or "",
        ]
        ws_cand.append(row_vals)
        r_idx = ws_cand.max_row
        for c_idx in range(1, len(cand_headers) + 1):
            c = ws_cand.cell(row=r_idx, column=c_idx)
            c.font = bold_font if c_idx in (2, 7) else body_font
            c.alignment = wrap_top
            if r_idx % 2 == 1:
                c.fill = sub_fill

    cand_widths = {
        1: 7, 2: 24, 3: 26, 4: 16, 5: 10, 6: 14, 7: 13, 8: 18, 9: 18,
        10: 28, 11: 26, 12: 24, 13: 32, 14: 28, 15: 32, 16: 24, 17: 38,
        18: 42, 19: 28, 20: 15, 21: 28, 22: 16, 23: 22, 24: 30, 25: 30, 26: 22,
    }
    for c_idx, width in cand_widths.items():
        ws_cand.column_dimensions[get_column_letter(c_idx)].width = width

    # Sheet 2: Rubric Breakdown
    ws_rubric = wb.create_sheet("Rubric Breakdown")
    ws_rubric.freeze_panes = "A2"
    rubric_headers = [
        "Candidate Name",
        "Email",
        "Overall Score",
        "Criterion",
        "Score",
        "Max Score",
        "Evidence",
        "Missing / Gaps",
    ]
    ws_rubric.append(rubric_headers)
    for col_idx in range(1, len(rubric_headers) + 1):
        cell = ws_rubric.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    ws_rubric.row_dimensions[1].height = 24

    for cand in candidates:
        ev = cand.get("evaluation") or {}
        breakdown = ev.get("criteria_breakdown") or []
        if not breakdown:
            ws_rubric.append([
                cand.get("name") or "Unknown Candidate",
                cand.get("email") or "",
                ev.get("overall_score") if ev else "",
                "Not evaluated",
                "",
                "",
                "",
                "",
            ])
            continue
        for item in breakdown:
            ws_rubric.append([
                cand.get("name") or "Unknown Candidate",
                cand.get("email") or "",
                ev.get("overall_score") if ev else "",
                item.get("criterion") or "",
                item.get("score") if item.get("score") is not None else "",
                item.get("max_score") if item.get("max_score") is not None else "",
                item.get("evidence") or "",
                item.get("missing") or "",
            ])
            r_idx = ws_rubric.max_row
            for c_idx in range(1, len(rubric_headers) + 1):
                c = ws_rubric.cell(row=r_idx, column=c_idx)
                c.font = body_font
                c.alignment = wrap_top

    for idx, w in enumerate([24, 26, 13, 24, 9, 11, 46, 36], start=1):
        ws_rubric.column_dimensions[get_column_letter(idx)].width = w

    # Sheet 3: Job Overview
    ws_job = wb.create_sheet("Job Overview")
    ws_job.append(["Field", "Value"])
    for col_idx in (1, 2):
        cell = ws_job.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
    job_rows = [
        ("Job Title", job.get("title") or ""),
        ("Job ID", job.get("id") or ""),
        ("Experience Range", job.get("experience_range") or ""),
        ("Min Experience (Years)", job.get("min_experience_years") or ""),
        ("Education Requirement", job.get("education_requirement") or ""),
        ("Required Skills", _join_list(job.get("required_skills"))),
        ("Optional Skills", _join_list(job.get("optional_skills"))),
        ("Shortlist Threshold", job.get("shortlist_threshold") or ""),
        ("Review Threshold", job.get("review_threshold") or ""),
        ("Exported Candidates Count", len(candidates)),
        ("Exported At (UTC)", datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")),
        ("Data Retention Note", "Original uploaded/synced resume files are deleted after extraction."),
    ]
    for k, v in job_rows:
        ws_job.append([k, v])
        r_idx = ws_job.max_row
        ws_job.cell(row=r_idx, column=1).font = bold_font
        ws_job.cell(row=r_idx, column=2).font = body_font
        ws_job.cell(row=r_idx, column=1).alignment = wrap_top
        ws_job.cell(row=r_idx, column=2).alignment = wrap_top
    ws_job.column_dimensions["A"].width = 28
    ws_job.column_dimensions["B"].width = 72

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_talent_dashboard_excel(
    jobs_summary: list[dict[str, Any]],
    candidates: list[dict[str, Any]],
) -> bytes:
    """Build cross-job Hiring Dashboard Excel workbook (`Jobs Summary`, `All Candidates`)."""
    wb = Workbook()
    header_fill = PatternFill(start_color="1C1917", end_color="1C1917", fill_type="solid")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    sub_fill = PatternFill(start_color="F5F5F4", end_color="F5F5F4", fill_type="solid")
    body_font = Font(name="Calibri", size=10, color="1C1917")
    bold_font = Font(name="Calibri", size=10, bold=True, color="1C1917")
    wrap_top = Alignment(vertical="top", wrap_text=True)

    # Sheet 1: Jobs Summary
    ws_jobs = wb.active
    ws_jobs.title = "Jobs Summary"
    ws_jobs.freeze_panes = "A2"
    job_headers = [
        "Job Title",
        "Status",
        "Experience",
        "LinkedIn Post",
        "LinkedIn URL",
        "Resumes",
        "Shortlisted",
        "Pending / Review",
        "Rejected",
        "Avg Score",
        "Interviews Scheduled",
        "Interviews Done",
    ]
    ws_jobs.append(job_headers)
    for col_idx in range(1, len(job_headers) + 1):
        cell = ws_jobs.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    ws_jobs.row_dimensions[1].height = 24

    for j in jobs_summary:
        ws_jobs.append([
            j.get("title") or "",
            "Active" if j.get("is_active", True) else "Archived",
            j.get("experience_range") or "",
            "Posted" if j.get("linkedin_post_url") else "Not Posted",
            j.get("linkedin_post_url") or "",
            j.get("resumes", 0),
            j.get("shortlisted", 0),
            j.get("pending", 0),
            j.get("rejected", 0),
            j.get("avg_score", 0),
            j.get("interviews_scheduled", 0),
            j.get("interviews_done", 0),
        ])
        r_idx = ws_jobs.max_row
        for c_idx in range(1, len(job_headers) + 1):
            cell = ws_jobs.cell(row=r_idx, column=c_idx)
            cell.font = bold_font if c_idx == 1 else body_font
            cell.alignment = wrap_top
            if r_idx % 2 == 1:
                cell.fill = sub_fill

    for idx, w in enumerate([28, 12, 16, 14, 34, 11, 12, 16, 11, 11, 19, 16], start=1):
        ws_jobs.column_dimensions[get_column_letter(idx)].width = w

    # Sheet 2: All Candidates across jobs
    ws_all = wb.create_sheet("All Candidates")
    ws_all.freeze_panes = "A2"
    all_headers = [
        "Job Title",
        "Candidate Name",
        "Email",
        "Phone",
        "Source",
        "Experience (Years)",
        "Overall Score",
        "AI Recommendation",
        "HR Status",
        "Matched Required Skills",
        "Missing Required Skills",
        "Interview Status",
        "Scheduled Start",
        "HR Notes",
        "AI Summary",
    ]
    ws_all.append(all_headers)
    for col_idx in range(1, len(all_headers) + 1):
        cell = ws_all.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    ws_all.row_dimensions[1].height = 24

    for cand in candidates:
        ev = cand.get("evaluation") or {}
        stage = cand.get("stage") or {}
        ws_all.append([
            cand.get("job_title") or "",
            cand.get("name") or "Unknown Candidate",
            cand.get("email") or "",
            cand.get("phone") or "",
            str(cand.get("source_type") or "").upper(),
            cand.get("experience_years") if cand.get("experience_years") is not None else "",
            ev.get("overall_score") if ev else "",
            str(ev.get("ai_recommendation") or "pending").replace("_", " ").title(),
            str(ev.get("hr_status") or "pending_approval").replace("_", " ").title(),
            _join_list(ev.get("matched_required_skills")),
            _join_list(ev.get("missing_required_skills")),
            _format_interview_status(stage.get("interview_status")),
            stage.get("scheduled_start") or "",
            ev.get("hr_notes") or "",
            ev.get("summary") or "",
        ])
        r_idx = ws_all.max_row
        for c_idx in range(1, len(all_headers) + 1):
            cell = ws_all.cell(row=r_idx, column=c_idx)
            cell.font = bold_font if c_idx in (1, 2, 7) else body_font
            cell.alignment = wrap_top
            if r_idx % 2 == 1:
                cell.fill = sub_fill

    for idx, w in enumerate([26, 24, 26, 16, 10, 14, 13, 18, 18, 28, 26, 16, 22, 28, 42], start=1):
        ws_all.column_dimensions[get_column_letter(idx)].width = w

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Pure-Python PDF 1.4 Generator (1-Page Candidate Scorecard Dossiers)
# ---------------------------------------------------------------------------

_CHAR_TRANSLATION = str.maketrans({
    "\u2013": "-",
    "\u2014": "-",
    "\u2018": "'",
    "\u2019": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u2022": "*",
    "\u2026": "...",
    "\u00a0": " ",
    "\u20b9": "Rs.",
    "\u2192": "->",
})


def _pdf_safe(text: Any) -> str:
    cleaned = str(text or "").translate(_CHAR_TRANSLATION)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned.encode("latin-1", errors="replace").decode("latin-1")


def _pdf_escape(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace("(", "\\(")
        .replace(")", "\\)")
    )


def _approx_text_width(text: str, font_size: float, bold: bool = False) -> float:
    scale = 0.56 if bold else 0.52
    wide_chars = sum(1 for ch in text if ch in "MW@#%&")
    narrow_chars = sum(1 for ch in text if ch in "ilI.,:;!'|()[] ")
    avg_chars = len(text) - wide_chars - narrow_chars
    units = avg_chars * scale + wide_chars * (scale + 0.25) + narrow_chars * 0.28
    return units * font_size


def _wrap_text(
    text: str,
    max_width: float,
    font_size: float,
    bold: bool = False,
    max_lines: int | None = None,
) -> list[str]:
    safe = _pdf_safe(text)
    if not safe:
        return []
    words = safe.split(" ")
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = word if not current else f"{current} {word}"
        if _approx_text_width(candidate, font_size, bold=bold) <= max_width:
            current = candidate
        else:
            if current:
                lines.append(current)
                current = word
            else:
                # Break oversized single token.
                chunk = word
                while chunk and _approx_text_width(chunk, font_size, bold=bold) > max_width:
                    cut = max(8, int(len(chunk) * max_width / max(_approx_text_width(chunk, font_size, bold=bold), 1.0)))
                    lines.append(chunk[:cut])
                    chunk = chunk[cut:]
                current = chunk
        if max_lines and len(lines) >= max_lines:
            break
    if current and (not max_lines or len(lines) < max_lines):
        lines.append(current)
    elif max_lines and len(lines) == max_lines and current:
        last = lines[-1]
        if len(last) > 4:
            lines[-1] = last[:-3].rstrip() + "..."
    return lines


class _PageCanvas:
    """Lightweight US Letter PDF drawing canvas (612 x 792 pt)."""

    WIDTH = 612.0
    HEIGHT = 792.0

    def __init__(self) -> None:
        self.ops: list[str] = []

    def rect(
        self,
        x: float,
        y: float,
        w: float,
        h: float,
        fill_rgb: tuple[float, float, float] | None = None,
        stroke_rgb: tuple[float, float, float] | None = None,
        line_width: float = 0.75,
    ) -> None:
        if fill_rgb is None and stroke_rgb is None:
            return
        parts: list[str] = ["q"]
        if fill_rgb is not None:
            parts.append(f"{fill_rgb[0]:.3f} {fill_rgb[1]:.3f} {fill_rgb[2]:.3f} rg")
        if stroke_rgb is not None:
            parts.append(f"{line_width:.2f} w")
            parts.append(f"{stroke_rgb[0]:.3f} {stroke_rgb[1]:.3f} {stroke_rgb[2]:.3f} RG")
        parts.append(f"{x:.2f} {y:.2f} {w:.2f} {h:.2f} re")
        if fill_rgb is not None and stroke_rgb is not None:
            parts.append("B")
        elif fill_rgb is not None:
            parts.append("f")
        else:
            parts.append("S")
        parts.append("Q")
        self.ops.append("\n".join(parts))

    def line(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        rgb: tuple[float, float, float] = (0.85, 0.84, 0.82),
        line_width: float = 0.6,
    ) -> None:
        self.ops.append(
            f"q {line_width:.2f} w {rgb[0]:.3f} {rgb[1]:.3f} {rgb[2]:.3f} RG "
            f"{x1:.2f} {y1:.2f} m {x2:.2f} {y2:.2f} l S Q"
        )

    def text(
        self,
        x: float,
        y: float,
        value: str,
        size: float = 9.5,
        bold: bool = False,
        rgb: tuple[float, float, float] = (0.11, 0.10, 0.09),
    ) -> None:
        font_tag = "/F2" if bold else "/F1"
        safe = _pdf_escape(_pdf_safe(value))
        if not safe:
            return
        self.ops.append(
            f"BT {font_tag} {size:.2f} Tf {rgb[0]:.3f} {rgb[1]:.3f} {rgb[2]:.3f} rg "
            f"1 0 0 1 {x:.2f} {y:.2f} Tm ({safe}) Tj ET"
        )

    def render_bytes(self) -> bytes:
        raw = "\n".join(self.ops).encode("latin-1", errors="replace")
        return zlib.compress(raw)


def _status_rgb(hr_status: str) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    norm = (hr_status or "").lower()
    if norm in ("approved", "shortlisted"):
        return (0.86, 0.96, 0.90), (0.04, 0.42, 0.24)
    if norm == "rejected":
        return (0.99, 0.89, 0.90), (0.68, 0.11, 0.18)
    if norm == "deleted":
        return (0.91, 0.90, 0.89), (0.35, 0.33, 0.31)
    return (0.99, 0.95, 0.84), (0.58, 0.36, 0.05)


def _draw_candidate_dossier_page(
    job: dict[str, Any],
    cand: dict[str, Any],
    page_num: int,
    total_pages: int,
) -> _PageCanvas:
    c = _PageCanvas()
    margin = 36.0
    content_w = c.WIDTH - 2 * margin  # 540 pt
    ev = cand.get("evaluation") or {}
    stage = cand.get("stage") or {}

    dark = (0.11, 0.10, 0.09)
    muted = (0.38, 0.36, 0.34)
    light_bg = (0.98, 0.975, 0.97)
    border = (0.86, 0.85, 0.83)
    emerald = (0.05, 0.47, 0.28)
    rose = (0.72, 0.14, 0.22)

    # 1. Header Banner (top 94 pt)
    banner_h = 92.0
    banner_y = c.HEIGHT - margin - banner_h
    c.rect(margin, banner_y, content_w, banner_h, fill_rgb=(0.11, 0.10, 0.09))

    name = str(cand.get("name") or "Unknown Candidate")
    job_title = str(job.get("title") or "Recruitment Role")
    c.text(margin + 16, banner_y + banner_h - 24, name[:52], size=15.5, bold=True, rgb=(1.0, 1.0, 1.0))
    c.text(margin + 16, banner_y + banner_h - 40, f"Role: {job_title[:68]}", size=9.5, bold=False, rgb=(0.86, 0.85, 0.83))

    contact_parts = [
        cand.get("email") or "No email",
        cand.get("phone") or "No phone",
        f"Source: {str(cand.get('source_type') or 'upload').upper()}",
        f"Exp: {cand.get('experience_years') if cand.get('experience_years') is not None else 'N/A'} yrs",
    ]
    contact_line = "  |  ".join(str(p) for p in contact_parts)
    c.text(margin + 16, banner_y + banner_h - 58, contact_line[:92], size=8.5, rgb=(0.82, 0.81, 0.79))

    hr_status = str(ev.get("hr_status") or "pending_approval")
    ai_rec = str(ev.get("ai_recommendation") or "review_required").replace("_", " ").title()
    pill_bg, pill_fg = _status_rgb(hr_status)
    c.rect(margin + 16, banner_y + 11, 140, 16, fill_rgb=pill_bg)
    c.text(margin + 22, banner_y + 16, f"HR: {hr_status.replace('_', ' ').title()}", size=8.0, bold=True, rgb=pill_fg)

    grounded_label = "Groundedness: Verified" if ev.get("groundedness_passed", True) else "Groundedness: Check"
    c.text(margin + 166, banner_y + 16, f"AI Rec: {ai_rec}   |   {grounded_label}", size=8.0, rgb=(0.86, 0.85, 0.83))

    # Score badge box on right of banner
    score_box_w = 88.0
    score_box_x = margin + content_w - score_box_w - 14
    score_box_y = banner_y + 14
    c.rect(score_box_x, score_box_y, score_box_w, 64, fill_rgb=(0.98, 0.98, 0.97))
    score_val = ev.get("overall_score") if ev else 0
    c.text(score_box_x + 18, score_box_y + 30, f"{score_val}", size=22.0, bold=True, rgb=dark)
    c.text(score_box_x + 50, score_box_y + 32, "/100", size=9.5, rgb=muted)
    c.text(score_box_x + 14, score_box_y + 12, "AI SCORE", size=7.5, bold=True, rgb=muted)

    y = banner_y - 12

    def draw_section_title(title: str, cur_y: float) -> float:
        c.text(margin, cur_y, title.upper(), size=8.5, bold=True, rgb=muted)
        c.line(margin, cur_y - 4, margin + content_w, cur_y - 4, rgb=border)
        return cur_y - 15

    # 2. AI Executive Summary
    y = draw_section_title("AI Evaluation Summary", y)
    summary_lines = _wrap_text(
        ev.get("summary") or "No AI evaluation summary available yet.",
        content_w - 16,
        size := 8.8,
        max_lines=4,
    )
    box_h = max(24.0, len(summary_lines) * 12.0 + 10.0)
    c.rect(margin, y - box_h + 9, content_w, box_h, fill_rgb=light_bg, stroke_rgb=border)
    line_y = y - 2
    for ln in summary_lines:
        c.text(margin + 8, line_y, ln, size=size, rgb=dark)
        line_y -= 12.0
    y = y - box_h - 8

    # 3. Skills Match Matrix
    y = draw_section_title("Skills Coverage & Match", y)
    req_matched = _join_list(ev.get("matched_required_skills")) or "None"
    req_missing = _join_list(ev.get("missing_required_skills")) or "None"
    opt_matched = _join_list(ev.get("matched_optional_skills")) or "None"
    all_skills = _join_list(cand.get("skills")) or "None extracted"

    skill_rows = [
        ("Matched Required:", req_matched, emerald),
        ("Missing Required:", req_missing, rose),
        ("Matched Optional:", opt_matched, dark),
        ("Extracted Skills:", all_skills, muted),
    ]
    for label, val, val_rgb in skill_rows:
        wrapped = _wrap_text(val, content_w - 110, 8.3, max_lines=2) or ["None"]
        c.text(margin + 2, y, label, size=8.3, bold=True, rgb=dark)
        for idx, ln in enumerate(wrapped):
            c.text(margin + 105, y - idx * 11.0, ln, size=8.3, rgb=val_rgb)
        y -= max(12.5, len(wrapped) * 11.0 + 2.0)
    y -= 6

    # 4. Weighted Rubric Breakdown Table
    y = draw_section_title("Rubric Breakdown & Evidence", y)
    col1_w, col2_w, col3_w = 112.0, 48.0, content_w - 160.0
    header_h = 17.0
    c.rect(margin, y - header_h + 10, content_w, header_h, fill_rgb=(0.93, 0.92, 0.90), stroke_rgb=border)
    c.text(margin + 6, y - 2, "Criterion", size=8.2, bold=True, rgb=dark)
    c.text(margin + col1_w + 6, y - 2, "Score", size=8.2, bold=True, rgb=dark)
    c.text(margin + col1_w + col2_w + 6, y - 2, "Evidence & Gaps", size=8.2, bold=True, rgb=dark)
    y -= header_h

    breakdown = ev.get("criteria_breakdown") or []
    # Budget bottom space (>= 215 pt needed for Profile Snapshot + HR/Interview Notes + Footer)
    min_y_after_table = 232.0
    if not breakdown:
        c.rect(margin, y - 18 + 10, content_w, 18, stroke_rgb=border)
        c.text(margin + 6, y - 2, "No rubric breakdown recorded.", size=8.2, rgb=muted)
        y -= 20
    else:
        for item in breakdown[:7]:
            crit_lines = _wrap_text(item.get("criterion") or "-", col1_w - 10, 8.0, bold=True, max_lines=2) or ["-"]
            sc_str = f"{item.get('score', 0)}/{item.get('max_score', 0)}"
            ev_parts = []
            if item.get("evidence"):
                ev_parts.append(str(item["evidence"]))
            if item.get("missing"):
                ev_parts.append(f"Gap: {item['missing']}")
            ev_text = " | ".join(ev_parts) or "No evidence recorded."
            ev_lines = _wrap_text(ev_text, col3_w - 10, 7.8, max_lines=2) or ["-"]
            row_lines = max(len(crit_lines), len(ev_lines))
            row_h = max(17.0, row_lines * 10.5 + 6.0)
            if y - row_h < min_y_after_table:
                break
            c.rect(margin, y - row_h + 10, content_w, row_h, stroke_rgb=border)
            for idx, ln in enumerate(crit_lines):
                c.text(margin + 6, y - 1 - idx * 10.5, ln, size=8.0, bold=True, rgb=dark)
            c.text(margin + col1_w + 6, y - 1, sc_str, size=8.0, bold=True, rgb=dark)
            for idx, ln in enumerate(ev_lines):
                c.text(margin + col1_w + col2_w + 6, y - 1 - idx * 10.5, ln, size=7.8, rgb=muted)
            y -= row_h
    y -= 10

    # 5. Candidate Profile Snapshot
    y = draw_section_title("Profile Snapshot", y)
    exp_lines = _wrap_text(cand.get("experience_summary") or "Not specified", content_w - 86, 8.1, max_lines=2) or ["Not specified"]
    edu_text = _join_list(cand.get("education"), " | ") or "Not specified"
    proj_text = _join_list(cand.get("projects"), " | ") or "Not specified"
    cert_text = _join_list(cand.get("certifications"), " | ") or "None"
    profile_rows = [
        ("Experience:", exp_lines),
        ("Education:", _wrap_text(edu_text, content_w - 86, 8.1, max_lines=2) or ["Not specified"]),
        ("Projects:", _wrap_text(proj_text, content_w - 86, 8.1, max_lines=2) or ["Not specified"]),
        ("Certifications:", _wrap_text(cert_text, content_w - 86, 8.1, max_lines=1) or ["None"]),
    ]
    for label, lines in profile_rows:
        if y < 125.0:
            break
        c.text(margin + 2, y, label, size=8.1, bold=True, rgb=dark)
        for idx, ln in enumerate(lines):
            c.text(margin + 82, y - idx * 10.5, ln, size=8.1, rgb=muted)
        y -= max(12.0, len(lines) * 10.5 + 2.0)
    y -= 6

    # 6. HR & Interview Lifecycle Notes
    y = draw_section_title("HR Review, Call & Interview Notes", y)
    hr_notes = ev.get("hr_notes") or "No HR review notes recorded."
    call_status = str(stage.get("call_status") or "not_yet_called").replace("_", " ").title()
    call_notes = stage.get("call_notes") or "None"
    int_status = _format_interview_status(stage.get("interview_status"))
    sched = stage.get("scheduled_start") or "Not scheduled"
    meet_link = stage.get("meet_url") or stage.get("calendar_event_url") or "None"

    lifecycle_lines = [
        f"HR Decision: {hr_status.replace('_', ' ').title()}   |   HR Notes: {hr_notes}",
        f"Call Status: {call_status}   |   Call Notes: {call_notes}",
        f"Interview Status: {int_status}   |   Slot: {sched}",
        f"Meeting / Calendar Link: {meet_link}",
    ]
    card_lines: list[str] = []
    for item in lifecycle_lines:
        card_lines.extend(_wrap_text(item, content_w - 16, 8.0, max_lines=2))
    card_h = max(38.0, min(72.0, len(card_lines) * 10.5 + 10.0))
    c.rect(margin, max(44.0, y - card_h + 9), content_w, card_h, fill_rgb=light_bg, stroke_rgb=border)
    ly = y - 1
    for ln in card_lines[:6]:
        if ly < 48.0:
            break
        c.text(margin + 8, ly, ln, size=8.0, rgb=dark)
        ly -= 10.5

    # Footer
    c.line(margin, 34.0, margin + content_w, 34.0, rgb=border)
    c.text(
        margin,
        22.0,
        "Enterprise AI Talent  |  Confidential Candidate Scorecard (Zero Raw Resume Retention)",
        size=7.5,
        rgb=muted,
    )
    c.text(
        margin + content_w - 58,
        22.0,
        f"Page {page_num} of {total_pages}",
        size=7.5,
        bold=True,
        rgb=muted,
    )
    return c


def build_candidate_scorecards_pdf(
    job: dict[str, Any],
    candidates: list[dict[str, Any]],
) -> bytes:
    """Build a valid multi-page PDF with exactly 1 structured scorecard dossier page per candidate."""
    if not candidates:
        c = _PageCanvas()
        c.rect(36, 680, 540, 72, fill_rgb=(0.11, 0.10, 0.09))
        c.text(52, 722, f"Job: {job.get('title') or 'Recruitment Role'}", size=14, bold=True, rgb=(1.0, 1.0, 1.0))
        c.text(52, 700, "No candidates match the selected filter.", size=10, rgb=(0.86, 0.85, 0.83))
        pages = [c]
    else:
        total = len(candidates)
        pages = [
            _draw_candidate_dossier_page(job, cand, idx, total)
            for idx, cand in enumerate(candidates, start=1)
        ]

    # Assemble PDF 1.4 objects cleanly with exact xref offsets.
    objects: list[bytes] = []

    def add_obj(data: bytes | str) -> int:
        raw = data.encode("latin-1") if isinstance(data, str) else data
        objects.append(raw)
        return len(objects)

    catalog_id = add_obj("<< /Type /Catalog /Pages 2 0 R >>")
    pages_placeholder_idx = len(objects)
    objects.append(b"")  # 2 0 obj placeholder
    font1_id = add_obj("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    font2_id = add_obj("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")

    page_ids: list[int] = []
    for canvas in pages:
        compressed = canvas.render_bytes()
        stream_header = f"<< /Length {len(compressed)} /Filter /FlateDecode >>\nstream\n".encode("latin-1")
        stream_footer = b"\nendstream"
        content_id = add_obj(stream_header + compressed + stream_footer)
        page_id = add_obj(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 {font1_id} 0 R /F2 {font2_id} 0 R >> >> "
            f"/Contents {content_id} 0 R >>"
        )
        page_ids.append(page_id)

    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[pages_placeholder_idx] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("latin-1")
    assert catalog_id == 1

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = [0]
    for obj_num, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{obj_num} 0 obj\n".encode("latin-1"))
        out.extend(body)
        out.extend(b"\nendobj\n")

    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("latin-1"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("latin-1")
    )
    return bytes(out)
