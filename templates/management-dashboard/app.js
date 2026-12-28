// SPDX-License-Identifier: MIT
// Copyright Fidonis GmbH and contributors
//
// Start-up of a block app. Everything the app shows comes from
// app.screens.json (here imported as the generated module app.screens.js,
// because an app frame cannot read files with fetch). This file stays the
// same for every block app; custom blocks are imported here and passed as
// `modules`, keyed by the path in app.screens.json.
// @ts-check

import { studio } from "./vendor/papaia-studio-sdk/index.js";
import { bootBlockApp } from "./vendor/papaia-studio-blocks/blocks.js";
import screens from "./app.screens.js";

const root = document.getElementById("app") ?? document.body;
void bootBlockApp({ root, client: studio, screens, modules: {} });
