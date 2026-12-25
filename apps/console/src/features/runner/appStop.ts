/**
 * How an open app learns that it was stopped (spec §6.5) without calling anything.
 *
 * The page around every app already asks the gateway for the platform halt
 * (`GET /gw/v1/halt`). An open app asks the same question for itself, more
 * often, and hands the answer on to that notice, whose own timer then never
 * runs out: there is one request per interval, not two. The gateway answers
 * from memory. A held connection (server-sent events, long polling) would be
 * faster but would keep one of the gateway's request slots per open app
 * (`PAPAIA_STUDIO_OVERLOAD_MAX_IN_FLIGHT`, ADR-0067).
 *
 * Nothing is asked in a hidden tab or without a network; both ask at once when
 * they are back. Only a plain "yes" of the gateway counts: a failed question,
 * an older gateway or "not known" leaves the app where it is.
 */
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { useApi } from "../../api/context";
import { queryKey } from "../../api/queries";
import type { AppLaunch } from "../../api/types";

/** How often a visible app asks. With the gateway's own poll (1 s) a stop shows within about 6 seconds. */
export const APP_STOP_POLL_MS = 5_000;

/** Whether the gateway says the app is stopped; `null` or `undefined` while that is not known. */
export function useAppStopped(launch: Pick<AppLaunch, "app_id" | "slug" | "release_id">, active: boolean): boolean | null | undefined {
  const api = useApi();
  const client = useQueryClient();
  const app = { app_id: launch.app_id, app_slug: launch.slug, version: launch.release_id };
  const { data } = useQuery({
    queryKey: queryKey("platformHalt", app),
    queryFn: async () => {
      const answer = await api.platformHalt(app);
      client.setQueryData(queryKey("platformHalt"), answer);
      return answer;
    },
    enabled: active,
    staleTime: 0,
    // An app opened again later must not start with the answer of last time.
    gcTime: 0,
    refetchInterval: APP_STOP_POLL_MS,
  });
  return data?.app_stopped;
}
