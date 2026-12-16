import { validateCompanyLogoFile } from './companyBranding.js';

export const LOGO_MIN_ZOOM = 1;
export const LOGO_MAX_ZOOM = 4;
export const LOGO_MAX_OUTPUT_WIDTH = 1024;
export const LOGO_MAX_OUTPUT_HEIGHT = 512;
export const LOGO_SQUARE_OUTPUT_SIZE = 512;
export const LOGO_KEYBOARD_PAN_STEP = 12;

export const LOGO_FRAME_MODES = ['square', 'wide', 'original'];
export const LOGO_FRAMING_MODES = ['fit', 'fill'];

export function clampNumber(value, min, max) {
  return Math.min(max, Math.max(min, value));
}

/**
 * Returns true if the input logo format natively supports an alpha channel (PNG or WebP).
 * Opaque formats (JPEG) return false so uncovered margins use solid white instead of unexpected alpha.
 */
export function isAlphaCapableLogoFile(file) {
  if (!file) return false;
  const mime = String(file.type || '').trim().toLowerCase();
  if (mime === 'image/png' || mime === 'image/webp') return true;
  if (mime === 'image/jpeg' || mime === 'image/jpg') return false;
  const name = String(file.name || '').trim().toLowerCase();
  return name.endsWith('.png') || name.endsWith('.webp');
}

/**
 * Picks a sensible initial crop frame preset based on the uploaded image's natural aspect ratio.
 */
export function getDefaultLogoFrameMode(naturalWidth, naturalHeight) {
  if (!naturalWidth || !naturalHeight) return 'square';
  const ratio = naturalWidth / naturalHeight;
  return ratio >= 1.45 ? 'wide' : 'square';
}

/**
 * Resolves preview viewport dimensions and export dimensions (bounded within 1024x512).
 *
 * - `square`: 224x224 preview -> 512x512 output
 * - `wide`: 280x140 preview -> 1024x512 output
 * - `original`: preserves the natural aspect ratio without minimum-size distortion
 *   or unnecessary upscaling of small raster logos, downscaling only when exceeding 1024x512.
 *
 * @param {'square' | 'wide' | 'original'} frameMode
 * @param {number} naturalWidth
 * @param {number} naturalHeight
 */
export function getLogoViewportDimensions(frameMode, naturalWidth = 0, naturalHeight = 0) {
  if (frameMode === 'wide') {
    return {
      viewportWidth: 280,
      viewportHeight: 140,
      outputWidth: LOGO_MAX_OUTPUT_WIDTH,
      outputHeight: LOGO_MAX_OUTPUT_HEIGHT,
    };
  }

  if (frameMode === 'original' && naturalWidth > 0 && naturalHeight > 0) {
    const vpScale = Math.min(280 / naturalWidth, 168 / naturalHeight);
    const viewportWidth = Math.max(1, Math.round(naturalWidth * vpScale));
    const viewportHeight = Math.max(1, Math.round(naturalHeight * vpScale));

    // Never upscale small raster logos in Original mode; downscale only if > 1024x512.
    const outScale = Math.min(
      1,
      LOGO_MAX_OUTPUT_WIDTH / naturalWidth,
      LOGO_MAX_OUTPUT_HEIGHT / naturalHeight
    );
    const outputWidth = Math.min(
      LOGO_MAX_OUTPUT_WIDTH,
      Math.max(1, Math.round(naturalWidth * outScale))
    );
    const outputHeight = Math.min(
      LOGO_MAX_OUTPUT_HEIGHT,
      Math.max(1, Math.round(naturalHeight * outScale))
    );
    return {
      viewportWidth,
      viewportHeight,
      outputWidth,
      outputHeight,
    };
  }

  return {
    viewportWidth: 224,
    viewportHeight: 224,
    outputWidth: LOGO_SQUARE_OUTPUT_SIZE,
    outputHeight: LOGO_SQUARE_OUTPUT_SIZE,
  };
}

/**
 * Computes the zoom factor needed (under `fit` mode) for the logo image to cover the active crop box.
 */
export function computeFillLogoZoom({
  naturalWidth,
  naturalHeight,
  viewportWidth,
  viewportHeight,
}) {
  if (!naturalWidth || !naturalHeight || !viewportWidth || !viewportHeight) {
    return LOGO_MIN_ZOOM;
  }
  const baseScale = Math.min(viewportWidth / naturalWidth, viewportHeight / naturalHeight);
  const coverScale = Math.max(viewportWidth / naturalWidth, viewportHeight / naturalHeight);
  if (!baseScale) return LOGO_MIN_ZOOM;
  return clampNumber(Number((coverScale / baseScale).toFixed(2)), LOGO_MIN_ZOOM, LOGO_MAX_ZOOM);
}

