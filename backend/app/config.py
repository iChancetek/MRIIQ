"""
Application config — loaded from .env / environment variables.
"""
import os
from dotenv import load_dotenv

load_dotenv()

OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "")
OPENAI_MODEL: str = os.getenv("OPENAI_MODEL", "gpt-5.6-terra")
OPENAI_TTS_MODEL: str = os.getenv("OPENAI_TTS_MODEL", "tts-1-hd")
OPENAI_TTS_VOICE: str = os.getenv("OPENAI_TTS_VOICE", "onyx")

# Wyres Live Telemetry Configuration (by ChanceTEK) with backward-compatibility aliases
WYRES_API_KEY: str = (
    os.getenv("WYRES_API_KEY")
    or os.getenv("CHANCETEK_IQ_API_KEY")
    or ""
).strip()
WYRES_PROJECT: str = (
    os.getenv("WYRES_PROJECT")
    or os.getenv("CHANCETEK_IQ_PROJECT")
    or "mriiq-fit"
).strip()
WYRES_ENVIRONMENT: str = (os.getenv("WYRES_ENVIRONMENT") or "production").strip()
WYRES_ENDPOINT: str = (
    os.getenv("WYRES_ENDPOINT")
    or os.getenv("CHANCETEK_IQ_ENDPOINT")
    or "https://wyres.us/v1/traces"
).strip()
_raw_wyres_tracing = (os.getenv("WYRES_TRACING", "true") or "true").strip().lower()
WYRES_TRACING: bool = bool(WYRES_API_KEY) and _raw_wyres_tracing not in ("false", "0", "no", "off")

if not OPENAI_API_KEY:
    raise RuntimeError("OPENAI_API_KEY is not set. Add it to .env before running.")

if OPENAI_MODEL != "gpt-5.6-terra":
    raise RuntimeError(
        f"OPENAI_MODEL is '{OPENAI_MODEL}' but this project requires 'gpt-5.6-terra'. "
        "Update OPENAI_MODEL in your .env file."
    )
