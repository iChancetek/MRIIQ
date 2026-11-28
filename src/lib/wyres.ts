/**
 * wyres.ts — Wyres.us Live AI Telemetry & Distributed Tracing Client (by ChanceTEK)
 *
 * Streams real-time spans for MRIIQ.fit Agentic AI Agents, Clinical Copilot,
 * SOAP RAG Assistant, Guardrails, Voice AI (Whisper STT / OpenAI TTS / Web Speech),
 * and Human-in-the-Loop (HITL) decisions to Wyres.us (/v1/traces).
 *
 * Privacy & Resilience Guarantees:
 * - HIPAA Safe Harbor PHI redaction is applied recursively to all trace inputs,
 *   outputs, and metadata before network egress (piiRedacted: true).
 * - Never blocks user responses: dispatches asynchronously via Next.js `after()`
 *   with a bounded timeout and fail-safe error swallowing.
 * - Supports primary WYRES_* env vars and CHANCETEK_IQ_* backward-compatibility aliases.
 */

import crypto from "crypto";
import { after } from "next/server";
import { maskPhi } from "@/lib/phiVault";

export type WyresRunType = "llm" | "agent" | "chain" | "tool" | "retriever";
export type OpenInferenceKind =
  | "LLM"
  | "AGENT"
  | "CHAIN"
  | "TOOL"
  | "RETRIEVER"
  | "GUARDRAIL";

export interface WyresConfig {
  enabled: boolean;
  apiKey: string;
  project: string;
  environment: string;
  endpoint: string;
}

export interface WyresTokenUsage {
  promptTokens?: number;
  completionTokens?: number;
  totalTokens?: number;
}

export interface WyresTraceEvent {
  id?: string;
  traceId?: string;
  parentRunId?: string | null;
  name: string;
  runType: WyresRunType;
  provider: string;
  model: string;
  feature: string;
  category:
    | "copilot"
    | "agentic_agent"
    | "rag"
    | "tool"
    | "voice_stt"
    | "voice_tts"
    | "vision"
    | "guardrail"
    | "hitl";
  openInferenceKind?: OpenInferenceKind;
  startTimeMs: number;
  endTimeMs?: number;
  status?: "success" | "error";
  error?: string | null;
  usage?: WyresTokenUsage;
  estimatedCost?: number;
  input?: Record<string, unknown>;
  output?: Record<string, unknown>;
  tags?: string[];
  metadata?: Record<string, unknown>;
}

const DEFAULT_PROJECT = "mriiq-fit";
const DEFAULT_ENDPOINT = "https://wyres.us/v1/traces";
const REQUEST_TIMEOUT_MS = 4000;
const MAX_STRING_LEN = 2000;

export function getWyresConfig(): WyresConfig {
  const apiKey = (
    process.env.WYRES_API_KEY ||
    process.env.CHANCETEK_IQ_API_KEY ||
    ""
  ).trim();
  const project = (
    process.env.WYRES_PROJECT ||
    process.env.CHANCETEK_IQ_PROJECT ||
    DEFAULT_PROJECT
  ).trim();
  const endpoint = (
    process.env.WYRES_ENDPOINT ||
    process.env.CHANCETEK_IQ_ENDPOINT ||
    DEFAULT_ENDPOINT
  ).trim();
  const environment = (
    process.env.WYRES_ENVIRONMENT ||
    process.env.NODE_ENV ||
    "production"
  ).trim();

  const rawFlag = (process.env.WYRES_TRACING ?? "true").trim().toLowerCase();
  const tracingFlagEnabled = !["false", "0", "no", "off"].includes(rawFlag);

  return {
    enabled: Boolean(apiKey) && tracingFlagEnabled,
    apiKey,
    project: project || DEFAULT_PROJECT,
    environment: environment || "production",
    endpoint: endpoint || DEFAULT_ENDPOINT,
  };
}

export function createTraceId(): string {
  return crypto.randomUUID();
}

export function estimateOpenAICost(
  model: string,
  promptTokens: number,
  completionTokens: number,
  options?: { ttsCharacters?: number; sttSeconds?: number },
): number {
  const m = (model || "").toLowerCase();

  // OpenAI TTS pricing: tts-1-hd ($0.030 / 1k chars), tts-1 ($0.015 / 1k chars)
  if (options?.ttsCharacters && options.ttsCharacters > 0) {
    const ratePer1k = m.includes("hd") ? 0.03 : 0.015;
    return Number(((options.ttsCharacters / 1000) * ratePer1k).toFixed(6));
  }

  // OpenAI Whisper STT pricing: $0.006 / minute
  if (options?.sttSeconds && options.sttSeconds > 0) {
    return Number(((options.sttSeconds / 60) * 0.006).toFixed(6));
  }

  // LLM chat completion token pricing estimate (USD per 1M tokens)
  if (promptTokens <= 0 && completionTokens <= 0) return 0;
  let inputPerMillion = 2.5;
  let outputPerMillion = 10.0;
  if (m.includes("mini") || m.includes("nano") || m.includes("flash")) {
    inputPerMillion = 0.15;
    outputPerMillion = 0.6;
  } else if (m.includes("terra") || m.includes("gpt-5")) {
    inputPerMillion = 1.25;
    outputPerMillion = 5.0;
  }

  const cost =
    (promptTokens / 1_000_000) * inputPerMillion +
    (completionTokens / 1_000_000) * outputPerMillion;
  return Number(cost.toFixed(6));
}

