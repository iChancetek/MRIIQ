import { NextResponse } from "next/server";
import { recordWyresTrace, type WyresTraceEvent } from "@/lib/wyres";

const ALLOWED_EVENTS: Record<
  string,
  {
    name: string;
    runType: WyresTraceEvent["runType"];
    provider: string;
    model: string;
    feature: string;
    category: WyresTraceEvent["category"];
    tags: string[];
  }
> = {
  "web-speech-tts-fallback": {
    name: "mriiq:voice-briefing.web_speech_tts",
    runType: "tool",
    provider: "browser-web-speech",
    model: "speechSynthesis",
    feature: "clinical-voice-briefing-tts",
    category: "voice_tts",
    tags: ["ai_assistant", "voice_tts", "web_speech_fallback"],
  },
  "web-speech-stt-fallback": {
    name: "mriiq:ai-scribe.web_speech_stt",
    runType: "tool",
    provider: "browser-web-speech",
    model: "SpeechRecognition",
    feature: "clinical-ai-scribe-stt",
    category: "voice_stt",
    tags: ["ai_assistant", "voice_stt", "web_speech_fallback"],
  },
};

/**
 * Server-side relay for client-side AI fallback metrics (e.g. Web Speech TTS/STT).
 * Keeps WYRES_API_KEY strictly server-side and applies HIPAA PHI redaction.
 */
export async function POST(req: Request) {
  try {
    const body = await req.json();
    const eventKey = typeof body?.event === "string" ? body.event : "";
    const spec = ALLOWED_EVENTS[eventKey];
    if (!spec) {
      return NextResponse.json({ error: "Unsupported telemetry event" }, { status: 400 });
    }

    const durationMs =
      typeof body?.latencyMs === "number" && body.latencyMs >= 0
        ? Math.min(body.latencyMs, 300_000)
        : 0;
    const endTimeMs = Date.now();
    const startTimeMs = endTimeMs - durationMs;

    const id = recordWyresTrace({
      name: spec.name,
      runType: spec.runType,
      provider: spec.provider,
      model: spec.model,
      feature: spec.feature,
      category: spec.category,
      startTimeMs,
      endTimeMs,
      status: body?.status === "error" ? "error" : "success",
      error: typeof body?.error === "string" ? body.error : null,
      input:
        body?.input && typeof body.input === "object"
          ? (body.input as Record<string, unknown>)
          : {},
      output:
        body?.output && typeof body.output === "object"
          ? (body.output as Record<string, unknown>)
          : {},
      tags: spec.tags,
      metadata: { source: "browser-client" },
    });

    return NextResponse.json({ status: "accepted", id });
  } catch {
    return NextResponse.json({ status: "ignored" }, { status: 200 });
  }
}

