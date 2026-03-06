"""
components/transcript_view.py — Live Transcript Display

Renders colour-coded speaker bubbles with language detection badges.
Supports toggling between original language and English translation.
"""
from __future__ import annotations

import streamlit as st
from utils import format_timestamp, has_tamil_script, speaker_color, speaker_initials, language_badge


def render_transcript(segments: list[dict], max_height_px: int = 480, show_english: bool = False) -> None:
    """
    Render a scrollable, colour-coded transcript.

    Each segment dict should have:
        text, speaker_name, speaker_label, timestamp, language, english_text (optional)
    
    Args:
        segments: List of transcript segments
        max_height_px: Height of the scrollable container in pixels
        show_english: If True, show English translation; if False, show original language
    """
    if not segments:
        st.markdown(
            '<div class="glass-card" style="text-align:center;color:rgba(200,200,230,0.5);padding:2rem;">'
            '🎙️ Transcript will appear here as audio is processed…'
            '</div>',
            unsafe_allow_html=True,
        )
        return

    html_parts = [
        f'<div style="max-height:{max_height_px}px;overflow-y:auto;'
        'padding-right:4px;scrollbar-width:thin;'
        'scrollbar-color:rgba(124,58,237,0.5) transparent;">'
    ]

    for seg in segments:
        speaker = seg.get("speaker_name") or seg.get("speaker_label") or "Unknown"
        original_text = seg.get("text", "").strip()
        english_text = seg.get("english_text", "").strip() if seg.get("english_text") else None
        
        # Choose which text to display
        display_text = english_text if (show_english and english_text) else original_text
        
        ts = seg.get("timestamp") or ""
        lang = seg.get("language") or ""

        color = speaker_color(speaker)
        initials = speaker_initials(speaker)
        time_label = format_timestamp(ts, mode="time")

        # Build HTML for the bubble
        bubble_html = f"""
<div class="transcript-bubble">
    <div class="avatar" style="background:{color};">{initials}</div>
    <div class="bubble-body">
        <div class="bubble-meta">
            <strong style="color:{color};">{speaker}</strong>
            <span>{time_label}</span>
        </div>
        <div class="bubble-text">{_escape(display_text)}</div>
"""
        
        # Add note if showing English translation
        if show_english and english_text and original_text != english_text:
            bubble_html += f'        <div style="font-size:0.85em;color:rgba(200,200,230,0.7);margin-top:0.5rem;"><em>Translated from {lang}</em></div>\n'
        
        bubble_html += """    </div>
</div>
"""
        html_parts.append(bubble_html)

    html_parts.append("</div>")
    st.markdown("".join(html_parts), unsafe_allow_html=True)


def render_transcript_stats(segments: list[dict]) -> None:
    """Show quick stats above the transcript (speakers, total words)."""
    if not segments:
        return

    import re
    total = len(segments)
            
    speakers = {s.get("speaker_name") or s.get("speaker_label") or "Unknown" for s in segments}
    total_words = sum(len(s.get("text", "").split()) for s in segments)

    cols = st.columns(3)
    _stat_card(cols[0], str(total), "Segments")
    _stat_card(cols[1], str(len(speakers)), "Speakers")
    _stat_card(cols[2], f"{total_words:,}", "Words")


def _stat_card(col, value: str, label: str) -> None:
    with col:
        st.markdown(
            f'<div class="metric-card">'
            f'<div class="metric-value">{value}</div>'
            f'<div class="metric-label">{label}</div>'
            f'</div>',
            unsafe_allow_html=True,
        )


def _escape(text: str) -> str:
    """Minimal HTML escaping for safe injection into HTML."""
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )
