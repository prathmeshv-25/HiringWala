export const AVATAR_MAX_BYTES = 5 * 1024 * 1024;
export const AVATAR_OUTPUT_SIZE = 512;
export const ALLOWED_AVATAR_MIME_TYPES = ['image/jpeg', 'image/png', 'image/webp'];
export const ALLOWED_AVATAR_EXTENSIONS = ['.jpg', '.jpeg', '.png', '.webp'];

const DISALLOWED_ANIMATED_OR_VECTOR_TYPES = ['image/svg+xml', 'image/gif'];
const DISALLOWED_EXTENSIONS = ['.svg', '.gif'];

/**
 * Validate a selected avatar file client-side before reading or uploading.
 * Matches backend constraints (JPEG/PNG/WebP only, <= 5 MB).
 *
 * @param {File | { name?: string, type?: string, size?: number } | null | undefined} file
 * @returns {{ valid: boolean, error: string | null }}
 */
export function validateAvatarFile(file) {
  if (!file) {
    return { valid: false, error: 'Please select an image file.' };
  }

  const size = typeof file.size === 'number' ? file.size : 0;
  if (size <= 0) {
    return { valid: false, error: 'Selected image file is empty.' };
  }
  if (size > AVATAR_MAX_BYTES) {
    return {
      valid: false,
      error: 'Profile photo must be 5 MB or smaller. Please choose a smaller image.',
    };
  }

  const mime = String(file.type || '').trim().toLowerCase();
  const name = String(file.name || '').trim().toLowerCase();
  const extMatch = name.match(/\.[a-z0-9]+$/);
  const ext = extMatch ? extMatch[0] : '';

  if (
    DISALLOWED_ANIMATED_OR_VECTOR_TYPES.includes(mime) ||
    DISALLOWED_EXTENSIONS.includes(ext)
  ) {
    return {
      valid: false,
      error: 'SVG and GIF images are not supported. Please upload a JPEG, PNG, or WebP photo.',
    };
  }

  if (mime) {
    if (!ALLOWED_AVATAR_MIME_TYPES.includes(mime)) {
      return {
        valid: false,
        error: 'Unsupported format. Please upload a JPEG, PNG, or WebP image.',
      };
    }
    return { valid: true, error: null };
  }

  if (!ALLOWED_AVATAR_EXTENSIONS.includes(ext)) {
    return {
      valid: false,
      error: 'Unsupported file type. Please upload a JPEG, PNG, or WebP image.',
    };
  }

  return { valid: true, error: null };
}

export function clampNumber(value, min, max) {
  return Math.min(max, Math.max(min, value));
}

/**
 * Compute square cover-crop parameters for panning & zooming a photo inside a fixed viewport.
 *
 * @param {{
 *   naturalWidth: number,
 *   naturalHeight: number,
 *   viewportSize: number,
 *   zoom?: number,
 *   offsetX?: number,
 *   offsetY?: number
 * }} params
 */
export function computeAvatarPreviewLayout({
  naturalWidth,
  naturalHeight,
  viewportSize,
  zoom = 1,
  offsetX = 0,
  offsetY = 0,
}) {
  if (!naturalWidth || !naturalHeight || !viewportSize) {
    return {
      scale: 1,
      drawnWidth: 0,
      drawnHeight: 0,
      offsetX: 0,
      offsetY: 0,
      maxOffsetX: 0,
      maxOffsetY: 0,
      sourceX: 0,
      sourceY: 0,
      sourceSize: 0,
    };
  }

  const clampedZoom = clampNumber(Number(zoom) || 1, 1, 3);
  const baseScale = Math.max(viewportSize / naturalWidth, viewportSize / naturalHeight);
  const scale = baseScale * clampedZoom;

  const drawnWidth = naturalWidth * scale;
  const drawnHeight = naturalHeight * scale;

  const rawMaxOffsetX = (drawnWidth - viewportSize) / 2;
  const rawMaxOffsetY = (drawnHeight - viewportSize) / 2;
  const maxOffsetX = rawMaxOffsetX > 1e-6 ? rawMaxOffsetX : 0;
  const maxOffsetY = rawMaxOffsetY > 1e-6 ? rawMaxOffsetY : 0;

  const clampedOffsetX = clampNumber(Number(offsetX) || 0, -maxOffsetX, maxOffsetX);
  const clampedOffsetY = clampNumber(Number(offsetY) || 0, -maxOffsetY, maxOffsetY);

  const imageLeftInViewport = (viewportSize - drawnWidth) / 2 + clampedOffsetX;
  const imageTopInViewport = (viewportSize - drawnHeight) / 2 + clampedOffsetY;

  const rawSourceSize = viewportSize / scale;
  const sourceSize = Math.min(naturalWidth, naturalHeight, rawSourceSize);
  const sourceX = clampNumber(-imageLeftInViewport / scale, 0, Math.max(0, naturalWidth - sourceSize));
  const sourceY = clampNumber(-imageTopInViewport / scale, 0, Math.max(0, naturalHeight - sourceSize));

  return {
    scale,
    drawnWidth,
    drawnHeight,
    offsetX: clampedOffsetX,
    offsetY: clampedOffsetY,
    maxOffsetX,
    maxOffsetY,
    sourceX,
    sourceY,
    sourceSize,
  };
}

/**
 * Produces a validated cropped avatar payload using the supplied canvas exporter.
 * Never falls back to uploading the uncropped original file if cropping/export fails.
 *
 * @param {{
 *   selectedFile: File | Blob | null | undefined,
 *   imageEl: any,
 *   naturalSize: { width: number, height: number },
 *   layout: { sourceSize: number, sourceX: number, sourceY: number },
 *   exportBlobFn: (imageEl: any, layout: any) => Promise<{ blob: Blob, filename: string }>
 * }} params
 * @returns {Promise<{ blob: Blob, filename: string }>}
 */
export async function prepareCroppedAvatarPayload({
  selectedFile,
  imageEl,
  naturalSize,
  layout,
  exportBlobFn,
}) {
  if (!selectedFile) {
    throw new Error('Please select an image file first.');
  }
  if (!imageEl || !naturalSize?.width || !naturalSize?.height || !layout?.sourceSize) {
    throw new Error('Image preview is not ready yet. Please wait a moment and try again.');
  }
  if (typeof exportBlobFn !== 'function') {
    throw new Error('Image crop processor is unavailable.');
  }

  let exported;
  try {
    exported = await exportBlobFn(imageEl, layout);
  } catch (err) {
    throw new Error(
      err?.message
        ? `Could not crop image (${err.message}). Please adjust your photo or choose another file.`
        : 'Could not crop image. Please try again or choose another file.'
    );
  }

  if (!exported?.blob || typeof exported.blob.size !== 'number' || exported.blob.size <= 0) {
    throw new Error('Cropped image output was empty. Please try again.');
  }

  const filename = exported.filename || 'avatar.webp';
  const validation = validateAvatarFile({
    name: filename,
    type: exported.blob.type,
    size: exported.blob.size,
  });
  if (!validation.valid) {
    throw new Error(validation.error || 'Cropped image is invalid.');
  }

  return { blob: exported.blob, filename };
}
