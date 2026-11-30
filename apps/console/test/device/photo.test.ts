/**
 * Photo preparation (S6): size limits, scaling, JPEG checks and the EXIF
 * detector used by the end-to-end test.
 */
import { describe, expect, it } from "vitest";

import {
  clampEdge,
  type Drawable,
  encodeDrawable,
  hasExif,
  isJpeg,
  MAX_SOURCE_BYTES,
  type PhotoDeps,
  PhotoPrepareError,
  preparePhoto,
  scaledSize,
} from "../../src/features/runner/photo";

const JPEG_HEAD = [0xff, 0xd8, 0xff, 0xe0, 0x00, 0x10];

function deps(size: { width: number; height: number }, output: Blob = new Blob([new Uint8Array(JPEG_HEAD)], { type: "image/jpeg" })) {
  const encoded: { width: number; height: number }[] = [];
  let released = 0;
  const d: PhotoDeps = {
    decode: () => Promise.resolve({ source: {} as CanvasImageSource, ...size, release: () => { released += 1; } } satisfies Drawable),
    encode: (_source, width, height) => {
      encoded.push({ width, height });
      return Promise.resolve(output);
    },
  };
  return { deps: d, encoded, released: () => released };
}

describe("photo preparation", () => {
  it("clamps the longest edge into 640..4096 and never enlarges", () => {
    expect(clampEdge(100)).toBe(640);
    expect(clampEdge(9000)).toBe(4096);
    expect(clampEdge(Number.NaN)).toBe(2048);
    expect(scaledSize(4000, 3000, 2048)).toEqual({ width: 2048, height: 1536 });
    expect(scaledSize(3000, 4000, 1000)).toEqual({ width: 750, height: 1000 });
    expect(scaledSize(800, 600, 2048)).toEqual({ width: 800, height: 600 });
  });

  it("re-encodes a chosen file at the requested size and releases the decoded image", async () => {
    const fake = deps({ width: 4032, height: 3024 });
    const photo = await preparePhoto(new Blob([new Uint8Array(10)]), 1024, fake.deps);
    expect(fake.encoded).toEqual([{ width: 1024, height: 768 }]);
    expect(photo).toMatchObject({ width: 1024, height: 768 });
    expect(photo.blob.type).toBe("image/jpeg");
    expect(fake.released()).toBe(1);
  });

  it("refuses oversized, unreadable and non-JPEG results", async () => {
    const big = { size: MAX_SOURCE_BYTES + 1 } as Blob;
    await expect(preparePhoto(big, 2048, deps({ width: 1, height: 1 }).deps)).rejects.toMatchObject({ reason: "too_large" });
    const broken: PhotoDeps = { decode: () => Promise.reject(new Error("bad")), encode: () => Promise.reject(new Error("never")) };
    await expect(preparePhoto(new Blob(["x"]), 2048, broken)).rejects.toMatchObject({ reason: "unreadable" });
    const png = deps({ width: 10, height: 10 }, new Blob([new Uint8Array([0x89, 0x50, 0x4e])]));
    await expect(preparePhoto(new Blob(["x"]), 2048, png.deps)).rejects.toBeInstanceOf(PhotoPrepareError);
    await expect(encodeDrawable({ source: {} as CanvasImageSource, width: 0, height: 0 }, 2048, png.deps)).rejects.toMatchObject({ reason: "unreadable" });
  });

  it("recognises JPEGs and EXIF segments", () => {
    expect(isJpeg(new Uint8Array(JPEG_HEAD))).toBe(true);
    expect(isJpeg(new Uint8Array([0x89, 0x50]))).toBe(false);
    // SOI, APP0 (len 4), APP1 (len 4), SOS
    const withExif = new Uint8Array([0xff, 0xd8, 0xff, 0xe0, 0x00, 0x04, 0, 0, 0xff, 0xe1, 0x00, 0x04, 0, 0, 0xff, 0xda, 0, 2]);
    const clean = new Uint8Array([0xff, 0xd8, 0xff, 0xe0, 0x00, 0x04, 0, 0, 0xff, 0xda, 0, 2]);
    expect(hasExif(withExif)).toBe(true);
    expect(hasExif(clean)).toBe(false);
  });
});
