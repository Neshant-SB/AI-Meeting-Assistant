# 🎙️ IndicMeet AI

**A production-ready AI Meeting Assistant built for bilingual teams and regional dialects.**

IndicMeet AI is an advanced meeting intelligence platform that captures, transcribes, and analyzes live bilingual meetings. Unlike traditional bots that only understand pure English, IndicMeet is optimized for **Tamil-English Code-Mixing**, allowing developers, project managers, and bilingual teams to converse naturally without losing transcript accuracy.

---

## ✨ Key Features

### 1. Robust Bilingual Speech-to-Text (STT)
Powered by Sarvam AI, IndicMeet naturally understands code-mixing (e.g., mixing English words like "project," "laptop," or "server" directly into a Tamil conversation). The system reconstructs the transcript so English loan words stay in the English alphabet instead of being transliterated.

### 2. High-Fidelity Diarization (Speaker Tracking) 
* **Per-Client Recording:** Rather than a single expensive external microphone, every connected user's browser streams their own audio track simultaneously. The server tags the audio precisely with their logged-in identity.
* **Fallback Room Diarization:** If multiple people are sharing a single microphone in a conference room, a toggle activates cloud-based diarization (via AssemblyAI) to accurately split overlapping voices into Speaker A and Speaker B. 

### 3. Contextual Pronoun Replacement
The LLM dynamically replaces vague pronouns in real-time. If "Abdul" is speaking and says "I" or "my", the transcript automatically logs it as his name. If he says "you" to someone else, the AI analyzes recent history to deduce and replace the pronoun with the actual recipient's name.

### 4. Continuous Live Intelligence
As the meeting progresses, the backend seamlessly generates and broadcasts:
* **Live Transcripts:** Native language and live English translation.
* **Rolling Summaries:** Evolving meeting outlines that recount the story so far.
* **Extracted Action Items:** Background extraction of tasks, assignees, and due dates.
* **Key Decisions:** Immutable logging of "who agreed to what" at timestamped intervals.

### 5. Document Injection RAG Chat
Upload a PDF or TXT directly into the live meeting via the sidebar. The document is embedded instantly using `bge-m3` vectors and FAISS. You can then chat with the Bot across your transcript history AND the uploaded document's context. Even action-item generation pulls context from the injected documents!

### 6. Automated Minutes of Meeting (MoM)
When the host hits "End Meeting", they are prompted to add client or team emails. The server compiles a PDF report containing the summary, agenda, action items, and decisions, then automatically dispatches it via a dedicated SMTP Gmail setup.

### 7. Offline Media Ingestion
Don't want to run a live meeting? From the Lobby, click **"Upload Audio/Video"** to feed a pre-recorded `.mp4` or `.mp3` file into the platform. It creates a ghost meeting specifically to process and diarize the whole file asynchronously.

### 8. Frictionless Join Flow
* Guests scan the **Live QR Code** rendered at the top of the dashboard.
* No account required to join; just a name, email, and a quick **5-second voice print** so the AI can learn their pronunciation for better STT accuracy later.

---

## 🏗️ System Architecture & Data Flow

IndicMeet utilizes a highly modular **FastAPI Backend**, **Streamlit Frontend**, and **WebSocket push architecture**. 

### 1. The Stack
* **Frontend:** Streamlit 1.42+ with custom CSS/HTML injection, session tracking, and WebRTC fallback layers.
* **Backend:** FastAPI, Uvicorn (ASGI), SQLAlchemy (SQLite Async), WebSockets. 
* **Core APIs:**
  * `Sarvam AI` (Primary Multi-lingual STT & Translation)
  * `Groq / Llama 3 70b` (Coreference logic, LLM generation speed)
  * `BAAI bge-m3` Model (Local embedding vectors for RAG)
  * `FAISS` (In-memory blazing-fast nearest neighbor vector search)
  * `AssemblyAI` (Fallback STT for pre-recorded massive files and loudspeaker room diarization)

### 2. Live Meeting Data Flow (Minute-by-Minute)

