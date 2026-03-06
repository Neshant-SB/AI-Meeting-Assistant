"""
utils.py — IndicMeet AI Client Utilities

Helper functions for formatting, colours, PDF generation, and Tamil detection.
"""
from __future__ import annotations

import io
import re
from datetime import datetime
from typing import Any
from pathlib import Path

# ── Timestamp formatting ────────────────────────────────────────────────────

def format_timestamp(ts: str | None, mode: str = "time") -> str:
    """
    Format an ISO 8601 timestamp string.
    mode = 'time'  → '14:32:07'
    mode = 'short' → '06 Mar 14:32'
    mode = 'full'  → '2026-03-06 14:32:07'
    """
    if not ts:
        return "-"
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        if mode == "time":
            return dt.strftime("%H:%M:%S")
        elif mode == "short":
            return dt.strftime("%d %b %H:%M")
        else:
            return dt.strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return ts[:19] if ts else "-"


def duration_label(start: str | None, end: str | None) -> str:
    """Return 'X min Y sec' between two ISO timestamps."""
    if not start:
        return "-"
    try:
        s = datetime.fromisoformat(start.replace("Z", "+00:00"))
        e = datetime.fromisoformat((end or datetime.utcnow().isoformat()).replace("Z", "+00:00"))
        secs = int((e - s).total_seconds())
        return f"{secs // 60}m {secs % 60}s"
    except Exception:
        return "-"


# ── Speaker colours ─────────────────────────────────────────────────────────

_SPEAKER_PALETTE = [
    "#7C3AED",  # violet
    "#059669",  # emerald
    "#D97706",  # amber
    "#DB2777",  # pink
    "#2563EB",  # blue
    "#DC2626",  # red
    "#0891B2",  # cyan
    "#65A30D",  # lime
]

_speaker_color_cache: dict[str, str] = {}


def speaker_color(speaker_name: str | None) -> str:
    """Return a deterministic colour for a speaker name."""
    name = speaker_name or "Unknown"
    if name not in _speaker_color_cache:
        idx = len(_speaker_color_cache) % len(_SPEAKER_PALETTE)
        _speaker_color_cache[name] = _SPEAKER_PALETTE[idx]
    return _speaker_color_cache[name]


def speaker_initials(name: str | None) -> str:
    """'Karthik Rajan' → 'KR'"""
    if not name:
        return "?"
    parts = name.strip().split()
    return "".join(p[0].upper() for p in parts[:2])


# ── Language detection ──────────────────────────────────────────────────────

_TAMIL_BLOCK = re.compile(r"[\u0B80-\u0BFF]")  # Tamil Unicode block


def has_tamil_script(text: str) -> bool:
    """Return True if the text contains Tamil-script characters."""
    return bool(_TAMIL_BLOCK.search(text))


def language_badge(text: str) -> str:
    """Return emoji + label for detected language in a segment."""
    if has_tamil_script(text):
        return "🔤 Tamil"
    # Rough heuristic: if there are common Tamil-transliterated words
    tamil_roots = {"romba", "enna", "nalla", "illa", "aachu", "sollu", "paarunga", "pannunga",
                   "vararu", "poitu", "naan", "neenga", "avanga", "apdi", "ithu", "idhu"}
    lower = text.lower()
    if any(word in lower for word in tamil_roots):
        return "🔤 Tamil-English"
    return "🔤 English"


# ── PDF MoM generation ──────────────────────────────────────────────────────

def _clean_for_pdf(text: Any) -> str:
    """Clean text for FPDF's default Helvetica font (Latin-1)."""
    if text is None:
        return ""
    if not isinstance(text, str):
        text = str(text)
    # Replace common typographic characters with ASCII
    text = text.replace("—", "-").replace("…", "...").replace("’", "'").replace("‘", "'")
    text = text.replace("“", '"').replace("”", '"').replace("–", "-")
    # Return directly, NotoSansTamil will handle Unicode now
    return text


