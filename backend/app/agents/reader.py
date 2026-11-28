"""
Reader Agent — uses OpenAI structured extraction (gpt-5.6-terra) to pull
pain_weeks and physio_weeks from the clinical note.

Rules enforced in the system prompt:
  - Extract ONLY explicitly stated durations.
  - Never invent missing durations.
  - "No physiotherapy was tried" → physio_weeks = 0
  - Physiotherapy mentioned without duration → physio_weeks = null
  - Absent physiotherapy → physio_weeks = null
"""
import json
import time
from openai import OpenAI
from backend.app.config import OPENAI_API_KEY, OPENAI_MODEL
from backend.app.models.extraction import ClinicalExtraction
from backend.app.agents.wyres_telemetry import emit_wyres_trace

_client = OpenAI(api_key=OPENAI_API_KEY)

_SYSTEM_PROMPT = """You are a clinical-note extraction assistant.
Your ONLY job is to read the provided clinical note and extract exactly two fields:
  - pain_weeks:   integer or float — how many weeks of back pain are explicitly documented.
  - physio_weeks: integer, float, 0, or null.

Strict rules you MUST follow:
1. Extract ONLY information that is EXPLICITLY written in the note.
2. Never infer, estimate, or invent a value.
3. Never interpret another treatment (massage, chiropractic, acupuncture, etc.) as physiotherapy.
4. If the note says "No physiotherapy was tried" → physio_weeks = 0.
5. If physiotherapy is mentioned but no duration is given → physio_weeks = null.
6. If physiotherapy is completely absent from the note → physio_weeks = null.
7. Convert expressions such as "2 months" to weeks (2 months = 8 weeks).

Respond with a valid JSON object only, no explanation:
{"pain_weeks": <number or null>, "physio_weeks": <number or null>}
"""


def extract_from_note(clinical_note: str) -> ClinicalExtraction:
    """Call OpenAI and return a validated ClinicalExtraction."""
    start_ts = time.time()
    try:
        response = _client.chat.completions.create(
            model=OPENAI_MODEL,
            max_completion_tokens=256,
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": f"Clinical Note:\n{clinical_note}"},
            ],
        )
        raw_text = (response.choices[0].message.content or "").strip()
        try:
            data = json.loads(raw_text)
        except json.JSONDecodeError:
            # If the model returned something unexpected, default to nulls
            data = {"pain_weeks": None, "physio_weeks": None}
        extraction = ClinicalExtraction(**data)

        usage = getattr(response, "usage", None)
        prompt_tokens = getattr(usage, "prompt_tokens", 0) or 0
        completion_tokens = getattr(usage, "completion_tokens", 0) or 0
        total_tokens = getattr(usage, "total_tokens", prompt_tokens + completion_tokens) or 0

        emit_wyres_trace(
            name="mriiq:clinical-reader.chat.completions",
            run_type="llm",
            provider="openai",
            model=OPENAI_MODEL,
            feature="clinical-reader-agent",
            category="agentic_agent",
            openinference_kind="LLM",
            start_time=start_ts,
            end_time=time.time(),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            input_data={"clinical_note": clinical_note},
            output_data={
                "pain_weeks": extraction.pain_weeks,
                "physio_weeks": extraction.physio_weeks,
            },
            tags=["prior_auth", "clinical_reader", "extraction", "ai_agent"],
        )
        return extraction
    except Exception as exc:
        emit_wyres_trace(
            name="mriiq:clinical-reader.chat.completions",
            run_type="llm",
            provider="openai",
            model=OPENAI_MODEL,
            feature="clinical-reader-agent",
            category="agentic_agent",
            openinference_kind="LLM",
            start_time=start_ts,
            end_time=time.time(),
            status="error",
            error=str(exc),
            input_data={"clinical_note": clinical_note},
            tags=["prior_auth", "clinical_reader", "extraction", "error"],
        )
        raise
