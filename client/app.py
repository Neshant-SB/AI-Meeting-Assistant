"""
app.py — IndicMeet AI Streamlit Frontend
=========================================
Entry point. Manages page routing via st.session_state["page"]:

  "login"   → Login / registration page
  "lobby"   → Create Meeting / Join Meeting
  "meeting" → Live meeting dashboard (host + participant views)
"""
from __future__ import annotations

import asyncio
import json
import sys
import threading
import time
from pathlib import Path
from typing import Any

import streamlit as st

# ── Path setup so local modules resolve ────────────────────────────────────
sys.path.insert(0, str(Path(__file__).parent))

# ── Page config MUST be the first Streamlit call ───────────────────────────
st.set_page_config(
    page_title="IndicMeet AI",
    page_icon="🎙️",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# ── Load + inject CSS ───────────────────────────────────────────────────────
_css_path = Path(__file__).parent / "style.css"
if _css_path.exists():
    st.markdown(f"<style>{_css_path.read_text(encoding='utf-8')}</style>", unsafe_allow_html=True)

# ── Local imports ───────────────────────────────────────────────────────────
import api_client
import utils
from config import settings
from components.transcript_view import render_transcript, render_transcript_stats
from components.analytics import render_analytics
from components.audio_recorder import render_audio_recorder, render_pronunciation_recorder


# ══════════════════════════════════════════════════════════════════════════════
# SESSION STATE HELPERS
# ══════════════════════════════════════════════════════════════════════════════

def _init_session() -> None:
    defaults = {
        "page": "login",
        "token": None,
        "user": {},           # {user_id, name, email}
        "meeting": {},        # full meeting dict from API
        "transcript": [],     # list of segment dicts
        "summary": "",
        "action_items": [],
        "decisions": [],
        "chat_history": [],   # [{role, content, sources}]
        "mom_data": None,
        "ws_connected": False,
        "ws_error": None,
        "chunk_upload_errors": 0,
        "chunks_uploaded": 0,
        "_pron_wav": None,
        "show_english_transcript": False,  # Toggle for English translation display
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v

    if "join" in st.query_params:
        st.session_state.auto_join_id = st.query_params["join"]
        st.query_params.clear()


def _go(page: str) -> None:
    st.session_state.page = page
    st.rerun()


# ══════════════════════════════════════════════════════════════════════════════
# WEBSOCKET THREAD
# ══════════════════════════════════════════════════════════════════════════════

def _ws_listener(meeting_id: str, token: str) -> None:
    """Background thread: listen to WebSocket and update session state."""
    import websockets

    ws_url = settings.ws_url(meeting_id, token)

    async def _run() -> None:
        try:
            async with websockets.connect(ws_url, ping_interval=20) as ws:
                st.session_state.ws_connected = True
                while True:
                    try:
                        raw = await asyncio.wait_for(ws.recv(), timeout=30)
                        data = json.loads(raw)
                        event = data.get("event", "")
                        payload = data.get("data", {})

                        if event == "transcript_segment":
                            st.session_state.transcript.append(payload)

                        elif event == "summary_update":
                            st.session_state.summary = payload.get("summary", "")

                        elif event == "action_items_update":
                            items = payload.get("items")
                            if items:
                                st.session_state.action_items = items

                        elif event == "meeting_ended":
                            meeting = st.session_state.meeting
                            if meeting:
                                meeting["status"] = "ended"
                            st.session_state.meeting = meeting

                        # ping-pong keepalive
                        await ws.send(json.dumps({"event": "ping"}))

                    except asyncio.TimeoutError:
                        await ws.send(json.dumps({"event": "ping"}))
                    except Exception:
                        break

        except Exception as exc:
            st.session_state.ws_connected = False
            st.session_state.ws_error = str(exc)

    asyncio.run(_run())


def _start_ws_thread(meeting_id: str, token: str) -> None:
    """Start the WebSocket listener once per meeting session."""
    key = f"_ws_thread_{meeting_id}"
    if not st.session_state.get(key):
        st.session_state[key] = True
        t = threading.Thread(
            target=_ws_listener,
            args=(meeting_id, token),
            daemon=True,
        )
        t.start()


# ══════════════════════════════════════════════════════════════════════════════
# PAGE: LOGIN
# ══════════════════════════════════════════════════════════════════════════════

def _page_login() -> None:
    # Server health chip
    health = api_client.health_check()
    server_ok = health is not None
    status_html = (
        '<span class="pill-live">Server Online</span>'
        if server_ok
        else '<span class="pill-ended">Server Offline</span>'
    )

    st.markdown(
        f"""
        <div class="indic-header">
            <h1>🎙️ IndicMeet AI</h1>
            <p>Multilingual Meeting Intelligence · Tamil-English Code-Mix Ready</p>
            <div style="margin-top:0.75rem;">{status_html}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if not server_ok:
        st.error(
            f"⚠️ Cannot reach the backend at **{settings.backend_url}**.  \n"
            "Please start the FastAPI server and reload this page."
        )
        if st.button("🔄 Retry Connection"):
            st.rerun()
        return

    _, col, _ = st.columns([1, 2, 1])
    with col:
        st.markdown("### Welcome — Sign In")
        st.caption("Your profile is created / updated on each sign-in.")

        with st.form("login_form", clear_on_submit=False):
            name = st.text_input(
                "Full Name",
                placeholder="e.g. Karthik Rajan",
                help="This name will appear in the transcript next to your speech.",
            )
            email = st.text_input(
                "Email",
                placeholder="karthik@example.com",
                help="Used as a unique identifier — not shared with other participants.",
            )

            st.markdown("---")
            st.markdown("**🎙️ Name Pronunciation** *(optional — helps speaker identification)*")
            st.caption("Record 5–10 seconds of you saying your name clearly.")
            pron_audio = st.audio_input(
                "Record pronunciation",
                key="pron_audio_input",
                label_visibility="collapsed",
            )

            submitted = st.form_submit_button(
                "✨ Sign In & Continue", use_container_width=True, type="primary"
            )

        if submitted:
            name = name.strip()
            email = email.strip()
            if not name:
                st.error("Please enter your full name.")
                return
            if not email or "@" not in email:
                st.error("Please enter a valid email address.")
                return

            pron_bytes = pron_audio.read() if pron_audio is not None else None

            with st.spinner("Signing in…"):
                try:
                    resp = api_client.login(name, email, pron_bytes)
                    st.session_state.token = resp["access_token"]
                    st.session_state.user = {
                        "user_id": resp["user_id"],
                        "name": resp["name"],
                        "email": resp["email"],
                        "has_pronunciation": resp.get("has_pronunciation", False),
                    }
                    _go("lobby")
                except Exception as exc:
                    st.error(f"Login failed: {exc}")


# ══════════════════════════════════════════════════════════════════════════════
# PAGE: LOBBY
# ══════════════════════════════════════════════════════════════════════════════

def _page_lobby() -> None:
    user = st.session_state.user

    # ── Sidebar ──────────────────────────────────────────────────────────────
    with st.sidebar:
        _render_user_card(user)
        st.markdown("---")
        if st.button("🚪 Sign Out", use_container_width=True):
            for k in list(st.session_state.keys()):
                del st.session_state[k]
            _go("login")

    # ── Auto Join Check ───────────────────────────────────────────────────────
    if "auto_join_id" in st.session_state:
        j_id = st.session_state.pop("auto_join_id")
        with st.spinner(f"Joining meeting {j_id}…"):
            try:
                meeting = api_client.join_meeting(st.session_state.token, j_id)
                st.session_state.meeting = meeting
                st.session_state.transcript = []
                st.session_state.summary = meeting.get("summary") or ""
                st.session_state.action_items = []
                st.session_state.chat_history = []
                _go("meeting")
                return
            except Exception as exc:
                st.error(f"Failed to auto-join meeting {j_id}: {exc}")

    # ── Header ────────────────────────────────────────────────────────────────
    st.markdown(
        """
        <div class="indic-header">
            <h1>🎙️ IndicMeet AI</h1>
            <p>Start a new meeting or join an existing one</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    col_create, col_join = st.columns(2, gap="large")

    # ── Create Meeting ────────────────────────────────────────────────────────
    with col_create:
        st.markdown("### 🆕 Create Meeting")
        st.markdown('<div class="glass-card">', unsafe_allow_html=True)

        c_title = st.text_input(
            "Meeting Title",
            placeholder="Q4 Planning · Sprint Review · Team Standup…",
            key="c_title",
        )
        c_lang = st.selectbox(
            "Primary Language",
            list(settings.languages.keys()),
            key="c_lang",
            help="Choose the dominant language. Tamil-English code-mix is best supported.",
        )

        if st.button("🚀 Start Live Meeting", type="primary", use_container_width=True):
            if not c_title.strip():
                st.error("Please enter a meeting title.")
            else:
                with st.spinner("Creating live meeting…"):
                    try:
                        lang_code = settings.languages[c_lang]
                        meeting = api_client.create_meeting(
                            st.session_state.token, c_title.strip(), lang_code
                        )
                        st.session_state.meeting = meeting
                        st.session_state.transcript = []
                        st.session_state.summary = meeting.get("summary") or ""
                        st.session_state.action_items = []
                        st.session_state.chat_history = []
                        _go("meeting")
                    except Exception as exc:
                        st.error(f"Failed to create meeting: {exc}")

        st.markdown("---")
        st.markdown("**📼 Or Create from Recording**")
        st.caption("Upload a pre-recorded meeting (Audio/Video). AI will process the whole file.")
        uploaded_media = st.file_uploader("Upload Audio/Video", type=["mp3", "mp4", "wav", "m4a", "webm", "ogg"], label_visibility="collapsed", key="lobby_media_uploader")
        
        if uploaded_media:
            if st.button("Upload & Create Meeting", use_container_width=True):
                if not c_title.strip():
                    st.error("Please enter a meeting title first.")
                else:
                    with st.spinner("Creating meeting & uploading pre-recorded media..."):
                        try:
                            # 1. Create the meeting
                            lang_code = settings.languages[c_lang]
                            meeting = api_client.create_meeting(
                                st.session_state.token, c_title.strip(), lang_code
                            )
                            st.session_state.meeting = meeting
                            st.session_state.transcript = []
                            st.session_state.summary = meeting.get("summary") or ""
                            st.session_state.action_items = []
                            st.session_state.chat_history = []
                            
                            # 2. Upload the file to that meeting
                            api_client.upload_prerecorded_media(
                                st.session_state.token, meeting["id"], uploaded_media.name, uploaded_media.read(), lang_code
                            )
                            st.success("Media uploaded! Transitioning to Meeting Dashboard...")
                            time.sleep(1)
                            _go("meeting")
                        except Exception as exc:
                            st.error(f"Failed to create from recording: {exc}")

        st.markdown("</div>", unsafe_allow_html=True)

        # Tamil-English highlight card
        st.markdown(
            """
            <div class="glass-card" style="border-left:4px solid #A855F7;margin-top:1rem;">
                <div style="font-size:0.85rem;color:rgba(200,200,230,0.8);">
                    <strong style="color:#C084FC;">🌐 Tamil-English Code-Mix</strong><br>
                    IndicMeet AI is optimised for Tamil-English code-switching — 
                    common in South Indian tech teams. Sarvam AI's STT natively 
                    handles mixed-language speech with high accuracy.
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    # ── Join Meeting ──────────────────────────────────────────────────────────
    with col_join:
        st.markdown("### 🔗 Join Meeting")
        st.markdown('<div class="glass-card">', unsafe_allow_html=True)

        j_id = st.text_input(
            "Meeting ID",
            placeholder="Enter 6-character Meeting ID",
            key="j_id",
            help="Ask the host for the Meeting ID shown on their dashboard.",
        ).upper().strip().replace("-", "")

        if st.button("🚪 Join Meeting", type="primary", use_container_width=True):
            if len(j_id) < 4:
                st.error("Please enter a valid Meeting ID.")
            else:
                with st.spinner("Joining meeting…"):
                    try:
                        meeting = api_client.join_meeting(st.session_state.token, j_id)
                        st.session_state.meeting = meeting
                        st.session_state.transcript = []
                        st.session_state.summary = meeting.get("summary") or ""
                        st.session_state.action_items = []
                        st.session_state.chat_history = []
                        _go("meeting")
                    except Exception as exc:
                        st.error(f"Failed to join: {exc}")

        st.markdown("</div>", unsafe_allow_html=True)

    # ── Past meetings ─────────────────────────────────────────────────────────
    st.markdown("### 📋 My Recent Meetings")
    try:
        meetings = api_client.list_my_meetings(st.session_state.token)
        if not meetings:
            st.caption("No meetings yet — create or join one above.")
        else:
            _render_meeting_table(meetings)
    except Exception:
        st.caption("Could not load meeting history.")


def _render_meeting_table(meetings: list[dict]) -> None:
    import pandas as pd

    rows = []
    for m in meetings:
        status_icon = "🟢" if m.get("status") == "active" else "⚫"
        rows.append({
            "": status_icon,
            "Title": m.get("title", "—"),
            "ID": utils.meeting_id_display(m.get("id", "")),
            "Language": m.get("language", "—"),
            "Date": utils.format_timestamp(m.get("created_at"), "short"),
            "Participants": m.get("participant_count", "—"),
            "Status": m.get("status", "—").capitalize(),
        })

    df = pd.DataFrame(rows)
    st.dataframe(df, use_container_width=True, hide_index=True)


@st.dialog("End Meeting & Share MoM")
def _end_meeting_dialog(token: str, meeting_id: str, meeting: dict):
    st.write("Are you sure you want to end this meeting? A Minutes of Meeting (MoM) report will be generated.")
    
    additional_emails = st.text_input(
        "Additional Recipients (comma-separated)",
        placeholder="manager@company.com, client@domain.com",
        help="The MoM will automatically be sent to all participants who joined. You can add extra emails here."
    )
    
    col1, col2 = st.columns(2)
    with col1:
        if st.button("Cancel", use_container_width=True):
            st.rerun()
    with col2:
        if st.button("Confirm & End", type="primary", use_container_width=True):
            with st.spinner("Generating MoM and ending meeting..."):
                try:
                    # Send MoM
                    api_client.send_mom_email(token, meeting_id, additional_emails)
                    # End the meeting
                    api_client.end_meeting(token, meeting_id)
                    meeting["status"] = "ended"
                    st.session_state.meeting = meeting
                    st.success("Meeting ended and MoM sent!")
                    time.sleep(1.5)
                    st.rerun()
                except Exception as exc:
                    st.error(f"Error: {exc}")


# ══════════════════════════════════════════════════════════════════════════════
# PAGE: MEETING
# ══════════════════════════════════════════════════════════════════════════════

def _page_meeting() -> None:
    meeting = st.session_state.meeting
    if not meeting:
        st.error("No active meeting. Returning to lobby…")
        time.sleep(1)
        _go("lobby")
        return

    meeting_id = meeting["id"]
    token = st.session_state.token
    user = st.session_state.user
    is_host = meeting.get("host_user_id") == user.get("user_id")
    is_active = meeting.get("status") == "active"
    language = meeting.get("language", "ta-IN")

    # ── Start WebSocket listener ──────────────────────────────────────────────
    if is_active:
        _start_ws_thread(meeting_id, token)

    # ── Sidebar ───────────────────────────────────────────────────────────────
    with st.sidebar:
        _render_user_card(user)
        st.markdown("---")

        # Meeting info
        st.markdown("**📋 Meeting Info**")
        st.markdown(
            f'<div class="meeting-id-badge">{utils.meeting_id_display(meeting_id)}</div>',
            unsafe_allow_html=True,
        )
        if is_active:
            st.markdown('<div class="pill-live" style="margin-top:0.5rem;">LIVE</div>', unsafe_allow_html=True)
        else:
            st.markdown('<div class="pill-ended" style="margin-top:0.5rem;">ENDED</div>', unsafe_allow_html=True)

        st.caption(f"**{meeting.get('title', '')}**")
        st.caption(f"Language: `{language}`")
        if is_host:
            st.caption("👑 You are the **host**")
        else:
            st.caption("🙋 You are a **participant**")

        # Participants
        participants = meeting.get("participants", [])
        if participants:
            st.markdown("**👥 Participants**")
            for p in participants:
                pname = p.get("name") or p.get("user_id") or "Unknown"
                st.markdown(f"• {pname}")

        # Document Context Uploader
        if is_active:
            st.markdown("---")
            st.markdown("**📚 Upload RAG Document**")
            st.caption("PDF/TXT will be instantly memorized by AI Chat.")
            uploaded_doc = st.file_uploader("Upload PDF or TXT", type=["pdf", "txt"], label_visibility="collapsed", key="doc_uploader")
            if uploaded_doc:
                if st.button("Inject into RAG", use_container_width=True):
                    with st.spinner("Extracting and Embedding..."):
                        try:
                            res = api_client.upload_document(token, meeting_id, uploaded_doc.name, uploaded_doc.read())
                            st.success(res.get("message", "Embedded!"))
                        except Exception as e:
                            st.error(f"Failed: {e}")

            st.markdown("---")
            st.markdown("**📼 Upload Pre-Recorded Media**")
            st.caption("Auto-processes full-length Audio/Video with AssemblyAI Speaker Diarization.")
            uploaded_media = st.file_uploader("Upload Audio/Video", type=["mp3", "mp4", "wav", "m4a", "webm", "ogg"], label_visibility="collapsed", key="media_uploader")
            if uploaded_media:
                if st.button("Process Media", use_container_width=True):
                    with st.spinner("Uploading and Queuing..."):
                        try:
                            res = api_client.upload_prerecorded_media(token, meeting_id, uploaded_media.name, uploaded_media.read(), language)
                            st.success(res.get("message", "Processing started!"))
                        except Exception as e:
                            st.error(f"Failed: {e}")

        st.markdown("---")

        # Host controls
        if is_host and is_active:
            st.markdown("**⚙️ Host Controls**")
            
            # Use a button to trigger the dialog
            if st.button("⏹️ End Meeting & Send MoM", type="primary", use_container_width=True):
                _end_meeting_dialog(token, meeting_id, meeting)

        if st.button("← Back to Lobby", use_container_width=True):
            _go("lobby")

    # ── Main header ───────────────────────────────────────────────────────────
    status_pill = (
        '<span class="pill-live">LIVE</span>'
        if is_active
        else '<span class="pill-ended">ENDED</span>'
    )
    host_name = next(
        (p.get("name") for p in meeting.get("participants", [])
         if p.get("user_id") == meeting.get("host_user_id")),
        "Host",
    )

    # QR Code rendering for top header
    base_url = "http://localhost:8501"  # Or fetch from host config if available
    join_link = f"{base_url.rstrip('/')}/?join={meeting_id}"
    qr_url = f"https://api.qrserver.com/v1/create-qr-code/?size=150x150&data={join_link}"

    st.markdown(
        f"""
        <div style="display:flex;align-items:center;gap:1rem;margin-bottom:1.25rem;flex-wrap:wrap;background:rgba(20,20,30,0.6);padding:1rem;border-radius:12px;border:1px solid rgba(255,255,255,0.05);">
            <div>
                <h2 style="margin:0;color:#E8EAFF;">{meeting.get('title','Meeting')}</h2>
                <div style="display:flex;gap:0.75rem;align-items:center;margin-top:0.35rem;flex-wrap:wrap;">
                    {status_pill}
                    <span style="color:rgba(200,200,230,0.6);font-size:0.82rem;">
                        Host: {host_name} &nbsp;·&nbsp; Language: {language}
                    </span>
                </div>
            </div>
            
            <div style="margin-left:auto; display:flex; align-items:center; gap: 2rem;">
                <div style="text-align:center;">
                    <div class="meeting-id-badge" style="font-size: 1.4rem; padding: 0.5rem 1rem;">{utils.meeting_id_display(meeting_id)}</div>
                    <div style="font-size:0.75rem;color:rgba(200,200,230,0.5);margin-top:0.3rem;">
                        Meeting ID
                    </div>
                </div>
                
                {f'''
                <div style="background:white; padding:4px; border-radius:8px;">
                    <img src="{qr_url}" width="80" height="80" alt="QR Code" style="display:block;" />
                </div>
                ''' if is_active else ''}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # ── Recording strip (all participants, active meeting) ───────────────────
    if is_active:
        host_label = "👑 Host recording" if is_host else f"🎤 {user.get('name', 'Participant')} recording"
        with st.expander(f"🎙️ Record Audio  ·  {host_label}", expanded=True):
            render_audio_recorder(token, meeting_id, language, is_active)

    # ── Dashboard Tabs ────────────────────────────────────────────────────────
    tabs = st.tabs([
        "🎙️ Live Transcript",
        "📋 Summary",
        "✅ Action Items",
        "💬 Chat",
        "📊 Analytics",
        "📄 MoM",
    ])

    # ── Fetch live data on each render (if meeting active) ───────────────────
    if is_active:
        _auto_refresh_data(token, meeting_id)

    segments = st.session_state.transcript
    participants = meeting.get("participants", [])

    # ─── Tab 0: Transcript ────────────────────────────────────────────────────
    with tabs[0]:
        col_r, col_ctrl = st.columns([5, 1])
        with col_ctrl:
            if st.button("🔄 Refresh", key="refresh_transcript", use_container_width=True):
                _fetch_transcript(token, meeting_id)
                st.rerun()
        
        # Translation toggle (only show if there are non-English segments with translations)
        has_translations = any(
            seg.get("english_text") and seg.get("language", "").startswith(("ta", "hi", "te", "kn", "ml", "bn", "mr", "gu", "or"))
            for seg in segments
        )
        
        if has_translations:
            col_lang1, col_lang2 = st.columns(2)
            with col_lang1:
                show_orig = st.button(
                    "🌐 Original Language",
                    use_container_width=True,
                    key="show_original",
                    disabled=not st.session_state.show_english_transcript
                )
                if show_orig:
                    st.session_state.show_english_transcript = False
                    st.rerun()
            with col_lang2:
                show_eng = st.button(
                    "🇬🇧 English Translation",
                    use_container_width=True,
                    key="show_english",
                    disabled=st.session_state.show_english_transcript
                )
                if show_eng:
                    st.session_state.show_english_transcript = True
                    st.rerun()
        
        if segments:
            render_transcript_stats(segments)
            st.markdown("<br>", unsafe_allow_html=True)
        render_transcript(segments, show_english=st.session_state.show_english_transcript)

    # ─── Tab 1: Summary ───────────────────────────────────────────────────────
    with tabs[1]:
        _tab_summary(token, meeting_id, is_active)

    # ─── Tab 2: Action Items ──────────────────────────────────────────────────
    with tabs[2]:
        _tab_actions(token, meeting_id)

    # ─── Tab 3: Chat ──────────────────────────────────────────────────────────
    with tabs[3]:
        _tab_chat(token, meeting_id)

    # ─── Tab 4: Analytics ─────────────────────────────────────────────────────
    with tabs[4]:
        render_analytics(segments, participants)

    # ─── Tab 5: MoM ───────────────────────────────────────────────────────────
    with tabs[5]:
        _tab_mom(token, meeting_id)


# ── Auto-refresh helper ───────────────────────────────────────────────────────

def _auto_refresh_data(token: str, meeting_id: str) -> None:
    """Poll transcript & summary every N seconds using time-based throttle."""
    last_poll_key = "_last_poll"
    now = time.time()
    if now - st.session_state.get(last_poll_key, 0) >= settings.poll_interval_seconds:
        st.session_state[last_poll_key] = now
        _fetch_transcript(token, meeting_id)
        _fetch_summary(token, meeting_id)


def _fetch_transcript(token: str, meeting_id: str) -> None:
    try:
        segs = api_client.get_transcript(token, meeting_id)
        if segs:
            st.session_state.transcript = segs
    except Exception:
        pass


def _fetch_summary(token: str, meeting_id: str) -> None:
    try:
        data = api_client.get_summary(token, meeting_id)
        st.session_state.summary = data.get("summary", "")
    except Exception:
        pass


# ─── Summary Tab ─────────────────────────────────────────────────────────────

def _tab_summary(token: str, meeting_id: str, is_active: bool) -> None:
    col1, col2 = st.columns([4, 1])
    with col2:
        if st.button("🔄 Refresh Summary", key="ref_summary", use_container_width=True):
            _fetch_summary(token, meeting_id)
            st.rerun()

    summary = st.session_state.summary
    if not summary:
        st.markdown(
            '<div class="glass-card" style="text-align:center;padding:2.5rem;'
            'color:rgba(200,200,230,0.5);">'
            '📋 Summary will appear here once enough speech has been captured…'
            '</div>',
            unsafe_allow_html=True,
        )
        return

    is_mix = any(utils.has_tamil_script(s.get("text", "")) for s in st.session_state.transcript[:10])
    badge = "Tamil-English Code-Mix" if is_mix else "English"
    badge_color = "#A855F7" if is_mix else "#3B82F6"

    st.markdown(
        f"""
        <div class="glass-card">
            <div style="display:flex;align-items:center;gap:0.75rem;margin-bottom:0.75rem;">
                <span style="font-size:1.2rem;">📋</span>
                <strong style="color:#E8EAFF;font-size:1.1rem;">Meeting Summary</strong>
                <span class="lang-badge" style="background:rgba({_hex_to_rgb(badge_color)},0.15);
                    color:{badge_color};border-color:rgba({_hex_to_rgb(badge_color)},0.3);">
                    {badge}
                </span>
                {'<span class="pill-live" style="font-size:0.7rem;">Live</span>' if is_active else ''}
            </div>
            <div style="line-height:1.75;color:#E0E2F0;">{_escape(summary)}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


# ─── Action Items Tab ─────────────────────────────────────────────────────────

def _tab_actions(token: str, meeting_id: str) -> None:
    col1, col2 = st.columns([4, 1])
    with col1:
        st.markdown("### ✅ Action Items")
    with col2:
        if st.button("🔄 Re-extract", key="regen_actions", use_container_width=True):
            with st.spinner("Re-extracting action items…"):
                try:
                    data = api_client.get_action_items(token, meeting_id, regenerate=True)
                    st.session_state.action_items = data.get("items", [])
                    st.rerun()
                except Exception as exc:
                    st.error(f"Error: {exc}")

    items = st.session_state.action_items
    if not items:
        # Try fetching
        try:
            data = api_client.get_action_items(token, meeting_id)
            items = data.get("items", [])
            st.session_state.action_items = items
        except Exception:
            pass

    if not items:
        st.markdown(
            '<div class="glass-card" style="text-align:center;padding:2rem;'
            'color:rgba(200,200,230,0.5);">'
            '✅ Action items will be extracted from the transcript automatically.'
            '</div>',
            unsafe_allow_html=True,
        )
        return

    for item in items:
        desc = item.get("description", "")
        assignee = item.get("assignee") or "Unassigned"
        due = item.get("due_date") or ""
        status = item.get("status", "pending")
        is_done = status == "done"

        col_chk, col_content = st.columns([1, 15])
        
        with col_chk:
            # Interactive Checkbox
            st.markdown("<div style='margin-top: 15px;'></div>", unsafe_allow_html=True)
            new_status = st.checkbox("Done", value=is_done, key=f"chk_act_{item.get('id', hash(desc))}", label_visibility="collapsed")
            if new_status != is_done:
                # User toggled the checkbox
                try:
                    api_client.update_action_item(
                        token, 
                        meeting_id, 
                        item["id"], 
                        "done" if new_status else "pending"
                    )
                    # Refresh action items list
                    data = api_client.get_action_items(token, meeting_id)
                    st.session_state.action_items = data.get("items", [])
                    st.rerun()
                except Exception as exc:
                    st.toast(f"Failed to update item: {exc}")

        with col_content:
            st.markdown(
                f"""
<div class="action-card {'done' if is_done else ''}">
<div class="action-title">
{_escape(desc)}
</div>
<div class="action-meta">
<span>👤 {_escape(assignee)}</span>
{f'<span>📅 {due}</span>' if due else ''}
<span style="color:{'#34D399' if is_done else '#FBBF24'};">
{status.capitalize()}
</span>
</div>
</div>
                """,
                unsafe_allow_html=True,
            )


# ─── Chat Tab ─────────────────────────────────────────────────────────────────

def _tab_chat(token: str, meeting_id: str) -> None:
    st.markdown("### 💬 Chat with Meeting")
    st.caption("Ask any question about what was discussed. Powered by RAG over the live transcript.")

    # Render history
    chat_history = st.session_state.chat_history
    for entry in chat_history:
        role = entry.get("role")
        content = entry.get("content", "")
        sources = entry.get("sources", [])

        if role == "user":
            st.markdown(
                f'<div class="chat-user">{_escape(content)}</div>',
                unsafe_allow_html=True,
            )
        else:
            sources_html = ""
            if sources:
                source_lines = []
                for s in sources[:3]:
                    sp = s.get("speaker_name") or "Unknown"
                    txt = utils.trunc(s.get("text", ""), 80)
                    source_lines.append(f"<b>{sp}:</b> {_escape(txt)}")
                sources_html = (
                    '<div class="chat-source">📌 Sources:<br>'
                    + "<br>".join(source_lines)
                    + "</div>"
                )
            st.markdown(
                f'<div class="chat-ai">{_escape(content)}{sources_html}</div>',
                unsafe_allow_html=True,
            )

    # Input
    with st.form("chat_form", clear_on_submit=True):
        question = st.text_input(
            "Ask a question",
            placeholder="What were the key decisions? / யாரு என்ன சொன்னாங்க?",
            label_visibility="collapsed",
        )
        sent = st.form_submit_button("Send ➤", use_container_width=True, type="primary")

    if sent and question.strip():
        st.session_state.chat_history.append({"role": "user", "content": question})
        with st.spinner("Thinking…"):
            try:
                resp = api_client.chat(token, meeting_id, question)
                answer = resp.get("answer", "")
                sources = resp.get("sources", [])
                st.session_state.chat_history.append({
                    "role": "assistant",
                    "content": answer,
                    "sources": sources,
                })
            except Exception as exc:
                st.session_state.chat_history.append({
                    "role": "assistant",
                    "content": f"⚠️ Error: {exc}",
                })
        st.rerun()

    if chat_history:
        if st.button("🗑️ Clear Chat", key="clear_chat"):
            st.session_state.chat_history = []
            st.rerun()


# ─── MoM Tab ──────────────────────────────────────────────────────────────────

def _tab_mom(token: str, meeting_id: str) -> None:
    st.markdown("### 📄 Minutes of Meeting")

    col1, col2 = st.columns([3, 1])
    with col2:
        if st.button("⬇️ Generate MoM", type="primary", use_container_width=True, key="gen_mom"):
            with st.spinner("Generating full MoM…"):
                try:
                    data = api_client.export_mom(token, meeting_id)
                    st.session_state.mom_data = data
                except Exception as exc:
                    st.error(f"Error: {exc}")

    mom = st.session_state.mom_data
    if not mom:
        st.markdown(
            '<div class="glass-card" style="text-align:center;padding:2.5rem;'
            'color:rgba(200,200,230,0.5);">'
            '📄 Click <strong>Generate MoM</strong> to compile the full Minutes of Meeting.'
            '</div>',
            unsafe_allow_html=True,
        )
        return

    # ── Render MoM ────────────────────────────────────────────────────────────
    st.markdown(
        f"""
        <div class="glass-card">
            <h3 style="margin:0 0 0.25rem;color:#E8EAFF;">{_escape(mom.get('title',''))}</h3>
            <div style="font-size:0.82rem;color:rgba(200,200,230,0.6);">
                📅 {mom.get('date','—')} &nbsp;·&nbsp;
                ⏱️ {f"{mom.get('duration_minutes',0):.0f} min" if mom.get('duration_minutes') else '—'} &nbsp;·&nbsp;
                🌐 {mom.get('language','—')}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    with st.expander("👥 Participants", expanded=True):
        for name in mom.get("participants", []):
            st.markdown(f"• {name}")

    with st.expander("📋 Summary", expanded=True):
        st.markdown(mom.get("summary", "—"))

    with st.expander("✅ Action Items", expanded=True):
        for i, item in enumerate(mom.get("action_items", []), 1):
            desc = item.get("description", "")
            assignee = item.get("assignee") or "Unassigned"
            due = item.get("due_date") or ""
            st.markdown(f"**{i}.** {desc}  `{assignee}`" + (f"  *Due: {due}*" if due else ""))

    with st.expander("🏛️ Key Decisions", expanded=False):
        for i, d in enumerate(mom.get("decisions", []), 1):
            text = d.get("decision") or d.get("description") or str(d)
            st.markdown(f"**{i}.** {text}")

    with st.expander("🎙️ Full Transcript", expanded=False):
        for seg in mom.get("transcript", []):
            speaker = seg.get("speaker") or "Unknown"
            text = seg.get("text", "")
            ts = utils.format_timestamp(seg.get("timestamp"), "time")
            color = utils.speaker_color(speaker)
            st.markdown(
                f'<div style="margin-bottom:0.5rem;">'
                f'<span style="color:{color};font-weight:600;">[{ts}] {speaker}:</span> {_escape(text)}'
                f'</div>',
                unsafe_allow_html=True,
            )

    # ── Bottom actions: PDF + Email ───────────────────────────────────────────
    st.markdown("---")
    col_pdf, col_email = st.columns(2)

    with col_pdf:
        with st.spinner("Preparing PDF…"):
            pdf_bytes = utils.generate_pdf_mom(mom)
        if pdf_bytes:
            st.download_button(
                label="📥 Download PDF Minutes",
                data=pdf_bytes,
                file_name=f"MoM_{meeting_id}_{mom.get('date','')}.pdf",
                mime="application/pdf",
                use_container_width=True,
                type="primary",
            )
        else:
            st.caption("Install `fpdf2` to enable PDF export: `pip install fpdf2`")

    with col_email:
        if st.button("📧 Email MoM to Participants", use_container_width=True, key="email_mom_btn"):
            st.session_state.show_email_prompt = not st.session_state.get("show_email_prompt", False)

    if st.session_state.get("show_email_prompt"):
        st.markdown("---")
        with st.form("custom_email_form"):
            st.markdown("##### ✉️ Send MoM via Email")
            emails = st.text_input(
                "Recipients (comma separated)", 
                value="", 
                placeholder="alice@example.com, bob@example.com",
                help="Leave empty to automatically send to all registered meeting participants."
            )
            
            submit = st.form_submit_button("Send Email", type="primary")
            if submit:
                with st.spinner("Dispatching emails via Gmail SMTP..."):
                    try:
                        result = api_client.send_mom_email(token, meeting_id, custom_emails=emails)
                        recipients = result.get("recipients", [])
                        st.success(f"✅ MoM emailed to {len(recipients)} recipient(s): {', '.join(recipients)}")
                        st.session_state.show_email_prompt = False
                    except Exception as exc:
                        err_str = str(exc)
                        if "EMAIL_FROM" in err_str or "not enabled" in err_str.lower():
                            st.warning(
                                "📧 **Email not configured yet.**  \n"
                                "To enable:\n"
                                "1. Open `server/.env`\n"
                                "2. Set `EMAIL_FROM=your@gmail.com`\n"
                                "3. Set `EMAIL_PASSWORD=xxxx xxxx xxxx xxxx` (Gmail App Password)\n"
                                "4. Set `EMAIL_ENABLED=true`\n"
                                "5. Restart backend server."
                            )
                        else:
                            st.error(f"Email failed: {exc}")



# ══════════════════════════════════════════════════════════════════════════════
# SHARED COMPONENTS
# ══════════════════════════════════════════════════════════════════════════════

def _render_user_card(user: dict) -> None:
    name = user.get("name", "User")
    email = user.get("email", "")
    initials = utils.speaker_initials(name)
    has_pron = user.get("has_pronunciation", False)
    pron_check = "🎙️" if has_pron else ""

    st.markdown(
        f"""
        <div style="display:flex;align-items:center;gap:0.75rem;margin-bottom:0.5rem;">
            <div style="width:44px;height:44px;border-radius:50%;background:linear-gradient(135deg,#7C3AED,#EC4899);
                display:flex;align-items:center;justify-content:center;
                font-weight:700;color:#fff;font-size:1rem;flex-shrink:0;">
                {initials}
            </div>
            <div>
                <div style="font-weight:600;color:#E8EAFF;">{name} {pron_check}</div>
                <div style="font-size:0.75rem;color:rgba(200,200,230,0.55);">{email}</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


# ══════════════════════════════════════════════════════════════════════════════
# TINY UTILITIES (local to app.py)
# ══════════════════════════════════════════════════════════════════════════════

def _escape(text: str) -> str:
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def _hex_to_rgb(hex_color: str) -> str:
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"{r},{g},{b}"


# ══════════════════════════════════════════════════════════════════════════════
# MAIN ROUTER
# ══════════════════════════════════════════════════════════════════════════════

def main() -> None:
    _init_session()

    # Auto-refresh for live meeting
    current_page = st.session_state.page
    if current_page == "meeting" and st.session_state.meeting.get("status") == "active":
        # Schedule a rerun every poll_interval seconds
        # This is the lightweight polling trigger
        time.sleep(0)  # yield

    page = st.session_state.page
    if page == "login":
        _page_login()
    elif page == "lobby":
        if not st.session_state.token:
            _go("login")
        else:
            _page_lobby()
    elif page == "meeting":
        if not st.session_state.token:
            _go("login")
        else:
            _page_meeting()
    else:
        _go("login")


if __name__ == "__main__":
    main()
