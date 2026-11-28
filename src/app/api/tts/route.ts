import { NextResponse } from "next/server";
import { estimateOpenAICost, recordWyresTrace } from "@/lib/wyres";

export async function GET(req: Request) {
  return handleTts(req, null);
}

export async function POST(req: Request) {
  let bodyJson: Record<string, unknown> | null = null;
  try {
    bodyJson = await req.json();
  } catch {
    // body might be empty or query params used
  }
  return handleTts(req, bodyJson);
}

async function handleTts(req: Request, body: Record<string, unknown> | null) {
  const startMs = Date.now();
  const model = process.env.OPENAI_TTS_MODEL || "tts-1-hd";
  const voice = process.env.OPENAI_TTS_VOICE || "onyx";
  try {
    const url = new URL(req.url);
    const queryText = url.searchParams.get("text");
    const recommendation = (body?.recommendation as string) || url.searchParams.get("recommendation") || "APPROVE";
    const bodyDenials = Array.isArray(body?.denial_reasons) ? (body?.denial_reasons as string[]) : [];
    const queryDenials = url.searchParams.getAll("denial_reasons");
    const denialReasons = bodyDenials.length > 0 ? bodyDenials : queryDenials;

    let script = "";
    if (body?.text && typeof body.text === "string") {
      script = body.text;
    } else if (queryText) {
      script = queryText;
    } else {
      script = `The prior authorization recommendation is ${recommendation}.`;
      if (denialReasons.length > 0) {
        script += ` Reasons for denial include: ${denialReasons.join(". ")}.`;
      }
    }

    const apiKey = process.env.OPENAI_API_KEY;

    if (!apiKey) {
      recordWyresTrace({
        name: "mriiq:voice-briefing.tts",
        runType: "llm",
        provider: "openai",
        model,
        feature: "clinical-voice-briefing-tts",
        category: "voice_tts",
        openInferenceKind: "LLM",
        startTimeMs: startMs,
        endTimeMs: Date.now(),
        status: "error",
        error: "OpenAI API key not configured for server-side TTS.",
        input: { voice, character_count: script.length },
        tags: ["ai_assistant", "voice_tts", "openai_tts", "fallback_required"],
      });
      return NextResponse.json(
        {
          error: "OpenAI API key not configured for server-side TTS. Use client-side Web Speech fallback.",
          fallback_available: true,
        },
        { status: 503 },
      );
    }

    const truncatedInput = script.slice(0, 4096);

    // Call OpenAI TTS
    const openaiRes = await fetch("https://api.openai.com/v1/audio/speech", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${apiKey}`,
      },
      body: JSON.stringify({
        model: model,
        voice: voice,
        input: truncatedInput,
      }),
    });

    if (!openaiRes.ok) {
      const errText = await openaiRes.text();
      recordWyresTrace({
        name: "mriiq:voice-briefing.tts",
        runType: "llm",
        provider: "openai",
        model,
        feature: "clinical-voice-briefing-tts",
        category: "voice_tts",
        openInferenceKind: "LLM",
        startTimeMs: startMs,
        endTimeMs: Date.now(),
        status: "error",
        error: `OpenAI TTS HTTP ${openaiRes.status}`,
        input: { voice, character_count: truncatedInput.length },
        tags: ["ai_assistant", "voice_tts", "openai_tts", "error"],
      });
      return NextResponse.json(
        { error: `OpenAI TTS Error: ${errText}` },
        { status: openaiRes.status },
      );
    }

    const audioBuffer = await openaiRes.arrayBuffer();

    recordWyresTrace({
      name: "mriiq:voice-briefing.tts",
      runType: "llm",
      provider: "openai",
      model,
      feature: "clinical-voice-briefing-tts",
      category: "voice_tts",
      openInferenceKind: "LLM",
      startTimeMs: startMs,
      endTimeMs: Date.now(),
      estimatedCost: estimateOpenAICost(model, 0, 0, { ttsCharacters: truncatedInput.length }),
      input: { voice, character_count: truncatedInput.length },
      output: { audio_bytes: audioBuffer.byteLength, format: "audio/mpeg" },
      tags: ["ai_assistant", "voice_tts", "openai_tts", "openai"],
      metadata: { voice },
    });

    return new Response(audioBuffer, {
      status: 200,
      headers: {
        "Content-Type": "audio/mpeg",
        "Content-Length": audioBuffer.byteLength.toString(),
        "Cache-Control": "public, max-age=3600",
      },
    });
  } catch (err: unknown) {
    const message = err instanceof Error ? err.message : "TTS Generation Failed";
    recordWyresTrace({
      name: "mriiq:voice-briefing.tts",
      runType: "llm",
      provider: "openai",
      model,
      feature: "clinical-voice-briefing-tts",
      category: "voice_tts",
      openInferenceKind: "LLM",
      startTimeMs: startMs,
      endTimeMs: Date.now(),
      status: "error",
      error: message,
      tags: ["ai_assistant", "voice_tts", "openai_tts", "error"],
    });
    return NextResponse.json({ error: message }, { status: 500 });
  }
}
