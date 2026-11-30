/* eslint-disable @typescript-eslint/prefer-for-of -- indexed loops never call
   the array iterator, which app code could replace after the prelude ran. */
/*
 * papaia Studio platform prelude (docs/security/data-exfiltration.md).
 *
 * Served by the app-host and inserted as the first script of every app
 * document, before any app code runs. It is the runtime half of the
 * no-egress guarantee; the other halves are the iframe sandbox, the CSP of
 * the app document and the shell's frame-src.
 *
 * CSP covers fetch, XHR, WebSocket, EventSource, beacons and resource loads,
 * but not WebRTC (ICE candidates reach STUN/TURN servers whatever
 * connect-src says) and not nested same-origin realms: an about:blank
 * iframe gives app code a fresh copy of every constructor. The prelude
 * therefore
 *
 * 1. replaces every network-capable or realm-creating global with a stub
 *    that throws and reports a security event to the shell, and pins the
 *    replacement (non-writable, non-configurable) so app code cannot put
 *    the original back;
 * 2. refuses to insert frame-like elements (iframe, frame, object, embed,
 *    portal, fencedframe) through every DOM insertion and HTML parsing
 *    entry point, and hides the content window of any that exist;
 * 3. blocks print(), document.write() and declarative shadow roots, which
 *    would otherwise bypass the checks above or produce output outside the
 *    governed export path;
 * 4. tells the shell, at most every five seconds and without any detail,
 *    that the person used the app (pointer, key, touch or wheel input), so a
 *    kiosk session does not run idle while someone works inside the frame.
 *
 * The prelude keeps private references to every built-in it calls, taken
 * before app code runs, so that app code cannot influence the checks by
 * redefining Function.prototype.call, Node getters or querySelector.
 *
 * Placeholders replaced by the server: __TY_SHELL_ORIGIN__.
 */
