/**
 * A QR code as inline SVG: nothing is loaded and nothing leaves the page.
 *
 * Always dark on white with the quiet zone of four modules around it, also in
 * dark mode: many cameras do not read an inverted code.
 */
import qrcode from "qrcode-generator";
import { type ReactNode, useMemo } from "react";

const QUIET = 4;

/** SVG path of the dark modules of `text`, and the side of the whole picture in modules. */
export function qrPath(text: string): { readonly path: string; readonly side: number } {
  const code = qrcode(0, "M");
  code.addData(text, "Byte");
  code.make();
  const count = code.getModuleCount();
  let path = "";
  for (let row = 0; row < count; row += 1) {
    for (let col = 0; col < count; col += 1) {
      if (!code.isDark(row, col)) continue;
      let end = col + 1;
      while (end < count && code.isDark(row, end)) end += 1;
      path += `M${String(col + QUIET)} ${String(row + QUIET)}h${String(end - col)}v1h-${String(end - col)}z`;
      col = end;
    }
  }
  return { path, side: count + 2 * QUIET };
}

export function QrCode({ text, label }: { readonly text: string; readonly label: string }): ReactNode {
  const { path, side } = useMemo(() => qrPath(text), [text]);
  return (
    <svg className="qr-code" viewBox={`0 0 ${String(side)} ${String(side)}`} role="img" aria-label={label} shapeRendering="crispEdges">
      <rect width={side} height={side} fill="#ffffff" />
      <path d={path} fill="#000000" />
    </svg>
  );
}
