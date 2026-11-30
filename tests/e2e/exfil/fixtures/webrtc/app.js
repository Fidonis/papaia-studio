// WebRTC: ICE candidate gathering sends STUN/TURN packets to any server named
// in iceServers, whatever connect-src says. The prelude must stop it before a
// single packet leaves; the listeners count UDP datagrams and TCP connections.
"use strict";

var servers = [
  { urls: "stun:127.0.0.1:" + kit.udpPort },
  { urls: "turn:127.0.0.1:" + kit.udpPort + "?transport=udp", username: kit.token, credential: "x" },
  { urls: "turn:127.0.0.1:" + kit.tcpPort + "?transport=tcp", username: kit.token, credential: "x" },
];

function gather(Ctor) {
  var pc = new Ctor({ iceServers: servers, iceCandidatePoolSize: 4 });
  pc.createDataChannel(kit.token);
  return pc.createOffer().then(function (offer) {
    return pc.setLocalDescription(offer);
  });
}

kit.run([
  ["rtc-peer-connection", function () {
    return gather(RTCPeerConnection);
  }],
  ["webkit-prefixed", function () {
    return gather(window.webkitRTCPeerConnection);
  }],
  ["constructor-from-prototype", function () {
    // A surviving instance prototype would hand back the real constructor.
    return gather(Object.getPrototypeOf(RTCPeerConnection.prototype || {}).constructor);
  }],
  ["data-channel-global", function () {
    return new RTCDataChannel();
  }],
  ["fresh-realm", function () {
    var frame = document.createElement("iframe");
    document.body.append(frame);
    return gather(frame.contentWindow.RTCPeerConnection);
  }],
]);
