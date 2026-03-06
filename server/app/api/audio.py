"""
app/api/audio.py — Audio Upload Route
POST /audio/upload-chunk
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import get_current_user
from app.core.websocket_manager import ws_manager
from app.db.session import get_db
from app.models.user import User
from app.schemas.audio import AudioUploadResponse, TranscriptSegmentOut
from app.services import audio_processor, meeting_manager

logger = logging.getLogger(__name__)
settings = get_settings()
router = APIRouter(prefix="/audio", tags=["Audio"])

MAX_CHUNK_BYTES = settings.MAX_AUDIO_CHUNK_SIZE_MB * 1024 * 1024

from fastapi.responses import HTMLResponse

ALLOWED_AUDIO_MIME = {
    "audio/wav", "audio/wave", "audio/x-wav",
    "audio/webm", "audio/ogg", "audio/mpeg",
    "audio/mp4", "audio/aac", "application/octet-stream",
}


@router.get("/recorder", response_class=HTMLResponse)
async def get_recorder():
    """Serve a simple HTML/JS page for continuous chunked audio recording."""
    html = """
    <!DOCTYPE html>
    <html>
    <head>
    <meta charset="utf-8">
    <style>
    body { font-family: system-ui, sans-serif; margin: 0; padding: 0; background: transparent; color: white; display: flex; flex-direction: column; align-items: center; justify-content: center; height: 100vh; box-sizing: border-box; overflow: hidden; }
    .container { text-align: center; }
    button { width: 100%; max-width: 300px; padding: 14px; background: #3B82F6; color: white; border: none; border-radius: 8px; cursor: pointer; font-weight: bold; font-size: 15px; transition: 0.2s; box-shadow: 0 4px 6px rgba(0,0,0,0.3); margin-bottom: 8px; }
    button:hover { transform: translateY(-1px); box-shadow: 0 6px 8px rgba(0,0,0,0.4); }
    button.recording { background: #EF4444; animation: pulse 2s infinite; }
    @keyframes pulse { 0% { box-shadow: 0 0 0 0 rgba(239, 68, 68, 0.7); } 70% { box-shadow: 0 0 0 10px rgba(239, 68, 68, 0); } 100% { box-shadow: 0 0 0 0 rgba(239, 68, 68, 0); } }
    #status { margin-top: 12px; font-size: 13px; color: #9CA3AF; text-align: center; min-height: 40px; }
    .stats { margin-top: 16px; font-size: 12px; color: #6B7280; display: flex; gap: 16px; justify-content: center; }
    .stat-item { text-align: center; }
    .stat-value { font-size: 18px; font-weight: bold; color: #10B981; display: block; }
    .stat-label { font-size: 10px; color: #9CA3AF; text-transform: uppercase; margin-top: 2px; }
    </style>
    </head>
    <body>
        <div class="container">
            <button id="recordBtn">🎙️ Start Continuous Recording</button>
            <div id="status">Ready. Click to begin recording.</div>
            <div class="stats">
                <div class="stat-item">
                    <span class="stat-value" id="chunkCount">0</span>
                    <span class="stat-label">Segments Sent</span>
                </div>
                <div class="stat-item">
                    <span class="stat-value" id="recordingTime">00:00</span>
                    <span class="stat-label">Duration</span>
                </div>
            </div>
        </div>

        <script>
            const urlParams = new URLSearchParams(window.location.search);
            const token = urlParams.get('token');
            const meeting_id = urlParams.get('meeting_id');
            const language = urlParams.get('language') || 'ta-IN';
            
            let stream;
            let mediaRecorder;
            let isRecording = false;
            let chunkIndex = 0;
            let recordingStartTime = 0;
            let recordingTimerInterval = null;
            
            const recordBtn = document.getElementById('recordBtn');
            const statusEl = document.getElementById('status');
            const chunkCountEl = document.getElementById('chunkCount');
            const recordingTimeEl = document.getElementById('recordingTime');
            
            function updateRecordingTime() {
                if (!isRecording) return;
                const elapsed = Math.floor((Date.now() - recordingStartTime) / 1000);
                const mins = Math.floor(elapsed / 60);
                const secs = elapsed % 60;
                recordingTimeEl.innerText = `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
            }
            
            async function uploadChunk(blob, index) {
                const formData = new FormData();
                formData.append('meeting_id', meeting_id);
                formData.append('chunk_index', index);
                formData.append('language', language);
                formData.append('audio', blob, `chunk_${index}.webm`);
                
                try {
                    // Fix 404 Error: use explicit absolute path based on origin
                    const basePath = window.location.origin;
                    const response = await fetch(`${basePath}/audio/upload-chunk`, {
                        method: 'POST',
                        headers: {
                            'Authorization': `Bearer ${token}`
                        },
                        body: formData
                    });
                    if(!response.ok) {
                        throw new Error(`Upload failed: ${response.status}`);
                     }
                    chunkCountEl.innerText = index + 1;
                    statusEl.innerText = `✅ Segment ${index + 1} uploaded — processing…`;
                } catch (err) {
                    console.error(err);
                    statusEl.innerText = `⚠️ Error uploading segment ${index + 1} — retrying…`;
                }
            }

            function flashButton() {
                recordBtn.style.backgroundColor = "#F59E0B"; // Amber processing
                setTimeout(() => { recordBtn.style.backgroundColor = ""; }, 500);
            }

            recordBtn.onclick = async () => {
                if (!isRecording) {
                    try {
                        stream = await navigator.mediaDevices.getUserMedia({ audio: true });
                        mediaRecorder = new MediaRecorder(stream, { mimeType: 'audio/webm' });
                        
                        mediaRecorder.ondataavailable = async (e) => {
                            if (e.data && e.data.size > 0) {
                                flashButton();
                                statusEl.innerText = `⬆️ Uploading segment ${chunkIndex + 1}…`;
                                uploadChunk(e.data, chunkIndex);
                                chunkIndex++;
                            }
                        };
                        
                        // Start recording with a fixed timeslice! (chunk every 7.5 seconds)
                        // This removes the need for unreliable silence detection logic.
                        mediaRecorder.start(7500);
                        
                        isRecording = true;
                        recordingStartTime = Date.now();
                        
                        recordBtn.innerText = "⏹️ Stop Recording";
                        recordBtn.classList.add("recording");
                        statusEl.innerText = "🎤 Recording active — speak clearly (batching every 7.5s)…";
                        
                        recordingTimerInterval = setInterval(updateRecordingTime, 1000);
                    } catch (err) {
                        console.error("Mic access error", err);
                        statusEl.innerHTML = "🔴 Microphone access denied.<br><small>If on a remote device, you MUST use HTTPS (e.g., ngrok) or change browser settings.</small>";
                    }
                } else {
                    if(mediaRecorder && mediaRecorder.state !== "inactive") {
                        mediaRecorder.stop();
                    }
                    if(stream) {
                        stream.getTracks().forEach(t => t.stop());
                    }
                    if(recordingTimerInterval) clearInterval(recordingTimerInterval);
                    
                    isRecording = false;
                    recordBtn.innerText = "🎙️ Start Continuous Recording";
                    recordBtn.classList.remove("recording");
                    statusEl.innerText = `✅ Recording stopped — ${chunkIndex} segments uploaded.`;
                }
            };
        </script>
    </div>
    </html>
    """
    return HTMLResponse(content=html)


@router.post("/upload-chunk", response_model=AudioUploadResponse)
async def upload_audio_chunk(
    background_tasks: BackgroundTasks,
    meeting_id: str = Form(...),
    chunk_index: int = Form(...),
    language: str = Form(default="ta-IN"),
    requires_diarization: bool = Form(default=False),
    audio: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Receive an audio chunk from a meeting participant.
    Processing is offloaded to a background task.
    Results are pushed to all meeting clients via WebSocket.
    """
    meeting_id = meeting_id.upper()

    # Validate meeting exists and is active
    meeting = await meeting_manager.get_meeting_or_404(meeting_id, db)
    if not meeting.is_active:
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="This meeting has ended — no more audio accepted",
        )

    # Validate audio
    if audio.content_type not in ALLOWED_AUDIO_MIME:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported audio format: {audio.content_type}",
        )

    audio_bytes = await audio.read()
    if len(audio_bytes) > MAX_CHUNK_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Audio chunk exceeds {settings.MAX_AUDIO_CHUNK_SIZE_MB} MB limit",
        )
    if len(audio_bytes) == 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Empty audio file")

    # Schedule STT processing as a background task
    # Pass the authenticated user's identity for speaker attribution (free diarization!)
    background_tasks.add_task(
        _process_and_broadcast,
        audio_bytes=audio_bytes,
        filename=audio.filename or "chunk.wav",
        meeting_id=meeting_id,
        chunk_index=chunk_index,
        language=language,
        meeting_title=meeting.title,
        speaker_name=current_user.name,
        speaker_user_id=str(current_user.id),
        requires_diarization=requires_diarization,
    )

    return AudioUploadResponse(
        chunk_index=chunk_index,
        meeting_id=meeting_id,
        status="queued",
        message="Audio chunk received and queued for processing",
    )


@router.post("/upload-prerecorded")
async def upload_prerecorded(
    background_tasks: BackgroundTasks,
    meeting_id: str = Form(...),
    language: str = Form(default="ta-IN"),
    media: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Handle full-length pre-recorded audio or video files.
    Bypasses standard chunk size limits and forces AssemblyAI Diarization.
    """
    meeting_id = meeting_id.upper()
    meeting = await meeting_manager.get_meeting_or_404(meeting_id, db)
    if not meeting.is_active:
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="Meeting ended",
        )

    # Allow larger formats e.g. video/mp4
    media_bytes = await media.read()
    if len(media_bytes) == 0:
        raise HTTPException(400, "Empty media file")

    # Queue background task with requires_diarization=True
    background_tasks.add_task(
        _process_and_broadcast,
        audio_bytes=media_bytes,
        filename=media.filename or "prerecorded_media",
        meeting_id=meeting_id,
        chunk_index=9999,  # special flag for imported media
        language=language,
        meeting_title=meeting.title,
        speaker_name=current_user.name,
        speaker_user_id=str(current_user.id),
        requires_diarization=True,  # ALWAYS diarize pre-recorded imports
    )

    return {
        "status": "queued",
        "meeting_id": meeting_id,
        "message": "Media upload received and queued for background transcription with speaker separation.",
    }


async def _process_and_broadcast(
    audio_bytes: bytes,
    filename: str,
    meeting_id: str,
    chunk_index: int,
    language: str,
    meeting_title: str,
    speaker_name: str = "Unknown",
    speaker_user_id: str = "",
    requires_diarization: bool = False,
):
    """Background: process audio, persist transcripts, update summary, broadcast via WS."""
    from app.db.session import AsyncSessionLocal
    from app.services import groq_client

    async with AsyncSessionLocal() as db:
        try:
            segments = await audio_processor.process_audio_chunk(
                audio_bytes=audio_bytes,
                filename=filename,
                meeting_id=meeting_id,
                chunk_index=chunk_index,
                language=language,
                db=db,
                speaker_name=speaker_name,
                speaker_user_id=speaker_user_id,
                requires_diarization=requires_diarization,
            )

            if not segments:
                logger.warning("No segments produced for chunk %d meeting %s", chunk_index, meeting_id)
                return

            # Broadcast each transcript segment to meeting clients
            for seg in segments:
                await ws_manager.broadcast_transcript(
                    meeting_id,
                    TranscriptSegmentOut.model_validate(seg).model_dump(mode="json"),
                )

            # Trigger summary refresh if cooldown has passed
            if meeting_manager.should_regenerate_summary(meeting_id):
                transcript_dicts = await meeting_manager.get_transcript_dicts(meeting_id, db)
                summary = await groq_client.generate_summary(transcript_dicts, meeting_title)

                # Persist summary to meeting table
                from sqlalchemy import select
                from app.models.meeting import Meeting
                result = await db.execute(select(Meeting).where(Meeting.id == meeting_id))
                meeting = result.scalar_one_or_none()
                if meeting:
                    meeting.summary = summary
                    await db.commit()

                meeting_manager.mark_summary_generated(meeting_id)
                await ws_manager.broadcast_summary_update(meeting_id, summary)

        except Exception as exc:
            logger.error("Background audio processing error: %s", exc, exc_info=True)

