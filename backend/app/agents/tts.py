"""
TTS Agent — generates spoken audio for the proposed recommendation/reason.
Uses OpenAI TTS. Output is MP3 bytes returned to the caller.
TTS is an accessibility/output feature only — it does NOT change the decision.
"""
import time
from openai import OpenAI
from backend.app.config import OPENAI_API_KEY, OPENAI_TTS_MODEL, OPENAI_TTS_VOICE
from backend.app.agents.wyres_telemetry import emit_wyres_trace, estimate_openai_cost

_client = OpenAI(api_key=OPENAI_API_KEY)


def speak_recommendation(recommendation: str, denial_reasons: list[str]) -> bytes:
    """
    Convert the proposed recommendation to speech.
    Returns raw MP3 bytes.
    """
    start_ts = time.time()
    if recommendation == "APPROVE":
        text = (
            "Proposed recommendation: Approve. "
            "The plan is active and both required durations meet the six-week requirement."
        )
    else:
        reasons_text = " ".join(denial_reasons)
        text = (
            f"Proposed recommendation: Deny. "
            f"The following criteria were not met: {reasons_text}"
        )

    try:
        response = _client.audio.speech.create(
            model=OPENAI_TTS_MODEL,
            voice=OPENAI_TTS_VOICE,
            input=text,
        )
        audio_bytes = response.content
        emit_wyres_trace(
            name="mriiq:voice-briefing.tts",
            run_type="llm",
            provider="openai",
            model=OPENAI_TTS_MODEL,
            feature="clinical-voice-briefing-tts",
            category="voice_tts",
            openinference_kind="LLM",
            start_time=start_ts,
            end_time=time.time(),
            estimated_cost=estimate_openai_cost(OPENAI_TTS_MODEL, tts_characters=len(text)),
            input_data={"voice": OPENAI_TTS_VOICE, "recommendation": recommendation, "character_count": len(text)},
            output_data={"audio_bytes": len(audio_bytes), "format": "audio/mpeg"},
            tags=["ai_assistant", "voice_tts", "openai_tts"],
            metadata={"voice": OPENAI_TTS_VOICE},
        )
        return audio_bytes
    except Exception as exc:
        emit_wyres_trace(
            name="mriiq:voice-briefing.tts",
            run_type="llm",
            provider="openai",
            model=OPENAI_TTS_MODEL,
            feature="clinical-voice-briefing-tts",
            category="voice_tts",
            openinference_kind="LLM",
            start_time=start_ts,
            end_time=time.time(),
            status="error",
            error=str(exc),
            input_data={"voice": OPENAI_TTS_VOICE, "character_count": len(text)},
            tags=["ai_assistant", "voice_tts", "openai_tts", "error"],
        )
        raise


def speak_text(text: str) -> bytes:
    """
    Convert arbitrary text (e.g. SOAP clinical note or RAG answer) to speech.
    Returns raw MP3 bytes.
    """
    start_ts = time.time()
    clean_text = text.replace("*", "").replace("_", "").replace("#", "").strip()
    if not clean_text:
        clean_text = "No content provided for speech synthesis."

    truncated = clean_text[:4096]
    try:
        response = _client.audio.speech.create(
            model=OPENAI_TTS_MODEL,
            voice=OPENAI_TTS_VOICE,
            input=truncated,
        )
        audio_bytes = response.content
        emit_wyres_trace(
            name="mriiq:voice-briefing.tts",
            run_type="llm",
            provider="openai",
            model=OPENAI_TTS_MODEL,
            feature="clinical-voice-briefing-tts",
            category="voice_tts",
            openinference_kind="LLM",
            start_time=start_ts,
            end_time=time.time(),
            estimated_cost=estimate_openai_cost(OPENAI_TTS_MODEL, tts_characters=len(truncated)),
            input_data={"voice": OPENAI_TTS_VOICE, "character_count": len(truncated)},
            output_data={"audio_bytes": len(audio_bytes), "format": "audio/mpeg"},
            tags=["ai_assistant", "voice_tts", "openai_tts"],
            metadata={"voice": OPENAI_TTS_VOICE},
        )
        return audio_bytes
    except Exception as exc:
        emit_wyres_trace(
            name="mriiq:voice-briefing.tts",
            run_type="llm",
            provider="openai",
            model=OPENAI_TTS_MODEL,
            feature="clinical-voice-briefing-tts",
            category="voice_tts",
            openinference_kind="LLM",
            start_time=start_ts,
            end_time=time.time(),
            status="error",
            error=str(exc),
            input_data={"voice": OPENAI_TTS_VOICE, "character_count": len(truncated)},
            tags=["ai_assistant", "voice_tts", "openai_tts", "error"],
        )
        raise