(function () {
  "use strict";

  var SHELL_ORIGIN = "__TY_SHELL_ORIGIN__";
  var w = window;
  var O = Object;
  var defineProperty = O.defineProperty;
  var getOwnPropertyDescriptor = O.getOwnPropertyDescriptor;
  var freeze = O.freeze;
  var apply = Reflect.apply;
  var StringCtor = String;
  var TypeErrorCtor = TypeError;
  var slice = Array.prototype.slice;
  var toLowerCase = StringCtor.prototype.toLowerCase;
  var regexExec = RegExp.prototype.exec;
  var setTimeoutFn = w.setTimeout;
  var clearTimeoutFn = w.clearTimeout;
  var MessageChannelCtor = w.MessageChannel;
  var portProto = w.MessagePort.prototype;
  var portClose = portProto.close;
  var portPost = portProto.postMessage;
  var dateNow = Date.now;
  var portStart = portProto.start;
  var addListener = w.EventTarget.prototype.addEventListener;
  var removeListener = w.EventTarget.prototype.removeEventListener;
  var eventDataGetter = getOwnPropertyDescriptor(w.MessageEvent.prototype, "data").get;
  var channelPort1Getter = getOwnPropertyDescriptor(MessageChannelCtor.prototype, "port1").get;
  var channelPort2Getter = getOwnPropertyDescriptor(MessageChannelCtor.prototype, "port2").get;
  var pathAtStart = w.location.pathname;
  var parentWindow = w.parent;
  var postToParent = parentWindow.postMessage;
  var nameAtStart = typeof w.name === "string" ? w.name : "";
  var nonceMatch = apply(regexExec, /^ty:([A-Za-z0-9_-]{16,64})$/, [nameAtStart]);
  var NONCE = nonceMatch === null ? "" : nonceMatch[1];
  var MAX_REPORTS = 32;
  var reported = O.create(null);
  var reportCount = 0;

  /** Sends one security report per API to the shell (closed vocabulary, no payload). */
  function report(api) {
    if (reported[api] === true || reportCount >= MAX_REPORTS || parentWindow === w) {
      return;
    }
    reported[api] = true;
    reportCount += 1;
    try {
      apply(postToParent, parentWindow, [
        { ns: "papaia-studio", type: "report", kind: "blocked_api", api: api, nonce: NONCE },
        SHELL_ORIGIN,
      ]);
    } catch {
      // The shell is gone or not the expected origin; nothing else to do.
    }
  }

  function blocked(api) {
    report(api);
    return new TypeErrorCtor(
      "Blocked by the platform: " + api + " is not available in apps. Use the platform SDK.",
    );
  }

  function stub(api) {
    var fn = function () {
      throw blocked(api);
    };
    try {
      defineProperty(fn, "name", { value: api });
    } catch {
      // Older engines: the name is cosmetic.
    }
    return freeze(fn);
  }

  /** Pins `target[name]` to `value`; an existing accessor or method is replaced. */
  function pin(target, name, value) {
    if (target === null || target === undefined) {
      return;
    }
    try {
      defineProperty(target, name, { value: value, writable: false, configurable: false, enumerable: false });
    } catch {
      // Non-configurable built-ins cannot be replaced; CSP still applies to them.
    }
  }

  function pinGetter(target, name, getter) {
    if (target === null || target === undefined) {
      return;
    }
    try {
      defineProperty(target, name, { get: getter, configurable: false, enumerable: true });
    } catch {
      // See pin().
    }
  }

  // --------------------------------------------------------------- globals
  // The list mirrors papaia_studio_core.checks.runtime.BLOCKED_GLOBALS; a test
  // compares them.
  var GLOBALS = [
    "fetch",
    "XMLHttpRequest",
    "WebSocket",
    "WebSocketStream",
    "EventSource",
    "WebTransport",
    "RTCPeerConnection",
    "webkitRTCPeerConnection",
    "mozRTCPeerConnection",
    "RTCDataChannel",
    "RTCRtpSender",
    "RTCRtpReceiver",
    "RTCIceTransport",
    "RTCSctpTransport",
    "RTCDtlsTransport",
    "Worker",
    "SharedWorker",
    "BroadcastChannel",
    "PresentationRequest",
    "PaymentRequest",
    "Notification",
    "open",
    "print",
  ];
  for (var i = 0; i < GLOBALS.length; i += 1) {
    pin(w, GLOBALS[i], stub(GLOBALS[i]));
  }

  var navProto = w.Navigator === undefined ? null : w.Navigator.prototype;
  pin(navProto, "sendBeacon", stub("sendBeacon"));
  pinGetter(navProto, "serviceWorker", function () {
    report("serviceWorker");
    return undefined;
  });
  pinGetter(navProto, "mediaDevices", function () {
    report("mediaDevices");
    return undefined;
  });
  pinGetter(navProto, "clipboard", function () {
    report("clipboard");
    return undefined;
  });
  pin(navProto, "share", stub("share"));
  pin(navProto, "registerProtocolHandler", stub("registerProtocolHandler"));

  // ---------------------------------------------------- CSP violations
  // Loads that only CSP stops (images, styles, fonts, media, form posts)
  // never reach a stub. The violation event fires in this document first; the
  // prelude's capturing listener was registered before any app listener, so
  // app code cannot suppress it. Only the directive is reported, never the
  // blocked URL (it may carry the data the app tried to send).
  // The list mirrors papaia_studio_core.checks.runtime.CSP_DIRECTIVES.
  var CSP_DIRECTIVES = [
    "default-src",
    "connect-src",
    "img-src",
    "media-src",
    "font-src",
    "style-src",
    "style-src-elem",
    "style-src-attr",
    "script-src",
    "script-src-elem",
    "script-src-attr",
    "frame-src",
    "child-src",
    "worker-src",
    "object-src",
    "manifest-src",
    "form-action",
    "base-uri",
    "trusted-types",
    "require-trusted-types-for",
  ];
  var cspKnown = O.create(null);
  for (var c = 0; c < CSP_DIRECTIVES.length; c += 1) {
    cspKnown[CSP_DIRECTIVES[c]] = true;
  }
  var violationProto = w.SecurityPolicyViolationEvent === undefined ? null : w.SecurityPolicyViolationEvent.prototype;
  var directiveDescriptor = violationProto === null ? undefined : getOwnPropertyDescriptor(violationProto, "effectiveDirective");
  if (directiveDescriptor !== undefined && typeof directiveDescriptor.get === "function") {
    var directiveGetter = directiveDescriptor.get;
    apply(addListener, w, [
      "securitypolicyviolation",
      function (event) {
        var directive = StringCtor(apply(directiveGetter, event, []));
        if (cspKnown[directive] === true) {
          report("csp." + directive);
        }
      },
      true,
    ]);
  }

  // ------------------------------------------------------ navigation
  // The shell only ever changes the fragment of an app frame. When this
  // document is unloaded while the shell still frames it, app code navigated
  // the frame (to carry data in a URL); the shell's frame-src and the
  // app-host stop the request, and this report tells the shell. The capturing
  // listener was registered before any app listener.
  apply(addListener, w, [
    "pagehide",
    function () {
      report("navigation");
    },
    true,
  ]);

  // --------------------------------------------------- frames and realms
  var FRAME_TAGS = O.create(null);
  ["iframe", "frame", "frameset", "object", "embed", "portal", "fencedframe"].forEach(function (tag) {
    FRAME_TAGS[tag] = true;
  });
  var FRAME_SELECTOR = "iframe,frame,frameset,object,embed,portal,fencedframe";

  var NodeProto = w.Node.prototype;
  var ElementProto = w.Element.prototype;
  var DocumentProto = w.Document.prototype;
  var FragmentProto = w.DocumentFragment.prototype;
  var nodeTypeGetter = getOwnPropertyDescriptor(NodeProto, "nodeType").get;
  var localNameGetter = getOwnPropertyDescriptor(ElementProto, "localName").get;
  var elementQuery = ElementProto.querySelector;
  var fragmentQuery = FragmentProto.querySelector;
  var createElement = DocumentProto.createElement;
  var templateContentGetter = getOwnPropertyDescriptor(w.HTMLTemplateElement.prototype, "content").get;
  var innerHtmlDescriptor = getOwnPropertyDescriptor(ElementProto, "innerHTML");
  var originalInnerHtmlSet = innerHtmlDescriptor === undefined ? undefined : innerHtmlDescriptor.set;
  var doc = w.document;
  var trustedTypesObject = w.trustedTypes;
  var isTrustedHtml =
    trustedTypesObject !== undefined && typeof trustedTypesObject.isHTML === "function"
      ? trustedTypesObject.isHTML
      : undefined;
  var trustedHtmlToString = w.TrustedHTML === undefined ? undefined : w.TrustedHTML.prototype.toString;
  var ELEMENT_NODE = 1;
  var DOCUMENT_FRAGMENT_NODE = 11;

  /** True when `node` is or contains a frame-like element. */
  function containsFrame(node) {
    if (node === null || typeof node !== "object") {
      return false;
    }
    var type;
    try {
      type = apply(nodeTypeGetter, node, []);
    } catch {
      return false; // Not a Node: the original method will throw.
    }
    if (type === ELEMENT_NODE) {
      // localName of HTML elements is lower case; an upper-case name in the
      // HTML namespace is an unknown element, not a frame.
      if (FRAME_TAGS[StringCtor(apply(localNameGetter, node, []))] === true) {
        return true;
      }
      return apply(elementQuery, node, [FRAME_SELECTOR]) !== null;
    }
    if (type === DOCUMENT_FRAGMENT_NODE) {
      return apply(fragmentQuery, node, [FRAME_SELECTOR]) !== null;
    }
    return false;
  }

  function anyContainsFrame(args) {
    for (var k = 0; k < args.length; k += 1) {
      if (containsFrame(args[k])) {
        return true;
      }
    }
    return false;
  }

  /** Wraps a DOM insertion method so that frame-like nodes are refused. */
  function guardInsertion(proto, name, nodeArgs) {
    if (proto === null || proto === undefined) {
      return;
    }
    var original = proto[name];
    if (typeof original !== "function") {
      return;
    }
    var guarded = function () {
      // slice() creates own data properties; plain assignment could hit a
      // setter that app code defined on Array.prototype.
      var args = apply(slice, arguments, []);
      var candidates = nodeArgs === "all" ? args : [args[nodeArgs]];
      if (anyContainsFrame(candidates)) {
        throw blocked("nested-frame");
      }
      return apply(original, this, args);
    };
    pin(proto, name, guarded);
  }

  /** Parses `markup` inertly and reports whether it would create a frame. */
  function markupContainsFrame(markup) {
    if (originalInnerHtmlSet === undefined) {
      return true;
    }
    var template = apply(createElement, doc, ["template"]);
    apply(originalInnerHtmlSet, template, [markup]);
    return apply(fragmentQuery, apply(templateContentGetter, template, []), [FRAME_SELECTOR]) !== null;
  }

  /**
   * Converts a value handed to an HTML sink exactly once, so an object whose
   * toString changes between calls cannot pass the check with one string and
   * be inserted as another. TrustedHTML values are immutable and passed as is.
   */
  function snapshotMarkup(value) {
    if (isTrustedHtml !== undefined && apply(isTrustedHtml, trustedTypesObject, [value])) {
      // The internal value, not an overridable toString().
      return { check: apply(trustedHtmlToString, value, []), pass: value };
    }
    var text = StringCtor(value);
    return { check: text, pass: text };
  }

  function guardMarkupSetter(proto, name) {
    if (proto === null || proto === undefined) {
      return;
    }
    var descriptor = getOwnPropertyDescriptor(proto, name);
    if (descriptor === undefined || typeof descriptor.set !== "function") {
      return;
    }
    var originalSet = descriptor.set;
    try {
      defineProperty(proto, name, {
        get: descriptor.get,
        set: function (value) {
          var markup = snapshotMarkup(value);
          if (markupContainsFrame(markup.check)) {
            throw blocked("nested-frame");
          }
          apply(originalSet, this, [markup.pass]);
        },
        configurable: false,
        enumerable: descriptor.enumerable,
      });
    } catch {
      // See pin().
    }
  }

  function guardMarkupMethod(proto, name, markupIndex) {
    if (proto === null || proto === undefined) {
      return;
    }
    var original = proto[name];
    if (typeof original !== "function") {
      return;
    }
    pin(proto, name, function () {
      var args = apply(slice, arguments, []);
      var markup = snapshotMarkup(args[markupIndex]);
      if (markupContainsFrame(markup.check)) {
        throw blocked("nested-frame");
      }
      return apply(original, this, markupIndex === 1 ? [args[0], markup.pass] : [markup.pass]);
    });
  }

  var CharacterDataProto = w.CharacterData === undefined ? null : w.CharacterData.prototype;
  var DocumentTypeProto = w.DocumentType === undefined ? null : w.DocumentType.prototype;
  var ShadowRootProto = w.ShadowRoot === undefined ? null : w.ShadowRoot.prototype;
  var RangeProto = w.Range === undefined ? null : w.Range.prototype;

  guardInsertion(NodeProto, "appendChild", 0);
  guardInsertion(NodeProto, "insertBefore", 0);
  guardInsertion(NodeProto, "replaceChild", 0);
  [ElementProto, DocumentProto, FragmentProto, CharacterDataProto, DocumentTypeProto].forEach(function (proto) {
    ["append", "prepend", "after", "before", "replaceWith", "replaceChildren", "moveBefore"].forEach(function (name) {
      guardInsertion(proto, name, name === "moveBefore" ? 0 : "all");
    });
  });
  guardInsertion(ElementProto, "insertAdjacentElement", 1);
  guardInsertion(RangeProto, "insertNode", 0);
  guardInsertion(RangeProto, "surroundContents", 0);

  guardMarkupSetter(ElementProto, "innerHTML");
  guardMarkupSetter(ElementProto, "outerHTML");
  guardMarkupSetter(ShadowRootProto, "innerHTML");
  guardMarkupMethod(ElementProto, "insertAdjacentHTML", 1);

  // Declarative shadow roots cannot be inspected when closed, and
  // document.write can replace the document wholesale: both are refused.
  pin(ElementProto, "setHTMLUnsafe", stub("setHTMLUnsafe"));
  pin(ShadowRootProto, "setHTMLUnsafe", stub("setHTMLUnsafe"));
  pin(w.Document, "parseHTMLUnsafe", stub("parseHTMLUnsafe"));
  pin(DocumentProto, "write", stub("document.write"));
  pin(DocumentProto, "writeln", stub("document.write"));
  pin(DocumentProto, "open", stub("document.open"));
  var execCommand = DocumentProto.execCommand;
  if (typeof execCommand === "function") {
    pin(DocumentProto, "execCommand", function (command) {
      var args = apply(slice, arguments, []);
      var normalized = apply(toLowerCase, StringCtor(command), []);
      if (normalized === "inserthtml" || normalized === "copy" || normalized === "cut") {
        throw blocked("execCommand");
      }
      return apply(execCommand, this, args);
    });
  }

  function hideContentWindow(ctor) {
    if (ctor === undefined) {
      return;
    }
    var proto = ctor.prototype;
    pinGetter(proto, "contentWindow", function () {
      report("nested-frame");
      return null;
    });
    pinGetter(proto, "contentDocument", function () {
      report("nested-frame");
      return null;
    });
    pin(proto, "getSVGDocument", function () {
      report("nested-frame");
      return null;
    });
  }
  hideContentWindow(w.HTMLIFrameElement);
  hideContentWindow(w.HTMLFrameElement);
  hideContentWindow(w.HTMLObjectElement);
  hideContentWindow(w.HTMLEmbedElement);

  // ------------------------------------------------------------ handshake
  // The prelude opens the bridge channel itself, before app code exists, and
  // binds it to this bundle (tenant and digest from the real location) and to
  // the frame nonce the shell put into the frame name. The shell accepts
  // exactly one handshake per frame, so app code that navigates the frame to
  // another bundle cannot obtain a channel under this app's identity, and app
  // code cannot open a second channel of its own.
  var bundleMatch = apply(regexExec, /^\/a\/([A-Za-z0-9][A-Za-z0-9_-]{0,63})\/([0-9a-f]{64})\//, [pathAtStart]);
  var BUNDLE = bundleMatch === null ? "" : bundleMatch[1] + "/" + bundleMatch[2];
  var RETRY_DELAYS = [250, 500, 1000, 2000, 4000];
  var HANDSHAKE_TIMEOUT = 10000;
  var offered = [];
  var timers = [];
  var connection = null;
  var connectionError = false;
  var waiting = null;
  var buffered = [];
  var consumer = null;
  var taken = false;

  function isPlain(value) {
    return typeof value === "object" && value !== null && O.getPrototypeOf(value) === O.prototype;
  }

  function settle() {
    if (waiting === null) {
      return;
    }
    var resolve = waiting.resolve;
    var reject = waiting.reject;
    waiting = null;
    if (connection !== null) {
      resolve(connection);
    } else {
      reject(new TypeErrorCtor("The platform shell did not accept the connection."));
    }
  }

  function finishHandshake(winner, protocol) {
    for (var t = 0; t < timers.length; t += 1) {
      apply(clearTimeoutFn, w, [timers[t]]);
    }
    for (var p = 0; p < offered.length; p += 1) {
      if (offered[p].port !== winner) {
        apply(removeListener, offered[p].port, ["message", offered[p].listener]);
        apply(portClose, offered[p].port, []);
      }
    }
    if (winner === null) {
      connectionError = true;
    } else {
      connection = freeze({ port: winner, protocol: protocol });
    }
    settle();
  }

  function attempt() {
    if (connection !== null || connectionError || parentWindow === w || BUNDLE === "") {
      return;
    }
    var channel = new MessageChannelCtor();
    var port = apply(channelPort1Getter, channel, []);
    var entry = { port: port, listener: null };
    entry.listener = function (event) {
      var data = apply(eventDataGetter, event, []);
      if (connection !== null) {
        // After the welcome: hand messages to the SDK, buffering until it attaches.
        if (port !== connection.port) {
          return;
        }
        if (consumer === null) {
          if (buffered.length < 256) {
            buffered[buffered.length] = data;
          }
        } else {
          consumer(data);
        }
        return;
      }
      if (!isPlain(data) || data.ns !== "papaia-studio") {
        return;
      }
      if (data.type === "welcome" && data.protocol === 1) {
        finishHandshake(port, 1);
      } else if (data.type === "reject" || data.type === "welcome") {
        finishHandshake(null, 0);
      }
    };
    offered[offered.length] = entry;
    apply(addListener, port, ["message", entry.listener]);
    apply(portStart, port, []);
    try {
      apply(postToParent, parentWindow, [
        { ns: "papaia-studio", type: "hello", protocols: [1], sdk: "prelude-1", nonce: NONCE, bundle: BUNDLE },
        SHELL_ORIGIN,
        [apply(channelPort2Getter, channel, [])],
      ]);
    } catch {
      finishHandshake(null, 0);
    }
  }

  attempt();
  var elapsed = 0;
  for (var r = 0; r < RETRY_DELAYS.length; r += 1) {
    elapsed += RETRY_DELAYS[r];
    timers[timers.length] = apply(setTimeoutFn, w, [attempt, elapsed]);
  }
  timers[timers.length] = apply(setTimeoutFn, w, [
    function () {
      if (connection === null) {
        finishHandshake(null, 0);
      }
    },
    HANDSHAKE_TIMEOUT,
  ]);

  /**
   * Hands the bridge channel to the SDK, once. `onMessage` receives every
   * message the shell sends after the welcome, including those that arrived
   * before the SDK attached.
   */
  function takeConnection(onMessage) {
    if (taken || typeof onMessage !== "function") {
      return null;
    }
    taken = true;
    return new Promise(function (resolve, reject) {
      waiting = { resolve: resolve, reject: reject };
      if (connection !== null || connectionError) {
        settle();
      }
    }).then(function (live) {
      consumer = onMessage;
      var pending = buffered;
      buffered = [];
      for (var b = 0; b < pending.length; b += 1) {
        onMessage(pending[b]);
      }
      return live;
    });
  }

  // ------------------------------------------------------------- activity
  // Input inside the sandboxed frame never reaches the shell document, whose
  // kiosk idle timer would otherwise sign the person out while they work. The
  // listeners are registered before app code, on the capture phase of the
  // window, so app code cannot stop them; the message says only that input
  // happened, never what it was.
  var ACTIVITY_INTERVAL = 5000;
  var ACTIVITY_EVENTS = ["pointerdown", "keydown", "touchstart", "wheel"];
  var activityAt = -ACTIVITY_INTERVAL;
  function onActivity() {
    if (connection === null) {
      return;
    }
    var current = apply(dateNow, null, []);
    if (current - activityAt < ACTIVITY_INTERVAL) {
      return;
    }
    activityAt = current;
    try {
      apply(portPost, connection.port, [{ ns: "papaia-studio", type: "activity" }]);
    } catch {
      // The shell side is gone.
    }
  }
  for (var e = 0; e < ACTIVITY_EVENTS.length; e += 1) {
    apply(addListener, w, [ACTIVITY_EVENTS[e], onActivity, { capture: true, passive: true }]);
  }

  // Platform facts for the SDK: where the shell lives (so nothing is ever
  // posted with a wildcard target origin), the frame nonce, and the channel.
  pin(
    w,
    "papaiaStudioPlatform",
    freeze({
      shellOrigin: SHELL_ORIGIN,
      nonce: NONCE,
      bundle: BUNDLE,
      prelude: 1,
      takeConnection: freeze(takeConnection),
    }),
  );
})();
