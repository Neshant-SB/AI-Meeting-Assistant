"""
components/audio_recorder.py — Audio Recording Component

Uses Streamlit's native st.audio_input() (Streamlit ≥ 1.42) which works
reliably on all platforms and Python versions.

Meeting recording strategy:
  - User presses Record, speaks a segment, stops → uploaded as a chunk.
  - Repeating this builds up the transcript incrementally.
  - streamlit-webrtc is kept as an OPTIONAL fallback for continuous streaming.
"""
from __future__ import annotations

import io
import threading
import wave
from typing import Callable

import streamlit as st

# ── Optional WebRTC (only used if available AND working) ────────────────────

try:
    from streamlit_webrtc import WebRtcMode, webrtc_streamer, AudioProcessorBase
    import av as _av
    _WEBRTC_AVAILABLE = True
except Exception:
    _WEBRTC_AVAILABLE = False


# ── Types ───────────────────────────────────────────────────────────────────

ChunkCallback = Callable[[bytes, int], None]   # (wav_bytes, chunk_index) -> None


# ══════════════════════════════════════════════════════════════════════════════
# PRONUNCIATION RECORDER  (login page)
# ══════════════════════════════════════════════════════════════════════════════

def render_pronunciation_recorder() -> bytes | None:
    """
    Render a pronunciation recorder for the login page.
    Uses st.audio_input — no WebRTC needed.
    Returns raw WAV bytes or None.
    """
    st.markdown("**🎙️ Record your name pronunciation** *(5–10 seconds, optional)*")
    st.caption("This helps the AI map your voice to your name in the transcript.")

    audio_val = st.audio_input(
        "Record pronunciation",
        key="pronunciation_audio_input",
        label_visibility="collapsed",
    )

    if audio_val is not None:
        wav_bytes = audio_val.read()
        st.success(f"✅ Pronunciation recorded ({len(wav_bytes):,} bytes)")
        st.audio(audio_val)
        return wav_bytes

    return None


# ══════════════════════════════════════════════════════════════════════════════
# MEETING AUDIO RECORDER  (meeting page — host)
# ══════════════════════════════════════════════════════════════════════════════

def render_audio_recorder(
    token: str,
    meeting_id: str,
    language: str,
    is_active: bool = True,
) -> None:
    """
    Render the meeting audio recorder.

    Primary:  st.audio_input — record a segment, upload it as a chunk.
    Fallback: streamlit-webrtc continuous streaming (if installed & working).

    The host presses Record → speaks → stops → chunk is uploaded automatically.
    They can repeat as many times as needed during the meeting.
    """
    import api_client

    if not is_active:
        st.info("🔇 Meeting has ended — recording unavailable.")
        return

    if "chunks_uploaded" not in st.session_state:
        st.session_state.chunks_uploaded = 0
    if "chunk_upload_errors" not in st.session_state:
        st.session_state.chunk_upload_errors = 0

    # ── Render Audio Input / WebRTC Toggle ───────────────────────────────────
    if _WEBRTC_AVAILABLE:
        use_webrtc = st.toggle("Enable continuous recording (WebRTC)", value=False)
    else:
        use_webrtc = False

    st.markdown("---")
    is_loudspeaker = st.toggle(
        "🔊 Capture Loudspeaker (Diarization)",
        value=False,
        help="Enable if multiple people are speaking into this single microphone. The AI will separate different voices (Speaker A, Speaker B).",
    )

    if use_webrtc:
        _render_webrtc_recorder(token, meeting_id, language, is_loudspeaker, api_client)
    else:
        _render_push_to_record(token, meeting_id, language, is_loudspeaker, api_client)


# ── Push-to-record (st.audio_input) ─────────────────────────────────────────

def _render_push_to_record(token: str, meeting_id: str, language: str, is_loudspeaker: bool, api_client) -> None:
    st.markdown(
        "**Record a segment, stop, and it uploads automatically.**  \n"
        "Repeat as many times as you like during the meeting."
    )

    audio_val = st.audio_input(
        "Record audio segment",
        key="meeting_audio_input",
        label_visibility="collapsed",
    )

    if audio_val is not None:
        import hashlib
        wav_bytes = audio_val.read()
        audio_hash = hashlib.md5(wav_bytes).hexdigest()

        # Only upload if this is a NEW recording (prevents double-upload on rerun/refresh)
        last_hash_key = f"_last_audio_hash_{meeting_id}"
        if st.session_state.get(last_hash_key) == audio_hash:
            # Same audio as before — skip silently
            pass
        else:
            st.session_state[last_hash_key] = audio_hash
            chunk_idx = st.session_state.chunks_uploaded

            with st.spinner(f"Uploading segment #{chunk_idx + 1}…"):
                try:
                    api_client.upload_audio_chunk(
                        token=token,
                        meeting_id=meeting_id,
                        chunk_index=chunk_idx,
                        audio_bytes=wav_bytes,
                        language=language,
                        requires_diarization=is_loudspeaker,
                    )
                    st.session_state.chunks_uploaded += 1
                    st.success(
                        f"✅ Segment #{chunk_idx + 1} uploaded "
                        f"({len(wav_bytes):,} bytes) → processing…"
                    )
                except Exception as exc:
                    st.session_state.chunk_upload_errors += 1
                    st.error(f"Upload failed: {exc}")

    col1, col2 = st.columns(2)
    with col1:
        st.metric("Segments Sent", st.session_state.chunks_uploaded)
    with col2:
        errs = st.session_state.chunk_upload_errors
        if errs:
            st.metric("Upload Errors", errs, delta=None)
        else:
            st.metric("Upload Errors", 0)


def _render_webrtc_recorder(token: str, meeting_id: str, language: str, is_loudspeaker: bool, api_client) -> None:
    """Continuous recording via Javascript MediaRecorder pushing to FastAPI via Streamlit python proxy."""
    import streamlit.components.v1 as components
    import os
    import base64
    
    component_dir = os.path.join(os.path.dirname(__file__), "audiocatcher")
    audio_catcher = components.declare_component("audio_catcher", path=component_dir)
    
    val = audio_catcher(key=f"audio_catcher_{meeting_id}")
    
    if val and isinstance(val, dict):
        chunk_idx = val.get("chunkIndex", 0)
        b64_data = val.get("base64", "")
        
        # Prevent double-upload of the same chunk during Streamlit reruns
        state_key = f"last_catcher_chunk_{meeting_id}"
        if st.session_state.get(state_key) != chunk_idx and b64_data:
            st.session_state[state_key] = chunk_idx
            
            # B64 data looks like "data:audio/webm;base64,GkXfow..."
            try:
                if "," in b64_data:
                    _, encoded = b64_data.split(",", 1)
                else:
                    encoded = b64_data
                
                audio_bytes = base64.b64decode(encoded)
                
                # Proxy the upload via the backend API securely through Python!
                api_client.upload_audio_chunk(
                    token=token,
                    meeting_id=meeting_id,
                    chunk_index=chunk_idx,
                    audio_bytes=audio_bytes,
                    language=language,
                    requires_diarization=is_loudspeaker,
                )
            except Exception as exc:
                st.error(f"Failed to process background audio chunk: {exc}")
