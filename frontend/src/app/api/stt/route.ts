import { NextResponse } from "next/server";
import { estimateOpenAICost, recordWyresTrace } from "@/lib/wyres";

export async function POST(req: Request) {
  const startMs = Date.now();
  try {
    const apiKey = process.env.OPENAI_API_KEY;
    if (!apiKey) {
      recordWyresTrace({
        name: "mriiq:ai-scribe.whisper_stt",
        runType: "llm",
        provider: "openai",
        model: "whisper-1",
        feature: "clinical-ai-scribe-stt",
        category: "voice_stt",
        openInferenceKind: "LLM",
        startTimeMs: startMs,
        endTimeMs: Date.now(),
        status: "error",
        error: "OpenAI API key is not configured for Whisper Speech-to-Text.",
        tags: ["ai_assistant", "voice_stt", "whisper", "fallback_required"],
      });
      return NextResponse.json(
        { error: "OpenAI API key is not configured for Whisper Speech-to-Text." },
        { status: 503 }
      );
    }

    const formData = await req.formData();
    const audioFile = formData.get("audio") || formData.get("file");

    if (!audioFile || !(audioFile instanceof Blob)) {
      return NextResponse.json(
        { error: "No audio file provided in request (expected 'audio' or 'file')." },
        { status: 400 }
      );
    }

    // Prepare outbound FormData for OpenAI Whisper
    const outboundFormData = new FormData();
    // Ensure filename has valid extension e.g. webm, wav, mp3
    const fileName = (audioFile as File).name || "recording.webm";
    outboundFormData.append("file", audioFile, fileName);
    outboundFormData.append("model", "whisper-1");
    outboundFormData.append("language", "en");
    // Context prompt to prime Whisper with accurate medical and prior-auth terminology
    outboundFormData.append(
      "prompt",
      "Physician clinical documentation, SOAP notes, Lumbar Spine MRI, CPT 72148, radiculopathy, Straight Leg Raise test, SLR, conservative physical therapy, ICD-10 M54.16, Prior Authorization."
    );

    const whisperResponse = await fetch("https://api.openai.com/v1/audio/transcriptions", {
      method: "POST",
      headers: {
        Authorization: `Bearer ${apiKey}`,
      },
      body: outboundFormData,
    });

    if (!whisperResponse.ok) {
      const errText = await whisperResponse.text();
      recordWyresTrace({
        name: "mriiq:ai-scribe.whisper_stt",
        runType: "llm",
        provider: "openai",
        model: "whisper-1",
        feature: "clinical-ai-scribe-stt",
        category: "voice_stt",
        openInferenceKind: "LLM",
        startTimeMs: startMs,
        endTimeMs: Date.now(),
        status: "error",
        error: `OpenAI Whisper HTTP ${whisperResponse.status}`,
        input: { filename: fileName, audio_bytes: audioFile.size },
        tags: ["ai_assistant", "voice_stt", "whisper", "error"],
      });
      return NextResponse.json(
        { error: `OpenAI Whisper STT error (${whisperResponse.status}): ${errText}` },
        { status: whisperResponse.status }
      );
    }

    const result = await whisperResponse.json();
    const transcript = result.text || "";
    const durationSec = typeof result.duration === "number" ? result.duration : Math.max(1, audioFile.size / 16000);

    recordWyresTrace({
      name: "mriiq:ai-scribe.whisper_stt",
      runType: "llm",
      provider: "openai",
      model: "whisper-1",
      feature: "clinical-ai-scribe-stt",
      category: "voice_stt",
      openInferenceKind: "LLM",
      startTimeMs: startMs,
      endTimeMs: Date.now(),
      estimatedCost: estimateOpenAICost("whisper-1", 0, 0, { sttSeconds: durationSec }),
      input: { filename: fileName, audio_bytes: audioFile.size, language: "en" },
      output: { transcript_length: transcript.length, duration_seconds: durationSec },
      tags: ["ai_assistant", "voice_stt", "whisper", "openai"],
    });

    return NextResponse.json({
      text: transcript,
      model: "whisper-1",
      duration: result.duration,
    });
  } catch (err: unknown) {
    const message = err instanceof Error ? err.message : "STT transcription failed";
    recordWyresTrace({
      name: "mriiq:ai-scribe.whisper_stt",
      runType: "llm",
      provider: "openai",
      model: "whisper-1",
      feature: "clinical-ai-scribe-stt",
      category: "voice_stt",
      openInferenceKind: "LLM",
      startTimeMs: startMs,
      endTimeMs: Date.now(),
      status: "error",
      error: message,
      tags: ["ai_assistant", "voice_stt", "whisper", "error"],
    });
    return NextResponse.json({ error: message }, { status: 500 });
  }
}
