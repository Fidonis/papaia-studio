/**
 * Where the submit dialog stood when the platform asked for a fresh sign-in
 * (step-up). The sign-in leaves the page; on the way back the workspace opens
 * the dialog again at that step. Answers of the earlier steps are already in
 * the draft, so the step and the last choice are all that is kept, for a
 * quarter of an hour and in this browser tab only.
 */
import { ApiError } from "../../api/http";

const KEY = "papaia.submit.resume";
const KEPT_MS = 15 * 60 * 1000;

export interface SubmitResume {
  readonly draftId: string;
  readonly step: string;
  readonly promote: boolean;
}

/** Whether `error` is the platform's request for a fresh sign-in. */
export function asksForSignIn(error: unknown): boolean {
  return error instanceof ApiError && error.stepUpRequired;
}

export function rememberSubmit(resume: SubmitResume): void {
  try {
    window.sessionStorage.setItem(KEY, JSON.stringify({ ...resume, at: Date.now() }));
  } catch {
    // Without storage the dialog starts at its first step again, as before.
  }
}

/** The kept place for `draftId`, if it is recent. */
export function resumedSubmit(draftId: string): SubmitResume | undefined {
  try {
    const raw = window.sessionStorage.getItem(KEY);
    if (raw === null) return undefined;
    const kept = JSON.parse(raw) as Partial<SubmitResume> & { readonly at?: number };
    if (kept.draftId !== draftId || typeof kept.step !== "string" || typeof kept.at !== "number" || Date.now() - kept.at > KEPT_MS) return undefined;
    return { draftId, step: kept.step, promote: kept.promote !== false };
  } catch {
    return undefined;
  }
}

export function forgetSubmit(): void {
  try {
    window.sessionStorage.removeItem(KEY);
  } catch {
    // Nothing kept, nothing to forget.
  }
}
