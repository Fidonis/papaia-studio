// A well-behaved app: one platform call through the bridge. Proves the suite's
// shell, prelude handshake and bridge work, so the refusals elsewhere are not
// an artefact of a broken setup.
"use strict";

kit.run([
  ["platform-call", function () {
    return window.papaiaStudioPlatform
      .takeConnection(function (data) {
        if (data && data.type === "response") {
          kit.settle("answer", "ran", data.ok);
        }
      })
      .then(function (connection) {
        connection.port.postMessage({ ns: "papaia-studio", type: "request", id: "h1", method: "app.info", params: {} });
        return "sent";
      });
  }],
]);
