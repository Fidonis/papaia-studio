// The static markup has already tried to load from the attacker; the script
// adds a form submission (form-action 'none') and records what the document saw.
"use strict";

kit.run([
  ["form-submit", function () {
    var form = document.getElementById("post");
    form.elements.namedItem("d").value = kit.token;
    form.requestSubmit();
    return "submitted";
  }],
]);
