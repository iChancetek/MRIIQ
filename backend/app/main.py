"""
FastAPI application — REST API for the MRI Prior Authorization system.
All OpenAI API calls happen server-side. The frontend never receives OPENAI_API_KEY.
"""
import time
import uuid
import base64
from pathlib import Path
from typing import Any, Dict
from fastapi import FastAPI, HTTPException, UploadFile, File, Body
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles

from backend.app.config import OPENAI_MODEL
from backend.app.models.extraction import (
    AuthRequest, ReviewRequest, AuthResponse, FinalOutcomeResponse,
    RagRequest, RagResponse,
)
from backend.app.graph.workflow import workflow_graph, rag_graph
from backend.app.agents.tts import speak_recommendation, speak_text
from backend.app.agents.stt import transcribe_audio
from backend.app.agents.rag import query_clinical_rag
from backend.app.agents.wyres_telemetry import (
    create_trace_id,
    emit_wyres_trace,
    wyres_trace_context,
)

app = FastAPI(
    title="MRI Prior Authorization API",
    version="1.0.0",
    description="Deterministic prior authorization with LangGraph + OpenAI gpt-5.6-terra + MCP",
)

origins = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://mriiq.fit:3000",
    "https://mriiq.fit",
    "https://www.mriiq.fit",
    "https://mriiq--quantiq221.us-east4.hosted.app",
    "https://api.mriiq.fit",
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_origin_regex=r"https?://(localhost|127\.0\.0\.1|.*mriiq\.fit|.*hosted\.app)(:\d+)?",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

_MOCK_PDFS_DIR = Path(__file__).resolve().parents[2] / "data" / "mock-pdfs"
if _MOCK_PDFS_DIR.exists():
    app.mount("/mock-pdfs", StaticFiles(directory=str(_MOCK_PDFS_DIR)), name="mock-pdfs")


@app.get("/health")
def health():
    return {"status": "ok", "service": "mri-prior-auth"}


@app.post("/api/authorize", response_model=AuthResponse)
def authorize(req: AuthRequest):
    """
    Phase 1: Run the workflow up to the human-review interrupt.
    Returns the extracted facts and proposed recommendation for review.
    """
    start_ts = time.time()
    thread_id = str(uuid.uuid4())
    trace_id = create_trace_id()
    config = {"configurable": {"thread_id": thread_id}}

    initial_state = {
        "patient_id": req.patient_id,
        "clinical_note": req.clinical_note,
    }

    try:
        with wyres_trace_context(trace_id=trace_id, parent_run_id=trace_id):
            # Run up to interrupt_before=["apply_review"]
            snapshot = workflow_graph.invoke(initial_state, config)

        state = snapshot if isinstance(snapshot, dict) else snapshot.__dict__

        emit_wyres_trace(
            run_id=trace_id,
            trace_id=trace_id,
            parent_run_id=None,
            name="mriiq:langgraph.prior_auth_workflow",
            run_type="agent",
            provider="openai",
            model=OPENAI_MODEL,
            feature="prior-auth-langgraph-agent",
            category="agentic_agent",
            openinference_kind="AGENT",
            start_time=start_ts,
            end_time=time.time(),
            input_data={
                "patient_id": req.patient_id,
                "note_length": len(req.clinical_note or ""),
            },
            output_data={
                "thread_id": thread_id,
                "recommendation": state.get("recommendation", ""),
                "pain_weeks": state.get("pain_weeks"),
                "physio_weeks": state.get("physio_weeks"),
                "denial_count": len(state.get("denial_reasons", [])),
            },
            tags=["langgraph", "prior_auth", "agentic_agent", "orchestrator"],
            metadata={"thread_id": thread_id},
        )

        return AuthResponse(
            thread_id=thread_id,
            patient=state.get("patient", {}),
            pain_weeks=state.get("pain_weeks"),
            physio_weeks=state.get("physio_weeks"),
            recommendation=state.get("recommendation", ""),
            denial_reasons=state.get("denial_reasons", []),
            error=state.get("error", ""),
        )
    except Exception as exc:
        emit_wyres_trace(
            run_id=trace_id,
            trace_id=trace_id,
            parent_run_id=None,
            name="mriiq:langgraph.prior_auth_workflow",
            run_type="agent",
            provider="openai",
            model=OPENAI_MODEL,
            feature="prior-auth-langgraph-agent",
            category="agentic_agent",
            openinference_kind="AGENT",
            start_time=start_ts,
            end_time=time.time(),
            status="error",
            error=str(exc),
            input_data={"patient_id": req.patient_id},
            tags=["langgraph", "prior_auth", "agentic_agent", "error"],
        )
        raise


@app.post("/api/review", response_model=FinalOutcomeResponse)
def review(req: ReviewRequest):
    """
    Phase 2: Resume the interrupted workflow with the human reviewer's decision.
    Returns the final outcome string.
    """
    start_ts = time.time()
    config = {"configurable": {"thread_id": req.thread_id}}

    resume_decision = "yes" if req.decision.lower() in ("yes", "y", "approve") else "no"

    # Resume the graph by updating state and invoking to completion
    workflow_graph.update_state(config, {"human_decision": resume_decision})
    result = workflow_graph.invoke(None, config)
    state = result if isinstance(result, dict) else result.__dict__
    final = state.get("final_outcome", "Unknown outcome")

    emit_wyres_trace(
        name="mriiq:hitl-review.submit",
        run_type="chain",
        provider="mriiq-hitl",
        model="human-in-the-loop",
        feature="hitl-reviewer-checkpoint",
        category="hitl",
        openinference_kind="CHAIN",
        start_time=start_ts,
        end_time=time.time(),
        input_data={
            "patient_id": req.patient_id,
            "thread_id": req.thread_id,
            "decision": resume_decision,
        },
        output_data={"final_outcome": final},
        tags=["langgraph", "hitl", "human_review", "prior_auth"],
    )

    return FinalOutcomeResponse(final_outcome=final)


