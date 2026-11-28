import { NextResponse } from "next/server";
import { recordWyresTrace } from "@/lib/wyres";

export async function POST(req: Request) {
  const startMs = Date.now();
  try {
    const { decision, patient_id, thread_id } = await req.json();

    const normalized = (decision || "").trim().toLowerCase();
    const isApproved = ["yes", "y", "approve", "approved"].includes(normalized);

    const final_outcome = isApproved
      ? "Decision approved by reviewer"
      : "Decision rejected by reviewer";

    recordWyresTrace({
      name: "mriiq:hitl-review.submit",
      runType: "chain",
      provider: "mriiq-hitl",
      model: "human-in-the-loop",
      feature: "hitl-reviewer-checkpoint",
      category: "hitl",
      openInferenceKind: "CHAIN",
      startTimeMs: startMs,
      endTimeMs: Date.now(),
      input: {
        patient_id: patient_id || "UNKNOWN",
        thread_id: thread_id || null,
        decision: normalized,
      },
      output: { approved: isApproved, final_outcome },
      tags: ["hitl", "human_review", "prior_auth"],
    });

    return NextResponse.json({ final_outcome });
  } catch (err: unknown) {
    const message = err instanceof Error ? err.message : "Review submission failed";
    recordWyresTrace({
      name: "mriiq:hitl-review.submit",
      runType: "chain",
      provider: "mriiq-hitl",
      model: "human-in-the-loop",
      feature: "hitl-reviewer-checkpoint",
      category: "hitl",
      openInferenceKind: "CHAIN",
      startTimeMs: startMs,
      endTimeMs: Date.now(),
      status: "error",
      error: message,
      tags: ["hitl", "human_review", "error"],
    });
    return NextResponse.json({ error: message }, { status: 500 });
  }
}