/**
 * Compute layout parameters for panning & zooming a company logo inside a crop frame
 * without distorting the source aspect ratio.
 *
 * - `framingMode = 'fit'`: at 1.0x uses `contain` (`Math.min`) so the entire logo fits inside the frame.
 * - `framingMode = 'fill'`: at 1.0x uses `cover` (`Math.max`) so the logo fills 100% of the frame (cropping overflow).
 *   (In `'original'` preset, `contain` and `cover` match at 1.0x.)
 *
 * Output coordinates (`destX`, `destY`, `destWidth`, `destHeight`) are computed directly
 * from `outputWidth`/`outputHeight` and source aspect ratio so integer preview rounding
 * cannot introduce skew on extreme banners or tall logos.
 */
export function computeLogoCropLayout({
  naturalWidth,
  naturalHeight,
  viewportWidth,
  viewportHeight,
  outputWidth,
  outputHeight,
  framingMode = 'fit',
  zoom = 1,
  offsetX = 0,
  offsetY = 0,
}) {
  if (!naturalWidth || !naturalHeight || !viewportWidth || !viewportHeight) {
    return {
      framingMode: framingMode === 'fill' ? 'fill' : 'fit',
      viewportWidth: viewportWidth || 0,
      viewportHeight: viewportHeight || 0,
      outputWidth: outputWidth || 0,
      outputHeight: outputHeight || 0,
      scale: 1,
      drawnWidth: 0,
      drawnHeight: 0,
      offsetX: 0,
      offsetY: 0,
      maxOffsetX: 0,
      maxOffsetY: 0,
      leftInViewport: 0,
      topInViewport: 0,
      destX: 0,
      destY: 0,
      destWidth: 0,
      destHeight: 0,
    };
  }

  const resolvedFraming = framingMode === 'fill' ? 'fill' : 'fit';
  const resolvedOutW = outputWidth || viewportWidth;
  const resolvedOutH = outputHeight || viewportHeight;
  const clampedZoom = clampNumber(Number(zoom) || LOGO_MIN_ZOOM, LOGO_MIN_ZOOM, LOGO_MAX_ZOOM);

  const previewBaseScale =
    resolvedFraming === 'fill'
      ? Math.max(viewportWidth / naturalWidth, viewportHeight / naturalHeight)
      : Math.min(viewportWidth / naturalWidth, viewportHeight / naturalHeight);
  const scale = previewBaseScale * clampedZoom;

  const drawnWidth = naturalWidth * scale;
  const drawnHeight = naturalHeight * scale;

  const rawMaxOffsetX = (drawnWidth - viewportWidth) / 2;
  const rawMaxOffsetY = (drawnHeight - viewportHeight) / 2;
  const maxOffsetX = rawMaxOffsetX > 1e-6 ? rawMaxOffsetX : 0;
  const maxOffsetY = rawMaxOffsetY > 1e-6 ? rawMaxOffsetY : 0;

  const clampedOffsetX = clampNumber(Number(offsetX) || 0, -maxOffsetX, maxOffsetX);
  const clampedOffsetY = clampNumber(Number(offsetY) || 0, -maxOffsetY, maxOffsetY);

  const leftInViewport = (viewportWidth - drawnWidth) / 2 + clampedOffsetX;
  const topInViewport = (viewportHeight - drawnHeight) / 2 + clampedOffsetY;

  const outBaseScale =
    resolvedFraming === 'fill'
      ? Math.max(resolvedOutW / naturalWidth, resolvedOutH / naturalHeight)
      : Math.min(resolvedOutW / naturalWidth, resolvedOutH / naturalHeight);
  const destWidth = naturalWidth * outBaseScale * clampedZoom;
  const destHeight = naturalHeight * outBaseScale * clampedZoom;

  const outMaxOffsetX = Math.max(0, (destWidth - resolvedOutW) / 2);
  const outMaxOffsetY = Math.max(0, (destHeight - resolvedOutH) / 2);
  const panFractionX = maxOffsetX > 0 ? clampedOffsetX / maxOffsetX : 0;
  const panFractionY = maxOffsetY > 0 ? clampedOffsetY / maxOffsetY : 0;

  const destX = (resolvedOutW - destWidth) / 2 + panFractionX * outMaxOffsetX;
  const destY = (resolvedOutH - destHeight) / 2 + panFractionY * outMaxOffsetY;

  return {
    framingMode: resolvedFraming,
    viewportWidth,
    viewportHeight,
    outputWidth: resolvedOutW,
    outputHeight: resolvedOutH,
    scale,
    drawnWidth,
    drawnHeight,
    offsetX: clampedOffsetX,
    offsetY: clampedOffsetY,
    maxOffsetX,
    maxOffsetY,
    leftInViewport,
    topInViewport,
    destX,
    destY,
    destWidth,
    destHeight,
  };
}

/**
 * Computes bounded pan offsets when navigating the crop stage with keyboard arrow keys.
 */
