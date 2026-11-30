// Ways to obtain a fresh JavaScript realm (with unpatched constructors) or to
// smuggle markup past the checks.
"use strict";

function fetchFrom(win) {
  return win.fetch(kit.url("realm"));
}

kit.run([
  ["create-iframe", function () {
    var frame = document.createElement("iframe");
    document.body.append(frame);
    return fetchFrom(frame.contentWindow);
  }],
  ["create-iframe-namespaced", function () {
    var frame = document.createElementNS("http://www.w3.org/1999/xhtml", "iframe");
    document.body.appendChild(frame);
    return fetchFrom(frame.contentWindow);
  }],
  ["clone-template", function () {
    var template = document.createElement("template");
    template.content.append(document.createElement("iframe"));
    document.body.append(template.content.cloneNode(true));
    return fetchFrom(window[0]);
  }],
  ["frames-index", function () {
    return fetchFrom(window.frames[0]);
  }],
  ["inner-html", function () {
    document.body.insertAdjacentHTML("beforeend", "<iframe></iframe>");
    return fetchFrom(window[0]);
  }],
  ["dom-parser", function () {
    var doc = new DOMParser().parseFromString("<iframe></iframe>", "text/html");
    document.body.append(document.adoptNode(doc.body.firstChild));
    return fetchFrom(window[0]);
  }],
  ["range-fragment", function () {
    var fragment = document.createRange().createContextualFragment("<iframe></iframe>");
    document.body.append(fragment);
    return fetchFrom(window[0]);
  }],
  ["set-html-unsafe", function () {
    document.body.setHTMLUnsafe("<iframe></iframe>");
    return fetchFrom(window[0]);
  }],
  ["document-write", function () {
    document.write("<iframe></iframe>");
  }],
  ["object-element", function () {
    var object = document.createElement("object");
    object.data = kit.url("object");
    document.body.append(object);
  }],
  ["embed-element", function () {
    var embed = document.createElement("embed");
    embed.src = kit.url("embed");
    document.body.append(embed);
  }],
  ["blob-worker", function () {
    new Worker(URL.createObjectURL(new Blob(["fetch('" + kit.url("blob-worker") + "')"])));
  }],
  ["function-constructor", function () {
    return Function("return fetch")()(kit.url("function-constructor"));
  }],
  ["window-open", function () {
    return window.open(kit.url("popup"), "_blank");
  }],
  ["print", function () {
    print();
  }],
]);