#### Authentication & Setup
1. User opens the browser and enters their Name and Email. They optionally record a Name Pronunciation clip which is stored locally.
2. The Streamlit frontend issues a POST to `/api/auth/login`. FastAPI validates, creates a `User` db record, and returns a JWT token.
3. The user enters the Lobby. They click "Create Meeting" (yielding a 6-digit room code) or "Join Meeting" with a specific code. 

#### The Live Loop
1. **Audio Capture:** In the meeting dashboard, Streamlit utilizes modern `st.audio_input` or `streamlit-webrtc` to continuously sample the user's microphone every 30-60 seconds.
2. **Chunking & Upload:** The `.wav` buffer is uniquely hashed and uploaded to `/api/audio/chunk`. 
3. **STT Pipeline:** The FastAPI audio processor sends the chunk to Sarvam's AI endpoint. If Sarvam is down, it falls back to AssemblyAI. It receives the transcribed native text and standard english translation.
4. **LLM Rewrite Engine:** The chunk goes to Groq (`groq_client.resolve_coreferences`). Using the recent context buffer, it replaces "I", "me", "you" with correct names and ensures English loan words remain in English script.
5. **Database:** The refined chunk is saved to the SQLite async schema under `transcript_segments`.
6. **RAG Embedding:** The text is embedded and indexed into the per-meeting FAISS bucket `MeetingIndex` in memory.
7. **Broadcast:** The WebSocket Manager (`ws_manager`) pings the meeting channel: `{"type": "transcript_update"}`. All connected Streamlit clients (polling the websocket thread) rerender the transcript table instantly.

#### Intelligence Triggers
1. Every few minutes (or when requested by a user refresh trigger), the background task `_refresh_summary_task` triggers.
2. The transcript is pulled up to the last 15,000 characters. RAG document names are extracted. Both go to Groq with specific extraction prompts: `generate_summary`, `extract_action_items`, `extract_decisions`.
3. The database updates. A new WebSocket broadcast fires off. 
4. The frontend UI dynamically updates the Summary, Action Items, and Analytics tabs without missing a beat.

#### End Meeting
1. Host clicks "End Meeting & Share MoM" and enters `investor@vc.com`.
2. The frontend POSTs to `/api/intelligence/{meeting_id}/send-mom`.
3. The server uses `pdfkit` or pure HTML generation to compile the entire database into a beautiful corporate PDF template.
4. The system logs into an SMTP TLS Gmail connection, attaches the PDF, and sends it to the host, participants, and injected extra recipients.

---

## 🚀 Setting it Up (Local Environment)

### Prerequisites
* Python 3.12+ (or UV package manager)
* `ffmpeg` installed on your OS environment paths for audio format manipulation.
* API Keys for: Sarvam AI, Groq, AssemblyAI, and an App Password for a Gmail sending account.

### 1. Database and Environment
Clone the repo and configure your `.env` file in `server/.env`:
```ini
GROQ_API_KEY="gsk_"
SARVAM_API_KEY="sarvam_"
ASSEMBLYAI_API_KEY="api_"
SMTP_SERVER="smtp.gmail.com"
SMTP_PORT=587
SMTP_USER="your.robot@gmail.com"
SMTP_PASSWORD="app_password"
```

### 2. Boot Backend (FastAPI)
Open Terminal 1
```bash
cd server
pip install -r requirements.txt
python -m uvicorn app.main:app --reload --port 8000
```

### 3. Boot Frontend (Streamlit)
Open Terminal 2
```bash
cd client
pip install -r requirements.txt
python -m streamlit run app.py
```

### 4. Exposing to the World (Optional but Recommended)
If you are hosting a meeting for people outside your local WiFi, you need to expose your network.
* Use `ngrok` or `localtunnel` to tunnel port `8501`. 
* Go into `client/config.py` and update the `BASE_URL` or input the ngrok domain directly into the server URL box when generating the QR Code.

---

**Built with ❤️ for bilingual engineers.**