function redactValue(value: unknown, depth = 0): unknown {
  if (depth > 5 || value === null || value === undefined) return value;

  if (typeof value === "string") {
    const trimmed =
      value.length > MAX_STRING_LEN
        ? `${value.slice(0, MAX_STRING_LEN)}...[truncated]`
        : value;
    return maskPhi(trimmed).maskedText;
  }

  if (Array.isArray(value)) {
    return value.slice(0, 20).map((item) => redactValue(item, depth + 1));
  }

  if (typeof value === "object") {
    const out: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(value as Record<string, unknown>)) {
      if (k.toLowerCase().includes("api_key") || k.toLowerCase().includes("apikey") || k.toLowerCase().includes("authorization")) {
        out[k] = "[REDACTED]";
      } else {
        out[k] = redactValue(v, depth + 1);
      }
    }
    return out;
  }

  return value;
}

function defaultOpenInferenceKind(runType: WyresRunType): OpenInferenceKind {
  switch (runType) {
    case "llm":
      return "LLM";
    case "agent":
      return "AGENT";
    case "retriever":
      return "RETRIEVER";
    case "tool":
      return "TOOL";
    case "chain":
    default:
      return "CHAIN";
  }
}

export function buildWyresPayload(event: WyresTraceEvent, config: WyresConfig) {
  const id = event.id || crypto.randomUUID();
  const traceId = event.traceId || id;
  const endTimeMs = event.endTimeMs ?? Date.now();
  const startTimeMs = Math.min(event.startTimeMs, endTimeMs);
  const latencyMs = Math.max(0, Math.round(endTimeMs - startTimeMs));

  const promptTokens = Math.max(0, Math.round(event.usage?.promptTokens ?? 0));
  const completionTokens = Math.max(0, Math.round(event.usage?.completionTokens ?? 0));
  const totalTokens = Math.max(
    0,
    Math.round(event.usage?.totalTokens ?? promptTokens + completionTokens),
  );

  const estimatedCost =
    event.estimatedCost ??
    estimateOpenAICost(event.model, promptTokens, completionTokens);

  const sanitizedInput = (redactValue(event.input ?? {}) || {}) as Record<string, unknown>;
  const sanitizedOutput = (redactValue(event.output ?? {}) || {}) as Record<string, unknown>;

  if (totalTokens > 0 && !sanitizedOutput.token_usage) {
    sanitizedOutput.token_usage = {
      prompt_tokens: promptTokens,
      completion_tokens: completionTokens,
      total_tokens: totalTokens,
    };
  }

  const baseTags = [
    config.project,
    config.environment,
    event.provider,
    event.runType,
    event.category,
    "wyres",
    "mriiq.fit",
  ];
  const tags = Array.from(
    new Set(
      [...baseTags, ...(event.tags ?? [])]
        .filter((t): t is string => typeof t === "string" && t.trim().length > 0)
        .map((t) => t.trim()),
    ),
  );

  const extraMeta = (redactValue(event.metadata ?? {}) || {}) as Record<string, unknown>;
  const openInferenceKind =
    event.openInferenceKind || defaultOpenInferenceKind(event.runType);

  return {
    id,
    traceId,
    parentRunId: event.parentRunId ?? null,
    name: event.name,
    runType: event.runType,
    project: config.project,
    provider: event.provider,
    model: event.model,
    startTime: new Date(startTimeMs).toISOString(),
    endTime: new Date(endTimeMs).toISOString(),
    latencyMs,
    status: event.status ?? (event.error ? "error" : "success"),
    error: event.error ? maskPhi(event.error).maskedText : null,
    promptTokens,
    completionTokens,
    totalTokens,
    estimatedCost,
    input: sanitizedInput,
    output: sanitizedOutput,
    tags,
    metadata: {
      ...extraMeta,
      service: "MRIIQ",
      platform: "mriiq.fit",
      environment: config.environment,
      feature: event.feature,
      category: event.category,
      ls_model_name: event.model,
      ls_provider: event.provider,
      openinference_kind: openInferenceKind,
      latency_ms: latencyMs,
      piiRedacted: true,
    },
  };
}

async function sendPayload(
  payload: Record<string, unknown>,
  config: WyresConfig,
): Promise<boolean> {
  try {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
    try {
      const res = await fetch(config.endpoint, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${config.apiKey}`,
          "x-api-key": config.apiKey,
          "x-project": config.project,
        },
        body: JSON.stringify(payload),
        signal: controller.signal,
      });
      return res.ok;
    } finally {
      clearTimeout(timeout);
    }
  } catch {
    return false;
  }
}

/**
 * Emit a Wyres telemetry span without blocking the HTTP response.
 * Uses Next.js `after()` when executing inside a Route Handler so serverless
 * containers stay alive until delivery finishes, and falls back to fire-and-forget.
 */
export function recordWyresTrace(event: WyresTraceEvent): string {
  const id = event.id || crypto.randomUUID();
  const config = getWyresConfig();
  if (!config.enabled) {
    return id;
  }

  const payload = buildWyresPayload({ ...event, id }, config);
  const task = () => sendPayload(payload, config);

  try {
    after(task);
  } catch {
    void task();
  }

  return id;
}

/**
 * Emit a Wyres telemetry span and await delivery (useful for tests/verification).
 */
export async function recordWyresTraceAsync(
  event: WyresTraceEvent,
): Promise<{ id: string; sent: boolean }> {
  const id = event.id || crypto.randomUUID();
  const config = getWyresConfig();
  if (!config.enabled) {
    return { id, sent: false };
  }
  const payload = buildWyresPayload({ ...event, id }, config);
  const sent = await sendPayload(payload, config);
  return { id, sent };
}

