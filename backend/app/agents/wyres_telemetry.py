"""
wyres_telemetry.py — Wyres.us Live AI Telemetry & Distributed Tracing Client (by ChanceTEK)

Streams real-time spans for MRIIQ.fit Python Agentic AI Agents, LangGraph StateGraph
nodes, MCP Tool executions, Clinical RAG Copilot, Security Guardrails, Vision OCR,
Whisper STT, OpenAI TTS, and Human-in-the-Loop (HITL) reviews to Wyres.us (/v1/traces).

Design Guarantees:
- Zero additional third-party dependencies (uses Python stdlib urllib + threading).
- Recursive HIPAA Safe Harbor PHI redaction via phi_vault.mask_phi before egress.
- Non-blocking background thread delivery with bounded timeout; never raises into app logic.
- Supports WYRES_* env vars and CHANCETEK_IQ_* backward-compatibility aliases.
"""
from __future__ import annotations

import contextvars
import json
import os
import threading
import time
import urllib.request
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, Iterator, List, Optional

from backend.app.agents.phi_vault import mask_phi

DEFAULT_PROJECT = "mriiq-fit"
DEFAULT_ENDPOINT = "https://wyres.us/v1/traces"
REQUEST_TIMEOUT_SECONDS = 4.0
MAX_STRING_LEN = 2000

_current_trace_id: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar(
    "wyres_trace_id", default=None
)
_current_parent_run_id: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar(
    "wyres_parent_run_id", default=None
)


def get_wyres_config() -> Dict[str, Any]:
    api_key = (
        os.getenv("WYRES_API_KEY")
        or os.getenv("CHANCETEK_IQ_API_KEY")
        or ""
    ).strip()
    project = (
        os.getenv("WYRES_PROJECT")
        or os.getenv("CHANCETEK_IQ_PROJECT")
        or DEFAULT_PROJECT
    ).strip() or DEFAULT_PROJECT
    endpoint = (
        os.getenv("WYRES_ENDPOINT")
        or os.getenv("CHANCETEK_IQ_ENDPOINT")
        or DEFAULT_ENDPOINT
    ).strip() or DEFAULT_ENDPOINT
    environment = (os.getenv("WYRES_ENVIRONMENT") or "production").strip() or "production"
    raw_flag = (os.getenv("WYRES_TRACING", "true") or "true").strip().lower()
    enabled = bool(api_key) and raw_flag not in ("false", "0", "no", "off")
    return {
        "enabled": enabled,
        "api_key": api_key,
        "project": project,
        "environment": environment,
        "endpoint": endpoint,
    }


def create_trace_id() -> str:
    return str(uuid.uuid4())


def get_active_trace_ids() -> tuple[Optional[str], Optional[str]]:
    return _current_trace_id.get(), _current_parent_run_id.get()


@contextmanager
def wyres_trace_context(
    trace_id: Optional[str] = None,
    parent_run_id: Optional[str] = None,
) -> Iterator[tuple[str, Optional[str]]]:
    """Bind trace_id and parent_run_id to contextvars for nested agent/tool spans."""
    resolved_trace = trace_id or _current_trace_id.get() or create_trace_id()
    resolved_parent = parent_run_id if parent_run_id is not None else _current_parent_run_id.get()
    tok_trace = _current_trace_id.set(resolved_trace)
    tok_parent = _current_parent_run_id.set(resolved_parent)
    try:
        yield resolved_trace, resolved_parent
    finally:
        _current_trace_id.reset(tok_trace)
        _current_parent_run_id.reset(tok_parent)


def estimate_openai_cost(
    model: str,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    *,
    tts_characters: int = 0,
    stt_seconds: float = 0.0,
) -> float:
    m = (model or "").lower()
    if tts_characters > 0:
        rate_per_1k = 0.03 if "hd" in m else 0.015
        return round((tts_characters / 1000.0) * rate_per_1k, 6)
    if stt_seconds > 0:
        return round((stt_seconds / 60.0) * 0.006, 6)
    if prompt_tokens <= 0 and completion_tokens <= 0:
        return 0.0

    input_per_m = 2.5
    output_per_m = 10.0
    if "mini" in m or "nano" in m or "flash" in m:
        input_per_m = 0.15
        output_per_m = 0.6
    elif "terra" in m or "gpt-5" in m:
        input_per_m = 1.25
        output_per_m = 5.0

    cost = (prompt_tokens / 1_000_000.0) * input_per_m + (
        completion_tokens / 1_000_000.0
    ) * output_per_m
    return round(cost, 6)