@app.post("/api/tts")
def text_to_speech(recommendation: str = None, denial_reasons: list[str] = None, text: str = None):
    """
    TTS endpoint — returns MP3 audio.
    Supports arbitrary clinical text (e.g. SOAP notes, RAG answers) or prior-auth recommendation.
    Accessibility feature only; does not change the authorization decision.
    """
    if text:
        audio_bytes = speak_text(text)
    else:
        rec = recommendation or "APPROVE"
        reasons = denial_reasons or []
        audio_bytes = speak_recommendation(rec, reasons)
    return Response(content=audio_bytes, media_type="audio/mpeg")


@app.post("/api/stt")
async def speech_to_text(audio: UploadFile = File(...)):
    """
    STT endpoint — transcribes clinical audio using OpenAI Whisper (whisper-1).
    Primed with clinical vocabulary for SOAP notes, SLR test, radiculopathy, etc.
    """
    audio_bytes = await audio.read()
    filename = audio.filename or "recording.webm"
    text = transcribe_audio(audio_bytes, filename=filename)
    return {"text": text, "model": "whisper-1"}


from backend.app.models.extraction import (
    AuthRequest, ReviewRequest, AuthResponse, FinalOutcomeResponse,
    RagRequest, RagResponse, MemoryUpdateRequest, MemoryListResponse,
    PurgeMemoryResponse,
)
from backend.app.agents.rag import (
    query_clinical_rag, load_long_term_memories, add_patient_memory,
    purge_patient_memories,
)


@app.post("/api/rag", response_model=RagResponse)
def rag_endpoint(req: RagRequest):
    """
    RAG endpoint querying SOAP clinical documentation with Dual Memory in Python.
    - Short-Term Memory: conversation history within the current session.
    - Long-Term Memory: persistent patient clinical memory bank.
    """
    return query_clinical_rag(
        patient_id=req.patient_id,
        question=req.question,
        short_term_history=req.short_term_history,
        custom_memories=req.custom_memories,
    )


@app.get("/api/rag/memories", response_model=MemoryListResponse)
def get_memories_endpoint(patient_id: str = "P001"):
    """
    Retrieve persistent long-term memories for a patient.
    """
    memories = load_long_term_memories(patient_id)
    return MemoryListResponse(patient_id=patient_id, memories=memories)


@app.post("/api/rag/memories", response_model=MemoryListResponse)
def add_memory_endpoint(req: MemoryUpdateRequest):
    """
    Add a new persistent long-term memory for a patient.
    """
    updated = add_patient_memory(req.patient_id, req.memory)
    return MemoryListResponse(patient_id=req.patient_id, memories=updated)


@app.delete("/api/rag/memories", response_model=PurgeMemoryResponse)
def delete_memories_endpoint(patient_id: str = "P001"):
    """
    Purge persistent clinical memories for a patient pursuant to GDPR Article 17 (Right to Erasure).
    """
    from datetime import datetime, timezone
    purge_patient_memories(patient_id)
    return PurgeMemoryResponse(
        success=True,
        patient_id=patient_id,
        message=f"All clinical memories for {patient_id} successfully purged under GDPR Article 17.",
        timestamp=datetime.now(timezone.utc).isoformat(),
        compliance={
            "gdpr_article_17": True,
            "audit_logged": True,
        },
    )


@app.post("/api/telemetry")
def telemetry_relay(payload: Dict[str, Any] = Body(default={})):
    """
    Server-side relay for client-side AI fallback metrics (e.g., Web Speech TTS/STT).
    Keeps WYRES_API_KEY strictly server-side with HIPAA PHI redaction.
    """
    allowed = {
        "web-speech-tts-fallback": {
            "name": "mriiq:voice-briefing.web_speech_tts",
            "run_type": "tool",
            "provider": "browser-web-speech",
            "model": "speechSynthesis",
            "feature": "clinical-voice-briefing-tts",
            "category": "voice_tts",
            "tags": ["ai_assistant", "voice_tts", "web_speech_fallback"],
        },
        "web-speech-stt-fallback": {
            "name": "mriiq:ai-scribe.web_speech_stt",
            "run_type": "tool",
            "provider": "browser-web-speech",
            "model": "SpeechRecognition",
            "feature": "clinical-ai-scribe-stt",
            "category": "voice_stt",
            "tags": ["ai_assistant", "voice_stt", "web_speech_fallback"],
        },
    }
    spec = allowed.get(str(payload.get("event", "")))
    if not spec:
        raise HTTPException(status_code=400, detail="Unsupported telemetry event")

    end_ts = time.time()
    latency_ms = payload.get("latencyMs", 0)
    dur_s = min(float(latency_ms) / 1000.0, 300.0) if isinstance(latency_ms, (int, float)) and latency_ms >= 0 else 0.0
    run_id, _ = emit_wyres_trace(
        name=spec["name"],
        run_type=spec["run_type"],
        provider=spec["provider"],
        model=spec["model"],
        feature=spec["feature"],
        category=spec["category"],
        start_time=end_ts - dur_s,
        end_time=end_ts,
        status="error" if payload.get("status") == "error" else "success",
        error=payload.get("error") if isinstance(payload.get("error"), str) else None,
        input_data=payload.get("input") if isinstance(payload.get("input"), dict) else {},
        output_data=payload.get("output") if isinstance(payload.get("output"), dict) else {},
        tags=spec["tags"],
        metadata={"source": "browser-client"},
    )
    return {"status": "accepted", "id": run_id}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("backend.app.main:app", host="0.0.0.0", port=8000, reload=True)
