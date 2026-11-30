// SPDX-License-Identifier: MIT
// Copyright Fidonis GmbH and contributors
//
// Classic script loaded first by the probe page: it records every CSP
// violation (including Trusted Types) before any library runs, so a library
// that trips the policy while loading is caught, not only while rendering.
// @ts-check

document.addEventListener("securitypolicyviolation", (event) => {
  const root = document.documentElement;
  const previous = root.dataset["violations"] ?? "";
  root.dataset["violations"] = `${previous}${event.effectiveDirective} ${event.blockedURI} ${event.sourceFile}\n`;
});
