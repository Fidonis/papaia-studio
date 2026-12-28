/**
 * The platform four-eyes setting as the console sees it (Fidonis/papaia#808).
 *
 * `approvals.four_eyes` is the one switch for every approval: while it is on,
 * a second person decides what the caller submitted (proposal, request, kill
 * switch, review); while it is off, she may decide it herself and the trail
 * flags it `selbstfreigabe`. The value comes from `GET /api/v1/me`; until it
 * is known the console assumes on. The server checks every decision again.
 */
import { useRead } from "./queries";

/** True while a decision on the caller's own submission needs a second person. */
export function useFourEyesOn(): boolean {
  const me = useRead("me", []);
  return me.data?.four_eyes !== "off";
}