def generate_pdf_mom(mom: dict[str, Any]) -> bytes:
    """Generate a PDF Minutes of Meeting from the MoM dict returned by the API."""
    try:
        from fpdf import FPDF
    except ImportError:
        return b""

    # Register Unicode font for Tamil support
    pdf = FPDF()
    pdf.add_page()
    font_regular = "Helvetica"
    font_bold = "Helvetica"
    has_indic_font = False
    
    font_path = Path(__file__).parent / "NotoSansTamil-Regular.ttf"
    if font_path.exists():
        try:
            pdf.add_font("NotoSansTamil", "", str(font_path), uni=True)
            font_regular = "NotoSansTamil"
            font_bold = "NotoSansTamil"  # We don't have bold, use regular
            has_indic_font = True
        except Exception as e:
            # Fallback
            pass
            
    def _cf(val: str) -> str:
        """Clean for PDF, keeping Unicode if indic font is loaded."""
        cleaned = _clean_for_pdf(val)
        if not has_indic_font:
            # Strip non-latin characters so helvetica doesn't crash FPDF
            cleaned = cleaned.encode('latin-1', 'ignore').decode('latin-1')
        # Prevent fpdf2 crash on excessively long words by forcing a space
        words = []
        for w in cleaned.split():
            if len(w) > 70:
                words.append(" ".join(w[i:i+70] for i in range(0, len(w), 70)))
            else:
                words.append(w)
        return " ".join(words)

    # Title
    pdf.set_font(font_bold, "B", 22)
    pdf.cell(0, 12, _cf("Minutes of Meeting"), ln=True, align="C")
    pdf.set_font(font_bold, "B", 14)
    pdf.cell(0, 8, _cf(mom.get("title", "Meeting")), ln=True, align="C")

    # Meta
    pdf.set_font(font_regular, "", 10)
    pdf.set_text_color(120, 120, 140)
    _dur = mom.get("duration_minutes")
    _dur_label = f"{_dur:.0f} min" if _dur else "-"
    meta = (
        f"Date: {mom.get('date', '-')}  |  "
        f"Language: {mom.get('language', '-')}  |  "
        f"Duration: {_dur_label}"
    )
    pdf.cell(0, 7, _cf(meta), ln=True, align="C")
    pdf.set_text_color(0, 0, 0)
    pdf.ln(4)

    # Participants
    _pdf_section(pdf, "Participants", font_bold, has_indic_font)
    names = mom.get("participants") or []
    pdf.set_font(font_regular, "", 11)
    pdf.multi_cell(0, 7, _cf(", ".join(names) if names else "-"))
    pdf.ln(3)

    # Summary
    _pdf_section(pdf, "Summary", font_bold, has_indic_font)
    pdf.set_font(font_regular, "", 11)
    pdf.multi_cell(0, 7, _cf(mom.get("summary") or "No summary available."))
    pdf.ln(3)

    # Action items
    _pdf_section(pdf, "Action Items", font_bold, has_indic_font)
    pdf.set_font(font_regular, "", 11)
    items = mom.get("action_items") or []
    if items:
        for i, item in enumerate(items, 1):
            desc = item.get("description", "")
            assignee = item.get("assignee") or "Unassigned"
            due = item.get("due_date") or ""
            line = f"{i}. {desc}  [{assignee}]" + (f"  - Due: {due}" if due else "")
            pdf.multi_cell(0, 7, _cf(line))
    else:
        pdf.cell(0, 7, _cf("No action items recorded."), ln=True)
    pdf.ln(3)

    # Decisions
    _pdf_section(pdf, "Key Decisions", font_bold, has_indic_font)
    pdf.set_font(font_regular, "", 11)
    decisions = mom.get("decisions") or []
    if decisions:
        for i, d in enumerate(decisions, 1):
            text = d.get("decision") or d.get("description") or str(d)
            pdf.multi_cell(0, 7, _cf(f"{i}. {text}"))
    else:
        pdf.cell(0, 7, _cf("No key decisions recorded."), ln=True)
    pdf.ln(3)

    # Transcript
    _pdf_section(pdf, "Full Transcript", font_bold, has_indic_font)
    transcript = mom.get("transcript") or []
    for seg in transcript:
        speaker = seg.get("speaker") or "Unknown"
        text = seg.get("text", "")
        ts = seg.get("timestamp", "")
        ts_label = format_timestamp(ts, mode="time") if ts else ""
        pdf.set_font(font_bold, "B", 10)
        pdf.cell(0, 6, _cf(f"[{ts_label}] {speaker}"), ln=True)
        pdf.set_font(font_regular, "", 10)
        pdf.multi_cell(0, 6, _cf(text))
        pdf.ln(1)

    # Footer
    pdf.set_y(-15)
    pdf.set_font("Helvetica", "I", 8)  # standard is fine for footer
    pdf.set_text_color(150, 150, 170)
    pdf.cell(0, 10, f"Generated by IndicMeet AI  |  Meeting ID: {mom.get('meeting_id', '')}", align="C")

    # In newer fpdf2 versions, output() returns a bytearray, which Streamlit rejects.
    pdf_bytes = pdf.output()
    return bytes(pdf_bytes) if isinstance(pdf_bytes, bytearray) else pdf_bytes


def _pdf_section(pdf: Any, title: str, font_bold: str = "Helvetica", has_indic_font: bool = False) -> None:
    """Helper to add a section header in FPDF."""
    pdf.set_font(font_bold, size=14)
    if font_bold == "Helvetica":
        pdf.set_font(font_bold, "B", 14)
    pdf.set_text_color(60, 60, 180)
    pdf.cell(0, 10, title, ln=True)
    pdf.set_text_color(0, 0, 0)
    pdf.ln(2)


# ── Misc helpers ────────────────────────────────────────────────────────────

def trunc(text: str, max_len: int = 80) -> str:
    """Truncate long strings with ellipsis."""
    return text if len(text) <= max_len else text[:max_len - 1] + "…"


def meeting_id_display(mid: str) -> str:
    """Format 'ABCDEF' → 'ABC-DEF' for readability."""
    mid = mid.upper()
    if len(mid) >= 6:
        return f"{mid[:3]}-{mid[3:6]}{mid[6:]}"
    return mid
