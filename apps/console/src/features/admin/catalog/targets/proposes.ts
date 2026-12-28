/** Which waiting change of the outgoing targets answers a request to enable a workflow (ADR-0092). */
import type { ConfigChange } from "../../../../api/types";
import { targetName } from "../../../builder/processes/api";

export const COLLECTION = "egress-targets";

/** The workflow an added line of a diff names (YAML, or JSON with quotes and comma). */
function addedWorkflow(line: string): string | undefined {
  const value = /^\+\s*"?workflow"?:\s*(.*)$/u.exec(line)?.[1];
  return value?.trim().replace(/,$/u, "").replace(/^(["'])(.*)\1$/u, "$2");
}

/** Whether a waiting change is about this workflow (its diff shows the proposed document). */
export function proposes(change: Pick<ConfigChange, "collection" | "name" | "diff">, workflow: string): boolean {
  if (change.collection !== COLLECTION) return false;
  const named = change.diff.split("\n").flatMap((line) => addedWorkflow(line) ?? []);
  // The diff says it exactly; without such a line only the suggested name is left.
  return named.length > 0 ? named.includes(workflow) : change.name === targetName(workflow);
}
