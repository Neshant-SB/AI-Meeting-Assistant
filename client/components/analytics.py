"""
components/analytics.py — Meeting Analytics Charts

Renders Plotly charts for speaker talk time, language distribution,
and transcript timeline.
"""
from __future__ import annotations

from typing import Any
import re

import streamlit as st
import pandas as pd

try:
    import plotly.express as px
    import plotly.graph_objects as go
    _PLOTLY = True
except ImportError:
    _PLOTLY = False

from utils import speaker_color, has_tamil_script


def render_analytics(segments: list[dict[str, Any]], participants: list[dict[str, Any]]) -> None:
    """Main analytics panel — renders all charts."""
    if not _PLOTLY:
        st.warning("Install `plotly` and `pandas` for analytics.")
def render_analytics(segments: list[dict], participants: list[dict]) -> None:
    """Render the dashboard analytics tab (metrics & charts)."""
    if not segments:
        st.info("Analytics will appear after the first few audio segments.")
        return

    # 1. Gather stats
    speaker_words: dict[str, int] = {}
    
    rows = []
    
    for seg in segments:
        speaker = seg.get("speaker_name") or seg.get("speaker_label") or "Unknown"
        text = seg.get("text", "")
        words = len(text.split())
        speaker_words[speaker] = speaker_words.get(speaker, 0) + words
            
        rows.append({
            "speaker": speaker,
            "words": words,
            "timestamp": seg.get("timestamp"),
        })

    df = pd.DataFrame(rows)

    # 3. Charts side-by-side
    st.markdown("<br/>", unsafe_allow_html=True)
    c1, c2 = st.columns(2)
    
    with c1:
        _speaker_pie(speaker_words)
    with c2:
        _word_timeline(df)
    st.markdown("<br>", unsafe_allow_html=True)
    _summary_metrics(segments, speaker_words)


# ── Individual charts ────────────────────────────────────────────────────────

def _speaker_pie(speaker_words: dict[str, int]) -> None:
    st.subheader("🗣️ Talk Time")
    labels = list(speaker_words.keys())
    values = list(speaker_words.values())
    colors = [speaker_color(name) for name in labels]

    fig = go.Figure(
        go.Pie(
            labels=labels,
            values=values,
            marker_colors=colors,
            hole=0.55,
            textinfo="label+percent",
            textfont_size=13,
            hovertemplate="%{label}: %{value} words (%{percent})<extra></extra>",
        )
    )
    fig.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        margin=dict(l=10, r=10, t=10, b=10),
        showlegend=False,
        font_color="#E8EAFF",
        height=280,
    )
    st.plotly_chart(fig, width="stretch")


def _word_timeline(df: pd.DataFrame) -> None:
    st.subheader("📈 Words per Segment (by Speaker)")
    if df.empty:
        return
    speakers = df["speaker"].unique().tolist()
    colors = {s: speaker_color(s) for s in speakers}

    fig = go.Figure()
    for speaker in speakers:
        sdf = df[df["speaker"] == speaker].reset_index(drop=True)
        fig.add_trace(go.Scatter(
            x=sdf.index,
            y=sdf["words"],
            mode="lines+markers",
            name=speaker,
            line=dict(color=colors[speaker], width=2),
            marker=dict(size=5),
            hovertemplate=f"<b>{speaker}</b><br>Segment %{{x}}: %{{y}} words<extra></extra>",
        ))

    fig.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font_color="#E8EAFF",
        margin=dict(l=10, r=10, t=10, b=10),
        height=220,
        legend=dict(orientation="h", yanchor="bottom", y=1.02),
        xaxis=dict(title="Segment #", gridcolor="rgba(255,255,255,0.06)"),
        yaxis=dict(title="Words", gridcolor="rgba(255,255,255,0.06)"),
        hovermode="x unified",
    )
    st.plotly_chart(fig, width="stretch")


def _summary_metrics(
    segments: list[dict],
    speaker_words: dict[str, int],
) -> None:
    total_words = sum(speaker_words.values())
    total_segs = len(segments)
    top_speaker = max(speaker_words, key=speaker_words.get) if speaker_words else "—"

    cols = st.columns(3)
    with cols[0]:
        st.markdown(
            f'<div class="metric-card"><div class="metric-value">{total_segs}</div>'
            f'<div class="metric-label">Total Segments</div></div>',
            unsafe_allow_html=True,
        )
    with cols[1]:
        st.markdown(
            f'<div class="metric-card"><div class="metric-value">{total_words:,}</div>'
            f'<div class="metric-label">Total Words</div></div>',
            unsafe_allow_html=True,
        )
    with cols[2]:
        st.markdown(
            f'<div class="metric-card"><div class="metric-value" style="font-size:1.15rem;">{top_speaker}</div>'
            f'<div class="metric-label">Top Speaker</div></div>',
            unsafe_allow_html=True,
        )