def _redact_value(value: Any, depth: int = 0) -> Any:
    if depth > 5 or value is None:
        return value
    if isinstance(value, str):
        trimmed = value if len(value) <= MAX_STRING_LEN else f"{value[:MAX_STRING_LEN]}...[truncated]"
        masked, _, _ = mask_phi(trimmed)
        return masked
    if isinstance(value, list):
        return [_redact_value(item, depth + 1) for item in value[:20]]
    if isinstance(value, tuple):
        return [_redact_value(item, depth + 1) for item in list(value)[:20]]
    if isinstance(value, dict):
        out: Dict[str, Any] = {}
        for k, v in value.items():
            key_str = str(k)
            lower_k = key_str.lower()
            if "api_key" in lower_k or "apikey" in lower_k or "authorization" in lower_k:
                out[key_str] = "[REDACTED]"
            else:
                out[key_str] = _redact_value(v, depth + 1)
        return out
    if isinstance(value, (int, float, bool)):
        return value
    masked, _, _ = mask_phi(str(value)[:MAX_STRING_LEN])
    return masked


def _default_openinference_kind(run_type: str) -> str:
    return {
        "llm": "LLM",
        "agent": "AGENT",
        "retriever": "RETRIEVER",
        "tool": "TOOL",
        "chain": "CHAIN",
    }.get(run_type, "CHAIN")


def _iso_utc(ts_seconds: float) -> str:
    return datetime.fromtimestamp(ts_seconds, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def build_wyres_payload(
    *,
    name: str,
    run_type: str,
    provider: str,
    model: str,
    feature: str,
    category: str,
    start_time: float,
    end_time: Optional[float] = None,
    run_id: Optional[str] = None,
    trace_id: Optional[str] = None,
    parent_run_id: Optional[str] = None,
    status: Optional[str] = None,
    error: Optional[str] = None,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    total_tokens: Optional[int] = None,
    estimated_cost: Optional[float] = None,
    input_data: Optional[Dict[str, Any]] = None,
    output_data: Optional[Dict[str, Any]] = None,
    tags: Optional[List[str]] = None,
    metadata: Optional[Dict[str, Any]] = None,
    openinference_kind: Optional[str] = None,
    config: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    cfg = config or get_wyres_config()
    resolved_id = run_id or str(uuid.uuid4())
    active_trace, active_parent = get_active_trace_ids()
    resolved_trace = trace_id or active_trace or resolved_id
    resolved_parent = parent_run_id if parent_run_id is not None else active_parent
    if resolved_parent == resolved_id:
        resolved_parent = None

    resolved_end = end_time if end_time is not None else time.time()
    resolved_start = min(start_time, resolved_end)
    latency_ms = max(0, int(round((resolved_end - resolved_start) * 1000)))

    p_tok = max(0, int(prompt_tokens or 0))
    c_tok = max(0, int(completion_tokens or 0))
    t_tok = max(0, int(total_tokens if total_tokens is not None else p_tok + c_tok))

    cost = (
        float(estimated_cost)
        if estimated_cost is not None
        else estimate_openai_cost(model, p_tok, c_tok)
    )

    sanitized_input = _redact_value(input_data or {})
    sanitized_output = _redact_value(output_data or {})
    if isinstance(sanitized_output, dict) and t_tok > 0 and "token_usage" not in sanitized_output:
        sanitized_output["token_usage"] = {
            "prompt_tokens": p_tok,
            "completion_tokens": c_tok,
            "total_tokens": t_tok,
        }

    sanitized_error = None
    if error:
        sanitized_error, _, _ = mask_phi(str(error)[:MAX_STRING_LEN])

    base_tags = [
        cfg["project"],
        cfg["environment"],
        provider,
        run_type,
        category,
        "wyres",
        "mriiq.fit",
        "python_backend",
    ]
    all_tags: List[str] = []
    seen = set()
    for t in base_tags + list(tags or []):
        if isinstance(t, str) and t.strip() and t.strip() not in seen:
            seen.add(t.strip())
            all_tags.append(t.strip())

    extra_meta = _redact_value(metadata or {})
    if not isinstance(extra_meta, dict):
        extra_meta = {}

    kind = openinference_kind or _default_openinference_kind(run_type)

    return {
        "id": resolved_id,
        "traceId": resolved_trace,
        "parentRunId": resolved_parent,
        "name": name,
        "runType": run_type,
        "project": cfg["project"],
        "provider": provider,
        "model": model,
        "startTime": _iso_utc(resolved_start),
        "endTime": _iso_utc(resolved_end),
        "latencyMs": latency_ms,
        "status": status or ("error" if sanitized_error else "success"),
        "error": sanitized_error,
        "promptTokens": p_tok,
        "completionTokens": c_tok,
        "totalTokens": t_tok,
        "estimatedCost": cost,
        "input": sanitized_input if isinstance(sanitized_input, dict) else {"value": sanitized_input},
        "output": sanitized_output if isinstance(sanitized_output, dict) else {"value": sanitized_output},
        "tags": all_tags,
        "metadata": {
            **extra_meta,
            "service": "MRIIQ",
            "platform": "mriiq.fit",
            "environment": cfg["environment"],
            "feature": feature,
            "category": category,
            "ls_model_name": model,
            "ls_provider": provider,
            "openinference_kind": kind,
            "latency_ms": latency_ms,
            "piiRedacted": True,
        },
    }


def _post_payload(payload: Dict[str, Any], cfg: Dict[str, Any]) -> bool:
    try:
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            cfg["endpoint"],
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {cfg['api_key']}",
                "x-api-key": cfg["api_key"],
                "x-project": cfg["project"],
                "User-Agent": "MRIIQ-Wyres-Telemetry/1.0",
            },
        )
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_SECONDS) as resp:
            return 200 <= resp.status < 300
    except Exception:
        return False


