"""
STT Agent — transcribes spoken clinical audio using OpenAI Whisper (whisper-1).
Supports WEBM, WAV, MP3, MP4, M4A audio inputs.
Primed with clinical domain vocabulary (SOAP notes, CPT 72148, SLR, etc.).
"""
from io import BytesIO
import time
from openai import OpenAI
from backend.app.config import OPENAI_API_KEY
from backend.app.agents.wyres_telemetry import emit_wyres_trace, estimate_openai_cost

_client = OpenAI(api_key=OPENAI_API_KEY)

CLINICAL_STT_PROMPT = (
    "Physician clinical documentation, SOAP notes, Lumbar Spine MRI, CPT 72148, "
    "radiculopathy, Straight Leg Raise test, SLR, conservative physical therapy, "
    "ICD-10 M54.16, Prior Authorization."
)


def transcribe_audio(audio_bytes: bytes, filename: str = "audio.webm") -> str:
    """
    Transcribe raw audio bytes using OpenAI Whisper.
    Returns the transcription text string.
    """
    if not audio_bytes or len(audio_bytes) < 400:
        return ""

    start_ts = time.time()
    audio_file = BytesIO(audio_bytes)
    audio_file.name = filename

    try:
        transcription = _client.audio.transcriptions.create(
            model="whisper-1",
            file=audio_file,
            prompt=CLINICAL_STT_PROMPT,
            language="en",
        )
        text = (transcription.text or "").strip()
        duration_sec = getattr(transcription, "duration", None)
        est_seconds = float(duration_sec) if isinstance(duration_sec, (int, float)) else max(1.0, len(audio_bytes) / 16000.0)
        emit_wyres_trace(
            name="mriiq:ai-scribe.whisper_stt",
            run_type="llm",
            provider="openai",
            model="whisper-1",
            feature="clinical-ai-scribe-stt",
            category="voice_stt",
            openinference_kind="LLM",
            start_time=start_ts,
            end_time=time.time(),
            estimated_cost=estimate_openai_cost("whisper-1", stt_seconds=est_seconds),
            input_data={"filename": filename, "audio_bytes": len(audio_bytes), "language": "en"},
            output_data={"transcript_length": len(text), "duration_seconds": est_seconds},
            tags=["ai_assistant", "voice_stt", "whisper"],
        )
        return text
    except Exception as exc:
        emit_wyres_trace(
            name="mriiq:ai-scribe.whisper_stt",
            run_type="llm",
            provider="openai",
            model="whisper-1",
            feature="clinical-ai-scribe-stt",
            category="voice_stt",
            openinference_kind="LLM",
            start_time=start_ts,
            end_time=time.time(),
            status="error",
            error=str(exc),
            input_data={"filename": filename, "audio_bytes": len(audio_bytes)},
            tags=["ai_assistant", "voice_stt", "whisper", "error"],
        )
        raise
