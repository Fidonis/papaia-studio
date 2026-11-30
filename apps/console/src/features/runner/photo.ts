/**
 * Photo preparation in the shell (contract §5 S6, ADR-0042).
 *
 * Why the shell re-encodes every photo before it leaves the device: camera
 * files carry EXIF data (GPS position, device serial, owner name, time). The
 * image is decoded, drawn onto a canvas at most `maxEdge` pixels long and
 * encoded again as JPEG (quality 0.85). A canvas holds pixels only, so the
 * new file has no metadata at all. The gateway strips metadata segments
 * again on upload, so a modified shell cannot smuggle them through either.
 *
 * Orientation is applied while decoding (`imageOrientation: "from-image"`),
 * because the orientation tag is dropped with the rest of EXIF.
 */

/** Bounds of the longest edge (contract S6). */
export const MAX_EDGE = { min: 640, max: 4096, default: 2048 } as const;

/** JPEG quality of the stored photo (contract S6). */
export const JPEG_QUALITY = 0.85;

/** Largest file the shell reads at all; bigger camera files are refused before decoding. */
export const MAX_SOURCE_BYTES = 40 * 1024 * 1024;

/** The gateway's upload limit (`attachments.MAX_ATTACHMENT_BYTES`). */
export const MAX_UPLOAD_BYTES = 10 * 1024 * 1024;

/** Why a photo could not be prepared; each has a message in `device.capture.errors`. */
export type PhotoError = "too_large" | "unreadable" | "encode_failed";

/** Raised by {@link preparePhoto}. */
export class PhotoPrepareError extends Error {
  override readonly name = "PhotoPrepareError";

  constructor(readonly reason: PhotoError) {
    super(reason);
  }
}

/** A JPEG ready for upload. */
export interface PreparedPhoto {
  readonly blob: Blob;
  readonly width: number;
  readonly height: number;
}

/** `maxEdge` clamped into the allowed range (the bridge validates it too). */
export function clampEdge(maxEdge: number): number {
  if (!Number.isFinite(maxEdge)) return MAX_EDGE.default;
  return Math.min(MAX_EDGE.max, Math.max(MAX_EDGE.min, Math.round(maxEdge)));
}

/** Target size: the longest edge at most `maxEdge`; never enlarged. */
export function scaledSize(width: number, height: number, maxEdge: number): { readonly width: number; readonly height: number } {
  const edge = clampEdge(maxEdge);
  const longest = Math.max(width, height);
  if (longest <= edge) return { width, height };
  const scale = edge / longest;
  return { width: Math.max(1, Math.round(width * scale)), height: Math.max(1, Math.round(height * scale)) };
}

/** True when `bytes` start with the JPEG start-of-image marker. */
export function isJpeg(bytes: Uint8Array): boolean {
  return bytes.length >= 3 && bytes[0] === 0xff && bytes[1] === 0xd8 && bytes[2] === 0xff;
}

/** True when a JPEG contains an APP1 (EXIF or XMP) segment before the image data. */
export function hasExif(bytes: Uint8Array): boolean {
  let i = 2;
  while (i + 4 <= bytes.length && bytes[i] === 0xff) {
    const marker = bytes[i + 1] ?? 0;
    if (marker === 0xda) return false; // start of scan: no metadata after this point
    if (marker === 0xe1) return true;
    const length = ((bytes[i + 2] ?? 0) << 8) | (bytes[i + 3] ?? 0);
    i += 2 + length;
  }
  return false;
}

/** A drawable source with its natural size. */
export interface Drawable {
  readonly source: CanvasImageSource;
  readonly width: number;
  readonly height: number;
  release?(): void;
}

/** Seams for tests (happy-dom has no canvas or image decoder). */
export interface PhotoDeps {
  decode(file: Blob): Promise<Drawable>;
  encode(source: Drawable, width: number, height: number): Promise<Blob>;
}

async function decodeInBrowser(file: Blob): Promise<Drawable> {
  const bitmap = await createImageBitmap(file, { imageOrientation: "from-image" });
  return { source: bitmap, width: bitmap.width, height: bitmap.height, release: () => { bitmap.close(); } };
}

async function encodeInBrowser(drawable: Drawable, width: number, height: number): Promise<Blob> {
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const context = canvas.getContext("2d");
  if (context === null) throw new PhotoPrepareError("encode_failed");
  context.drawImage(drawable.source, 0, 0, width, height);
  const blob = await new Promise<Blob | null>((resolve) => {
    canvas.toBlob(resolve, "image/jpeg", JPEG_QUALITY);
  });
  // Free the pixel buffer at once; phones run out of canvas memory quickly.
  canvas.width = 0;
  canvas.height = 0;
  if (blob === null) throw new PhotoPrepareError("encode_failed");
  return blob;
}

export const BROWSER_PHOTO_DEPS: PhotoDeps = { decode: decodeInBrowser, encode: encodeInBrowser };

/**
 * Scales and re-encodes a drawable (a decoded file or a video frame) into a
 * metadata-free JPEG at most `maxEdge` pixels long.
 */
export async function encodeDrawable(drawable: Drawable, maxEdge: number, deps: PhotoDeps = BROWSER_PHOTO_DEPS): Promise<PreparedPhoto> {
  if (drawable.width <= 0 || drawable.height <= 0) throw new PhotoPrepareError("unreadable");
  const size = scaledSize(drawable.width, drawable.height, maxEdge);
  const blob = await deps.encode(drawable, size.width, size.height);
  const head = new Uint8Array(await blob.slice(0, 3).arrayBuffer());
  if (!isJpeg(head)) throw new PhotoPrepareError("encode_failed");
  if (blob.size > MAX_UPLOAD_BYTES) throw new PhotoPrepareError("too_large");
  return { blob: blob.type === "image/jpeg" ? blob : new Blob([blob], { type: "image/jpeg" }), ...size };
}

/** Decodes a chosen file and re-encodes it (see {@link encodeDrawable}). */
export async function preparePhoto(file: Blob, maxEdge: number, deps: PhotoDeps = BROWSER_PHOTO_DEPS): Promise<PreparedPhoto> {
  if (file.size > MAX_SOURCE_BYTES) throw new PhotoPrepareError("too_large");
  let drawable: Drawable;
  try {
    drawable = await deps.decode(file);
  } catch {
    throw new PhotoPrepareError("unreadable");
  }
  try {
    return await encodeDrawable(drawable, maxEdge, deps);
  } finally {
    drawable.release?.();
  }
}
