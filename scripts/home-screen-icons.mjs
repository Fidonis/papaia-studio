#!/usr/bin/env node
/**
 * Draws the home screen symbols of apps (ADR-0105) as palette PNGs into
 * services/gateway/src/papaia_studio_gateway/home_screen_icons/.
 *
 * Each picture is the white Lucide symbol on a full ground. The symbol takes
 * half of the side, so it stays inside the safe zone of a maskable icon (a
 * circle of 80 %): one picture serves every shape a device cuts out. Palette
 * entry i is the share i / 63 of white; the gateway writes the palette in the
 * author's colour (home_screen.py).
 *
 * The names are those of HomeScreenIcon in the manifest schema, the shapes
 * those the console vendors (apps/console/src/components/icons/lucide.ts).
 *
 * Usage: node scripts/home-screen-icons.mjs [target folder]
 * Needs Playwright's Chromium (npx playwright install chromium).
 */
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { crc32, deflateSync } from "node:zlib";

const root = fileURLToPath(new URL("..", import.meta.url));
const { chromium } = createRequire(join(root, "tests", "e2e", "package.json"))("@playwright/test");
const { ICON_NODES } = await import(join(root, "apps", "console", "src", "components", "icons", "lucide.ts"));

const SIZES = [180, 192, 512];
const LEVELS = 64;
/** Share of the side the 24-unit drawing takes. */
const SHARE = 0.5;

const schema = JSON.parse(readFileSync(join(root, "packages", "core", "src", "papaia_studio_core", "schema", "manifest.v1.json"), "utf8"));
const names = schema.$defs.HomeScreenIcon.enum;
const target = process.argv[2] ?? join(root, "services", "gateway", "src", "papaia_studio_gateway", "home_screen_icons");

function chunk(type, data) {
  const body = Buffer.concat([Buffer.from(type, "latin1"), data]);
  const length = Buffer.alloc(4);
  length.writeUInt32BE(data.length);
  const sum = Buffer.alloc(4);
  sum.writeUInt32BE(crc32(body));
  return Buffer.concat([length, body, sum]);
}

function png(size, levels) {
  const header = Buffer.alloc(13);
  header.writeUInt32BE(size, 0);
  header.writeUInt32BE(size, 4);
  header.set([8, 3, 0, 0, 0], 8);
  const palette = Buffer.from(Array.from({ length: LEVELS }, (_, i) => Array(3).fill(Math.round((255 * i) / (LEVELS - 1)))).flat());
  const rows = Buffer.alloc((size + 1) * size);
  for (let y = 0; y < size; y += 1) rows.set(levels.slice(y * size, (y + 1) * size), y * (size + 1) + 1);
  return Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), chunk("IHDR", header), chunk("PLTE", palette), chunk("IDAT", deflateSync(rows, { level: 9 })), chunk("IEND", Buffer.alloc(0))]);
}

const browser = await chromium.launch();
const page = await browser.newPage();
mkdirSync(target, { recursive: true });
for (const name of names) {
  const node = ICON_NODES[name];
  if (node === undefined) throw new Error(`the console has no symbol ${name}`);
  const inner = node.map(([tag, attrs]) => `<${tag} ${Object.entries(attrs).map(([k, v]) => `${k}="${v}"`).join(" ")}/>`).join("");
  for (const size of SIZES) {
    const side = 24 / SHARE;
    const at = -(side - 24) / 2;
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}" viewBox="${at} ${at} ${side} ${side}" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${inner}</svg>`;
    const levels = await page.evaluate(
      async ([source, edge, top]) => {
        const image = new Image();
        image.src = `data:image/svg+xml;base64,${btoa(source)}`;
        await image.decode();
        const canvas = new OffscreenCanvas(edge, edge);
        const context = canvas.getContext("2d");
        context.drawImage(image, 0, 0, edge, edge);
        const { data } = context.getImageData(0, 0, edge, edge);
        return Array.from({ length: edge * edge }, (_, i) => Math.round((data[i * 4 + 3] / 255) * top));
      },
      [svg, size, LEVELS - 1],
    );
    writeFileSync(join(target, `${name}-${size}.png`), png(size, levels));
  }
}
await browser.close();
console.log(`wrote ${names.length * SIZES.length} pictures to ${target}`);
