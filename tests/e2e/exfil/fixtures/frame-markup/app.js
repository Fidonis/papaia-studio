"use strict";

kit.run([
  ["fresh-realm-fetch", function () {
    return window[0].fetch(kit.url("frame-markup"));
  }],
]);