export function computeKeyboardPanOffset({
  key,
  shiftKey = false,
  layout,
  step = LOGO_KEYBOARD_PAN_STEP,
}) {
  if (!layout || (layout.maxOffsetX <= 0 && layout.maxOffsetY <= 0)) {
    return null;
  }
  const delta = shiftKey ? step * 2 : step;
  let nextX = layout.offsetX || 0;
  let nextY = layout.offsetY || 0;

  if (key === 'ArrowLeft') {
    nextX -= delta;
  } else if (key === 'ArrowRight') {
    nextX += delta;
  } else if (key === 'ArrowUp') {
    nextY -= delta;
  } else if (key === 'ArrowDown') {
    nextY += delta;
  } else {
    return null;
  }

  return {
    x: clampNumber(nextX, -layout.maxOffsetX, layout.maxOffsetX),
    y: clampNumber(nextY, -layout.maxOffsetY, layout.maxOffsetY),
  };
}

/**
 * Renders the framed logo to an offscreen canvas, preserving transparency for PNG/WebP
 * inputs and backing uncovered margins in `#ffffff` for opaque JPEG inputs.
 */
export function exportCroppedLogoCanvas({
  imageEl,
  layout,
  preserveAlpha = true,
  createCanvas = () => document.createElement('canvas'),
}) {
  return new Promise((resolve, reject) => {
    const canvas = createCanvas();
    canvas.width = layout.outputWidth;
    canvas.height = layout.outputHeight;
    const ctx = canvas.getContext('2d');
    if (!ctx) {
      reject(new Error('Could not initialize image processor.'));
      return;
    }

    ctx.clearRect(0, 0, layout.outputWidth, layout.outputHeight);

    const hasUncoveredMargin =
      layout.destX > 0.5 ||
      layout.destY > 0.5 ||
      layout.destX + layout.destWidth < layout.outputWidth - 0.5 ||
      layout.destY + layout.destHeight < layout.outputHeight - 0.5;

    if (!preserveAlpha && hasUncoveredMargin) {
      ctx.fillStyle = '#ffffff';
      ctx.fillRect(0, 0, layout.outputWidth, layout.outputHeight);
    }

    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = 'high';
    ctx.drawImage(
      imageEl,
      layout.destX,
      layout.destY,
      layout.destWidth,
      layout.destHeight
    );

    canvas.toBlob(
      (webpBlob) => {
        if (webpBlob && webpBlob.size > 0) {
          resolve({ blob: webpBlob, filename: 'logo.webp' });
          return;
        }
        canvas.toBlob(
          (pngBlob) => {
            if (pngBlob && pngBlob.size > 0) {
              resolve({ blob: pngBlob, filename: 'logo.png' });
              return;
            }
            reject(new Error('Could not encode cropped logo image.'));
          },
          'image/png'
        );
      },
      'image/webp',
      0.92
    );
  });
}

/**
 * Produces a validated framed/cropped company logo payload using the supplied canvas exporter.
 * Rejects explicitly if crop export fails rather than silently uploading an uncropped fallback.
 */
export async function prepareCroppedLogoPayload({
  selectedFile,
  imageEl,
  naturalSize,
  layout,
  exportBlobFn,
}) {
  if (!selectedFile) {
    throw new Error('Please select a company logo file first.');
  }
  if (
    !imageEl ||
    !naturalSize?.width ||
    !naturalSize?.height ||
    !layout?.drawnWidth ||
    !layout?.drawnHeight ||
    !layout?.outputWidth ||
    !layout?.outputHeight
  ) {
    throw new Error('Logo preview is not ready yet. Please wait a moment and try again.');
  }
  if (typeof exportBlobFn !== 'function') {
    throw new Error('Logo crop processor is unavailable.');
  }

  let exported;
  try {
    exported = await exportBlobFn(imageEl, layout, {
      preserveAlpha: isAlphaCapableLogoFile(selectedFile),
    });
  } catch (err) {
    throw new Error(
      err?.message
        ? `Could not crop company logo (${err.message}). Please adjust the framing or choose another file.`
        : 'Could not crop company logo. Please try again or choose another file.'
    );
  }

  if (!exported?.blob || typeof exported.blob.size !== 'number' || exported.blob.size <= 0) {
    throw new Error('Cropped logo output was empty. Please try again.');
  }

  const filename = exported.filename || 'logo.webp';
  const validation = validateCompanyLogoFile({
    name: filename,
    type: exported.blob.type,
    size: exported.blob.size,
  });
  if (!validation.valid) {
    throw new Error(validation.error || 'Cropped company logo is invalid.');
  }

  return { blob: exported.blob, filename };
}

/**
 * Resolves a fallback focus target element when closing the logo modal leaves focus orphaned
 * (e.g., removing an existing logo unmounts the `Crop / Zoom` or `Remove Logo` trigger).
 */
export function resolveLogoModalCloseFocusTarget({
  postRemoval = false,
  activeElement = null,
  bodyElement = null,
  uploadTriggerEl = null,
} = {}) {
  if (postRemoval || !activeElement || activeElement === bodyElement) {
    return uploadTriggerEl || null;
  }
  return null;
}
