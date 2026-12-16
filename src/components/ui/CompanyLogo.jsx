import { useEffect, useState } from 'react';
import { getInitials } from '../../utils/helpers';
import { resolvePublicCompanyLogoUrl } from '../../utils/companyBranding';
import {
  fetchPublicOrgLogo,
  isOrganizationLogoKnownMissing,
} from '../../utils/companyLogoCache';

const SIZE_CLASSES = {
  sm: 'h-9 w-9 text-xs rounded-lg p-1',
  md: 'h-12 w-12 text-sm rounded-xl p-1.5',
  lg: 'h-16 w-16 text-lg rounded-xl p-1.5',
  xl: 'h-20 w-20 text-xl rounded-2xl p-2',
  preview: 'h-24 w-36 text-xl rounded-2xl p-2.5',
};

/**
 * Displays an organization's company logo using `object-fit: contain` (preserving aspect ratio
 * without cropping or distortion) and falls back cleanly to organization initials.
 */
export default function CompanyLogo({
  src,
  name = '',
  size = 'lg',
  alt,
  className = '',
}) {
  const [loadedImgSrc, setLoadedImgSrc] = useState(null);
  const [failedImgSrc, setFailedImgSrc] = useState(null);
  const [fetchState, setFetchState] = useState({ src: null, status: null, url: null });

  const resolvedSrc = resolvePublicCompanyLogoUrl(src);
  const isBlobPreview = Boolean(resolvedSrc && /^blob:/i.test(resolvedSrc));
  const knownMissing = Boolean(resolvedSrc && !isBlobPreview && isOrganizationLogoKnownMissing(resolvedSrc));

  useEffect(() => {
    if (!resolvedSrc || isBlobPreview || knownMissing) {
      return undefined;
    }

    let isActive = true;
    let createdObjectUrl = null;
    const controller = new AbortController();

    fetchPublicOrgLogo(resolvedSrc, { signal: controller.signal }).then((result) => {
      if (!isActive || controller.signal.aborted) return;
      if (result.status === 'ok' && result.blob) {
        createdObjectUrl = URL.createObjectURL(result.blob);
        setFetchState({ src: resolvedSrc, status: 'ok', url: createdObjectUrl });
      } else if (result.status !== 'aborted') {
        setFetchState({ src: resolvedSrc, status: 'failed', url: null });
      }
    });

    return () => {
      isActive = false;
      controller.abort();
      if (createdObjectUrl) {
        URL.revokeObjectURL(createdObjectUrl);
      }
    };
  }, [resolvedSrc, isBlobPreview, knownMissing]);

  const activeFetchFailed = Boolean(
    resolvedSrc && !isBlobPreview && fetchState.src === resolvedSrc && fetchState.status === 'failed'
  );
  const imgSrc = !resolvedSrc || knownMissing || activeFetchFailed
    ? null
    : isBlobPreview
      ? resolvedSrc
      : fetchState.src === resolvedSrc && fetchState.status === 'ok'
        ? fetchState.url
        : null;

  const imgErrored = Boolean(imgSrc) && failedImgSrc === imgSrc;
  const imageFailed = Boolean(resolvedSrc) && (knownMissing || activeFetchFailed || imgErrored);
  const isWaitingForPublicFetch = Boolean(resolvedSrc && !imageFailed && !isBlobPreview && !imgSrc);
  const shouldRenderImg = Boolean(imgSrc) && !imageFailed;
  const isImageLoaded = shouldRenderImg && loadedImgSrc === imgSrc;
  const isLoading = isWaitingForPublicFetch || (shouldRenderImg && !isImageLoaded);
  const sizeClass = SIZE_CLASSES[size] || SIZE_CLASSES.lg;
  const displayName = (name || 'Company').trim() || 'Company';

  return (
    <div
      className={`relative inline-flex items-center justify-center shrink-0 overflow-hidden select-none ${
        isImageLoaded
          ? 'bg-white border border-slate-200 shadow-xs'
          : 'bg-gradient-to-br from-slate-800 to-teal-700 text-white font-bold border border-slate-700/20 shadow-xs'
      } ${sizeClass} ${className}`}
    >
      {!isImageLoaded && (
        <span
          aria-hidden={isLoading ? 'true' : undefined}
          aria-label={isLoading ? undefined : alt || `${displayName} initials`}
        >
          {getInitials(displayName)}
        </span>
      )}
      {shouldRenderImg && (
        <img
          src={imgSrc}
          alt={alt || `${displayName} logo`}
          referrerPolicy="no-referrer"
          loading="lazy"
          decoding="async"
          onLoad={() => setLoadedImgSrc(imgSrc)}
          onError={() => setFailedImgSrc(imgSrc)}
          className={
            isImageLoaded
              ? 'h-full w-full object-contain'
              : 'absolute inset-0 h-full w-full object-contain opacity-0 pointer-events-none'
          }
        />
      )}
    </div>
  );
}
