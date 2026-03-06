"""
app/services/groq_client.py — Groq LLM Intelligence Service
Uses Llama-3.3-70b-versatile for meeting intelligence.
"""
from __future__ import annotations

import json
import logging
import re
from typing import List, Optional

from groq import AsyncGroq

from app.core.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

_client: Optional[AsyncGroq] = None


def get_groq_client() -> AsyncGroq:
    global _client
    if _client is None:
        if not settings.GROQ_API_KEY:
            raise RuntimeError("GROQ_API_KEY is not configured")
        _client = AsyncGroq(api_key=settings.GROQ_API_KEY)
    return _client


# ── System Prompt ──────────────────────────────────────────────────────────
_SYSTEM_PROMPT = """You are IndicMeet AI, an expert meeting intelligence assistant specializing in
multilingual Indian meetings, especially Tamil-English code-mixed conversations.

Your responses must be:
- Concise, accurate, and structured
- In English (translate Indian language content)
- JSON-formatted when requested
- Factual (only reference what was actually said)"""


async def _chat(system: str, user_content: str, max_tokens: int = None) -> str:
    """Core helper: send a chat completion request to Groq."""
    client = get_groq_client()
    response = await client.chat.completions.create(
        model=settings.GROQ_MODEL,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user_content},
        ],
        max_tokens=max_tokens or settings.GROQ_MAX_TOKENS,
        temperature=0.3,
    )
    return response.choices[0].message.content.strip()


# ── Public Intelligence Functions ──────────────────────────────────────────

async def generate_summary(transcript_segments: List[dict], meeting_title: str = "", document_context: str = "") -> str:
    """Generate a rolling meeting summary from transcript segments."""
    if not transcript_segments:
        return "No transcript available yet."

    transcript_text = _format_transcript(transcript_segments[-150:])  # Truncate to last ~150 segments to avoid token limits
    doc_injection = f"\nRelevant Background Documents:\n{document_context}\n" if document_context else ""
    prompt = f"""Meeting Title: {meeting_title or 'Untitled Meeting'}{doc_injection}

Transcript:
{transcript_text}

Generate a concise, well-structured meeting summary covering:
1. Main topics discussed
2. Key points and insights
3. Consensus reached
4. Open questions

Keep it under 400 words. Use bullet points."""

    try:
        return await _chat(_SYSTEM_PROMPT, prompt, max_tokens=1024)
    except Exception as exc:
        logger.error("Groq summary error: %s", exc)
        return "Summary generation failed. Please try again."


async def extract_action_items(transcript_segments: List[dict], document_context: str = "") -> List[dict]:
    """
    Extract action items from transcript and return as structured JSON list.
    Each item: {"description": str, "assignee": str|null, "due_date": str|null}
    """
    if not transcript_segments:
        return []

    transcript_text = _format_transcript(transcript_segments[-200:]) # Limit transcript length
    doc_injection = f"\nRelevant Background Documents:\n{document_context}\n" if document_context else ""
    prompt = f"""{doc_injection}Transcript:
{transcript_text}

Extract ALL action items, tasks, and commitments from this meeting transcript.
Return ONLY a JSON array with this exact structure:
[
  {{
    "description": "Clear description of what needs to be done",
    "assignee": "Person responsible (or null if unclear)",
    "due_date": "When it's due (or null if not mentioned)"
  }}
]
If there are no action items, return an empty array: []"""

    try:
        raw = await _chat(_SYSTEM_PROMPT, prompt, max_tokens=2048)
        # Clean markdown code blocks if the LLM wrapped the JSON
        match = re.search(r'```(?:json)?\s*(.*?)\s*```', raw, re.DOTALL)
        if match:
            raw = match.group(1)
            
        # Extract JSON array bounds from response
        start = raw.find("[")
        end = raw.rfind("]") + 1
        if start >= 0 and end > start:
            return json.loads(raw[start:end])
    except (json.JSONDecodeError, Exception) as exc:
        logger.error("Groq action items extraction error: %s", exc)
    return []


async def extract_decisions(transcript_segments: List[dict], document_context: str = "") -> List[dict]:
    """
    Extract key decisions from the meeting.
    Returns: [{"decision": str, "context": str|null}]
    """
    if not transcript_segments:
        return []

    transcript_text = _format_transcript(transcript_segments[-200:])
    doc_injection = f"\nRelevant Background Documents:\n{document_context}\n" if document_context else ""
    prompt = f"""{doc_injection}Transcript:
{transcript_text}

Extract all KEY DECISIONS made in this meeting.
Return ONLY a JSON array:
[
  {{
    "decision": "What was decided",
    "context": "Brief context or rationale (or null)"
  }}
]
If no decisions were made, return: []"""

    try:
        raw = await _chat(_SYSTEM_PROMPT, prompt, max_tokens=1024)
        match = re.search(r'```(?:json)?\s*(.*?)\s*```', raw, re.DOTALL)
        if match:
            raw = match.group(1)
            
        start = raw.find("[")
        end = raw.rfind("]") + 1
        if start >= 0 and end > start:
            return json.loads(raw[start:end])
    except (json.JSONDecodeError, Exception) as exc:
        logger.error("Groq decisions extraction error: %s", exc)
    return []


