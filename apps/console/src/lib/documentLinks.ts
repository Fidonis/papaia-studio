/**
 * Addresses inside the console that the gateway answers, not the console's router.
 *
 * The former page "Personen" (`/admin/users`) is the manager's (PLT-77, RE-78):
 * the gateway answers its address with `308` to the manager's user page, or
 * `404` without a manager. A link to it therefore loads the document instead
 * of navigating on the client, where no route renders it any more.
 */

/** Old address of the page "Personen". */
export const PEOPLE_PATH = "/admin/users";

/** Whether a link to `to` must load the document (the gateway answers it). */
export function leavesConsole(to: string): boolean {
  const path = to.split(/[?#]/u, 1)[0] ?? to;
  return path === PEOPLE_PATH || path.startsWith(`${PEOPLE_PATH}/`);
}