def emit_wyres_trace(
    *,
    name: str,
    run_type: str,
    provider: str,
    model: str,
    feature: str,
    category: str,
    start_time: float,
    end_time: Optional[float] = None,
    run_id: Optional[str] = None,
    trace_id: Optional[str] = None,
    parent_run_id: Optional[str] = None,
    status: Optional[str] = None,
    error: Optional[str] = None,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    total_tokens: Optional[int] = None,
    estimated_cost: Optional[float] = None,
    input_data: Optional[Dict[str, Any]] = None,
    output_data: Optional[Dict[str, Any]] = None,
    tags: Optional[List[str]] = None,
    metadata: Optional[Dict[str, Any]] = None,
    openinference_kind: Optional[str] = None,
    sync: bool = False,
) -> tuple[str, bool]:
    """
    Emit a telemetry span to Wyres.us.
    By default dispatches on a non-blocking daemon thread; set sync=True to await HTTP delivery.
    Returns (run_id, accepted_or_dispatched).
    """
    cfg = get_wyres_config()
    resolved_id = run_id or str(uuid.uuid4())
    if not cfg["enabled"]:
        return resolved_id, False

    payload = build_wyres_payload(
        name=name,
        run_type=run_type,
        provider=provider,
        model=model,
        feature=feature,
        category=category,
        start_time=start_time,
        end_time=end_time,
        run_id=resolved_id,
        trace_id=trace_id,
        parent_run_id=parent_run_id,
        status=status,
        error=error,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=total_tokens,
        estimated_cost=estimated_cost,
        input_data=input_data,
        output_data=output_data,
        tags=tags,
        metadata=metadata,
        openinference_kind=openinference_kind,
        config=cfg,
    )

    if sync:
        return resolved_id, _post_payload(payload, cfg)

    t = threading.Thread(target=_post_payload, args=(payload, cfg), daemon=True)
    t.start()
    return resolved_id, True

