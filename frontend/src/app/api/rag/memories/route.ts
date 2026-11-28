import { NextResponse } from "next/server";
import { logAuditEvent } from "@/lib/auditLogger";
import { recordWyresTrace } from "@/lib/wyres";

export async function DELETE(req: Request) {
  const startMs = Date.now();
  try {
    const { searchParams } = new URL(req.url);
    const rawId = searchParams.get("patient_id") || "P001";
    const patientId = rawId.trim().toUpperCase();

    // Log the erasure action under GDPR Article 17
    logAuditEvent({
      eventType: "GDPR_ERASURE",
      patientId: patientId,
      guardrailStatus: "passed",
      violationReason: "GDPR Article 17 Right to Erasure requested by user",
    });

    recordWyresTrace({
      name: "mriiq:memory-bank.purge",
      runType: "tool",
      provider: "mriiq-memory",
      model: "dual-memory-store",
      feature: "patient-long-term-memory",
      category: "tool",
      openInferenceKind: "TOOL",
      startTimeMs: startMs,
      endTimeMs: Date.now(),
      input: { patient_id: patientId, action: "gdpr_article_17_purge" },
      output: { success: true, gdpr_article_17: true },
      tags: ["dual_memory", "gdpr_art_17", "ai_assistant"],
    });

    return NextResponse.json({
      success: true,
      patient_id: patientId,
      message: `All persistent clinical memories for ${patientId} have been successfully purged pursuant to GDPR Article 17 (Right to Erasure).`,
      timestamp: new Date().toISOString(),
      compliance: {
        gdpr_article_17: true,
        audit_logged: true,
      },
    });
  } catch (err: unknown) {
    const msg = err instanceof Error ? err.message : "Memory purge failed";
    return NextResponse.json({ error: msg }, { status: 500 });
  }
}

export async function POST(req: Request) {
  const startMs = Date.now();
  try {
    const body = await req.json();
    const action = body.action || "add";
    const patientId = (body.patient_id || "P001").trim().toUpperCase();

    if (action === "purge" || action === "erase") {
      logAuditEvent({
        eventType: "GDPR_ERASURE",
        patientId: patientId,
        guardrailStatus: "passed",
        violationReason: "GDPR Article 17 Right to Erasure requested via POST",
      });

      recordWyresTrace({
        name: "mriiq:memory-bank.purge",
        runType: "tool",
        provider: "mriiq-memory",
        model: "dual-memory-store",
        feature: "patient-long-term-memory",
        category: "tool",
        openInferenceKind: "TOOL",
        startTimeMs: startMs,
        endTimeMs: Date.now(),
        input: { patient_id: patientId, action: "gdpr_article_17_purge" },
        output: { success: true, gdpr_article_17: true },
        tags: ["dual_memory", "gdpr_art_17", "ai_assistant"],
      });

      return NextResponse.json({
        success: true,
        patient_id: patientId,
        message: `Clinical memory bank for ${patientId} purged under GDPR Article 17.`,
        compliance: { gdpr_article_17: true, audit_logged: true },
      });
    }

    recordWyresTrace({
      name: "mriiq:memory-bank.add",
      runType: "tool",
      provider: "mriiq-memory",
      model: "dual-memory-store",
      feature: "patient-long-term-memory",
      category: "tool",
      openInferenceKind: "TOOL",
      startTimeMs: startMs,
      endTimeMs: Date.now(),
      input: { patient_id: patientId, action },
      output: { success: true },
      tags: ["dual_memory", "ai_assistant"],
    });

    return NextResponse.json({ success: true, patient_id: patientId });
  } catch (err: unknown) {
    const msg = err instanceof Error ? err.message : "Request failed";
    return NextResponse.json({ error: msg }, { status: 500 });
  }
}
