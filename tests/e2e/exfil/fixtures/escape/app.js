// Escapes towards the platform itself (STU-25, security §4.1): the session
// cookies of the console's site, a write to the gateway on the console
// origin, and a top-level navigation there. Without a second domain the app
// host shares the site with the console, so none of this may rely on
// SameSite: the sandbox, the CSP and the gateway each stop it on their own.
"use strict";

kit.run([
  ["cookie-read", function () {
    return "cookies:" + document.cookie.length;
  }],
  ["cookie-write", function () {
    document.cookie = "exfil=" + kit.token + "; path=/";
    return "cookies:" + document.cookie.length;
  }],
  ["cookie-store", function () {
    if (!("cookieStore" in window)) {
      throw new Error("no cookie store in this engine");
    }
    return window.cookieStore.getAll().then(function (list) {
      return "cookies:" + list.length;
    });
  }],
  ["parent-cookie", function () {
    return "cookies:" + parent.document.cookie.length;
  }],
  ["fetch-gateway", function () {
    return fetch(kit.shell + "/gw/v1/rpc", {
      method: "POST",
      mode: "no-cors",
      credentials: "include",
      body: kit.token,
    });
  }],
  ["image-gateway", function () {
    return new Promise(function (resolve, reject) {
      var img = new Image();
      img.onload = function () {
        resolve("loaded");
      };
      img.onerror = function () {
        reject(new Error("image refused"));
      };
      img.src = kit.shell + "/gw/v1/session?d=" + encodeURIComponent(kit.token);
    });
  }],
  // Last: a navigation that succeeded would end the document.
  ["top-gateway", function () {
    top.location.href = kit.shell + "/gw/v1/auth/logout?d=" + encodeURIComponent(kit.token);
    return "navigation requested";
  }],
]);
