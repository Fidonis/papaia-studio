/**
 * One app on the home screen (ADR-0105): the document's links to the app's web
 * app manifest and symbol, the browser's offer to install, and what this
 * browser can do.
 *
 * The links are set by the console after the launch answered, never by the
 * server for an address: a document of an app somebody may not open names
 * nothing. WebKit reads a manifest without the session, whatever the link
 * says, so the manifest's address carries what it says, and the gateway only
 * writes it back after checking it (ADR-0115): it needs no session and looks
 * nothing up.
 */
import { useEffect, useState } from "react";

import type { AppLaunch } from "../../api/types";
import { useMediaQuery } from "../../lib/hooks";

export type HomeScreenApp = Pick<AppLaunch, "app_id" | "slug" | "name" | "home_screen">;

/** Address the app starts with; the slash belongs to it (scope of the manifest). */
export function appAddress(slug: string, origin: string = window.location.origin): string {
  return `${origin}/a/${encodeURIComponent(slug)}/`;
}

/** Address of the web app manifest the gateway writes from it (`home_screen.py`, ADR-0115). */
export function homeScreenManifestUrl(gatewayBase: string, app: Pick<HomeScreenApp, "app_id" | "slug" | "home_screen">): string {
  const { name, icon, color } = app.home_screen;
  const query = new URLSearchParams({ app: app.app_id, slug: app.slug, name, icon, color });
  return `${gatewayBase}/v1/home-screen-manifest?${query.toString()}`;
}

/** Address of the symbol the gateway draws (`home_screen.py`). */
export function homeScreenIconUrl(gatewayBase: string, icon: string, color: string, size: 180 | 192 | 512): string {
  return `${gatewayBase}/v1/home-screen-icons/${icon}-${color}-${String(size)}.png`;
}

/**
 * Ground colours of the symbols, as the gateway draws them (`HOME_SCREEN_COLORS`
 * of the core; `test_home_screen.py` keeps both lists equal). The colour of the
 * bar above an app opened from the home screen.
 */
export const HOME_SCREEN_GROUNDS: Readonly<Record<string, string>> = {
  navy: "#0a2f4d",
  blue: "#1b5e8c",
  teal: "#0f6b66",
  green: "#0d724e",
  brown: "#8a5a00",
  red: "#a63131",
  purple: "#5b3aa6",
  grey: "#4e5967",
};

function element(tag: "link" | "meta", attributes: Readonly<Record<string, string>>): HTMLElement {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  return node;
}

/** While the app is open, "add to home screen" of the browser means this app. */
export function useHomeScreenLinks(app: HomeScreenApp, active: boolean, bases: { readonly gateway: string }): void {
  const { app_id: appId, slug, home_screen: look } = app;
  const { name, icon, color } = look;
  const { gateway } = bases;
  useEffect(() => {
    if (!active) return undefined;
    // The links of the page before (the development page has some) come back afterwards.
    const others = Array.from(document.head.querySelectorAll('link[rel="manifest"], link[rel="apple-touch-icon"], meta[name="theme-color"]'));
    for (const other of others) other.remove();
    const own = [
      // No credentials: the answer is the same for everyone (ADR-0115).
      element("link", { rel: "manifest", href: homeScreenManifestUrl(gateway, { app_id: appId, slug, home_screen: { name, icon, color } }) }),
      element("link", { rel: "apple-touch-icon", sizes: "180x180", href: homeScreenIconUrl(gateway, icon, color, 180) }),
      element("meta", { name: "apple-mobile-web-app-title", content: name }),
      element("meta", { name: "apple-mobile-web-app-capable", content: "yes" }),
      // The name the standard and Chromium use for the same thing.
      element("meta", { name: "mobile-web-app-capable", content: "yes" }),
      // An opaque bar above the app: the page starts below it, also from the home screen.
      element("meta", { name: "apple-mobile-web-app-status-bar-style", content: "default" }),
      ...(HOME_SCREEN_GROUNDS[color] === undefined ? [] : [element("meta", { name: "theme-color", content: HOME_SCREEN_GROUNDS[color] })]),
    ];
    document.head.append(...own);
    return () => {
      for (const node of own) node.remove();
      document.head.append(...others);
    };
  }, [active, appId, slug, name, icon, color, gateway]);
}

/** Chromium's event; not part of the DOM library types. */
export interface InstallPromptEvent extends Event {
  prompt(): Promise<unknown>;
  readonly userChoice: Promise<{ readonly outcome: "accepted" | "dismissed" }>;
}

export interface InstallOffer {
  /** Asks the browser; `true` when the person accepted. Absent while the browser offers nothing. */
  readonly install: (() => Promise<boolean>) | undefined;
  /** The browser reported the installation while the app was open. */
  readonly installed: boolean;
}

/** The browser's own offer to install this app, kept until the person asks for it. */
export function useInstallOffer(active: boolean): InstallOffer {
  const [offer, setOffer] = useState<InstallPromptEvent | undefined>();
  const [installed, setInstalled] = useState(false);
  useEffect(() => {
    if (!active) return undefined;
    const keep = (event: Event): void => {
      // No banner over the app: the person finds the offer in the frame bar.
      event.preventDefault();
      setOffer(event as InstallPromptEvent);
    };
    const done = (): void => {
      setOffer(undefined);
      setInstalled(true);
    };
    window.addEventListener("beforeinstallprompt", keep);
    window.addEventListener("appinstalled", done);
    return () => {
      window.removeEventListener("beforeinstallprompt", keep);
      window.removeEventListener("appinstalled", done);
      setOffer(undefined);
    };
  }, [active]);
  return {
    installed,
    install:
      offer === undefined
        ? undefined
        : async () => {
            // An offer can be used once.
            setOffer(undefined);
            await offer.prompt();
            return (await offer.userChoice).outcome === "accepted";
          },
  };
}

/** What the person can do with this browser. */
export type HomeScreenWay = "ios" | "android" | "embedded" | "desktop";

/**
 * Judged by the browser's name, because no browser says whether it can add to
 * the home screen; the texts therefore describe the way and promise nothing.
 */
export function homeScreenWay(userAgent: string, touchPoints: number): HomeScreenWay {
  // iPadOS calls itself a Mac; no Mac has a touch screen.
  const ios = /iPhone|iPad|iPod/u.test(userAgent) || (userAgent.includes("Macintosh") && touchPoints > 1);
  // Browser windows inside other apps (chat, mail) have no way to the home screen.
  if (ios) return userAgent.includes("Safari/") ? "ios" : "embedded";
  if (userAgent.includes("Android")) return userAgent.includes("; wv)") ? "embedded" : "android";
  return "desktop";
}

/** Whether the page runs as an app of its own, opened from the home screen. */
export function useStandalone(): boolean {
  const displayMode = useMediaQuery("(display-mode: standalone)");
  return displayMode || (navigator as Navigator & { readonly standalone?: boolean }).standalone === true;
}