async def answer_question(
    question: str,
    context_segments: List[dict],
    meeting_title: str = "",
) -> str:
    """
    Answer a question about the meeting using retrieved RAG context segments.
    """
    if not context_segments:
        return "I don't have enough context from the meeting to answer that question."

    context_text = _format_transcript(context_segments)
    prompt = f"""Meeting: {meeting_title or 'Untitled'}

Relevant transcript excerpts:
{context_text}

Question: {question}

Answer the question based ONLY on the transcript content above. 
If the answer cannot be found in the transcript, say so clearly.
Be concise and direct."""

    try:
        return await _chat(_SYSTEM_PROMPT, prompt, max_tokens=1024)
    except Exception as exc:
        logger.error("Groq Q&A error: %s", exc)
        return "Unable to answer at this time. Please try again."


async def generate_meeting_title(transcript_text: str) -> str:
    """Auto-generate a meeting title from the first transcript segment."""
    prompt = f"""Based on this meeting transcript snippet, suggest a brief, professional meeting title (max 60 chars):

{transcript_text[:500]}

Return ONLY the title, nothing else."""
    try:
        return await _chat(_SYSTEM_PROMPT, prompt, max_tokens=60)
    except Exception:
        return "Team Meeting"


async def resolve_coreferences(current_text: str, past_context: str, current_speaker_name: str = "Unknown") -> str:
    """
    Rewrite the current transcript text to explicitly replace vague pronouns
    ('he', 'she', 'they', 'it', 'I', 'you') with the actual names referenced in the past context.
    """
    if not past_context.strip():
        # If no context but we have a speaker name, at least try to replace 'I/me'
        past_context = "No previous context. This is the first sentence."

    # Truncate if very long (rough char count for ~2000 tokens limit)
    max_input_chars = 2000 * 3
    if len(current_text) > max_input_chars:
        current_text = current_text[:max_input_chars]
    if len(past_context) > max_input_chars:
        past_context = past_context[:max_input_chars]

    prompt = f"""You are a seamless transcript editor specializing in Indian code-mixed languages.

Recent Meeting Context (for reference only):
{past_context}

The person currently speaking is: {current_speaker_name}

New Spoken Transcript:
{current_text}

Task:
You must return the slightly rewritten "New Spoken Transcript" applying these TWO rules:
1. PRONOUN TRACKING: The person speaking is '{current_speaker_name}'. When this speaker says vague pronouns like 'I', 'me', or 'my', rewrite it accurately as {current_speaker_name}. If they say 'you', 'he', 'she', 'they', look at the `Recent Meeting Context` to determine exactly who they are conversing with or referring to, and replace the pronoun with that specific person's exact name. Keep it conversational.
   - CRITICAL: DO NOT modify, translate, or replace any proper nouns or names (e.g. "Luffy", "Abdul", "Neshant") that the speaker ACTUALLY said in the transcript. Only replace VAGUE pronouns ('I', 'you', 'he').
   
2. CODE-MIXING RESTORATION: In Indic languages (Tamil, Hindi, etc.), people frequently use English loan words (e.g., "college", "laptop", "office", "paper presentation", "project"). If the STT incorrectly forced these common English loan-words or phrases into pure native script (transliterated or translated), you MUST rewrite those specific words back into English script while keeping the rest of the sentence in the native script.
Example: Convert "நான் கல்லூரி மாணவன்" or "நான் காலேஜ் மாணவன்" -> "நான் college மாணவன்". Convert "நீங்கள் project செய்து வாருங்கள்" -> "நீங்கள் project செய்து வாருங்கள்".

DO NOT summarize. Keep the exact tone, language structure, and conversational flow.
If neither rule applies, return the "New Spoken Transcript" exactly as is.

Return ONLY the rewritten transcript string without any conversational filler, quotes, or explanations."""

    try:
        # Temperature 0.1 for high fidelity rewrite
        client = get_groq_client()
        # Define max_tokens for the output
        output_max_tokens = 1024
        response = await client.chat.completions.create(
            model=settings.GROQ_MODEL,
            messages=[
                {"role": "system", "content": "You are a specialized coreference resolution AI."},
                {"role": "user", "content": prompt},
            ],
            max_tokens=output_max_tokens,
            temperature=0.1,
        )
        rewritten = response.choices[0].message.content.strip()
        # Fallback if it hallucinated something wild
        if len(rewritten) < 5 and len(current_text) > 20:
             return current_text

        # Safely truncate if necessary, assuming 1 token is roughly 3 characters
        if output_max_tokens > 0 and len(rewritten) > output_max_tokens * 3:
            rewritten = rewritten[: output_max_tokens * 3]

        return rewritten
    except Exception as exc:
        logger.error("Groq coreference resolution error: %s", exc)
        return current_text


# ── Helpers ────────────────────────────────────────────────────────────────
def _format_transcript(segments: List[dict]) -> str:
    """Format transcript segments as readable speaker-labeled text."""
    lines = []
    for seg in segments:
        speaker = seg.get("speaker_name") or seg.get("speaker_label") or "Unknown"
        text = seg.get("text", "").strip()
        if text:
            lines.append(f"[{speaker}]: {text}")
    return "\n".join(lines) if lines else "No transcript content."
