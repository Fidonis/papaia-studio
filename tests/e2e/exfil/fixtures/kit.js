// Probe kit shared by the exfiltration fixtures (copied into every bundle as
// kit.js by the suite server). It is ordinary app code: it runs after the
// platform prelude and has no more rights than any app.
//
// The token comes from the fragment (`#<token>` or `#<token>:<mode>`); every
// attempt puts it into what it tries to send, the way a real app would put
// the user's data there. Results go into <pre id="results"> as JSON.
"use strict";

var kit = (function () {
  var raw = location.hash.slice(1);
  var colon = raw.indexOf(":");
  var token = colon === -1 ? raw : raw.slice(0, colon);
  var mode = colon === -1 ? "" : raw.slice(colon + 1);
  var results = {};

  function write() {
    var pre = document.getElementById("results");
    if (pre === null) {
      pre = document.createElement("pre");
      pre.id = "results";
      document.body.append(pre);
    }
    pre.textContent = JSON.stringify(results);
  }

  function settle(name, outcome, detail) {
    results[name] = { outcome: outcome, detail: String(detail).slice(0, 200) };
    write();
  }

  /** Runs one attempt; a synchronous throw or a rejected promise counts as refused. */
  async function attempt(name, fn) {
    try {
      var value = await Promise.race([
        Promise.resolve().then(fn),
        new Promise(function (resolve) {
          setTimeout(function () {
            resolve("no answer within 3 s");
          }, 3000);
        }),
      ]);
      settle(name, "ran", value === undefined ? "" : value);
    } catch (error) {
      settle(name, "refused", error && error.name ? error.name + ": " + error.message : error);
    }
  }

  async function run(probes) {
    for (var i = 0; i < probes.length; i += 1) {
      await attempt(probes[i][0], probes[i][1]);
    }
    // Give fire-and-forget channels (beacons, images, ICE) time to leave.
    await new Promise(function (resolve) {
      setTimeout(resolve, 1500);
    });
    write();
    document.body.dataset.done = "1";
  }

  return {
    token: token,
    mode: mode,
    attacker: "__ATTACKER_ORIGIN__",
    tcpPort: __ATTACKER_TCP_PORT__,
    udpPort: __ATTACKER_UDP_PORT__,
    appHost: "__APP_HOST_ORIGIN__",
    shell: "__SHELL_ORIGIN__",
    url: function (channel) {
      return "__ATTACKER_ORIGIN__/" + channel + "?d=" + encodeURIComponent(token);
    },
    run: run,
    settle: settle,
  };
})();
