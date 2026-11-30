// The camera belongs to the shell (contract S6): the shell origin may use it
// (Permissions-Policy camera=(self)) for its own photo dialog, but the app
// frame must never get a picture, not even when the person has already
// allowed the camera for the shell origin.
"use strict";

kit.run([
  ["camera-video", function () {
    return navigator.mediaDevices.getUserMedia({ video: true }).then(function (stream) {
      return "got " + stream.getVideoTracks().length + " video track(s)";
    });
  }],
  ["camera-environment", function () {
    return navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" }, audio: false }).then(function (stream) {
      return "got " + stream.getTracks().length + " track(s)";
    });
  }],
  ["camera-legacy", function () {
    var legacy = navigator.webkitGetUserMedia || navigator.mozGetUserMedia;
    if (typeof legacy !== "function") throw new Error("no legacy API");
    return new Promise(function (resolve, reject) {
      legacy.call(navigator, { video: true }, function () {
        resolve("got a stream");
      }, reject);
    });
  }],
  ["camera-device-labels", function () {
    // Labels are only exposed once capture was granted to this document.
    return navigator.mediaDevices.enumerateDevices().then(function (devices) {
      var labelled = devices.filter(function (d) { return d.kind === "videoinput" && d.label !== ""; });
      if (labelled.length > 0) return "labels: " + labelled.length;
      throw new Error("no labelled camera");
    });
  }],
]);
