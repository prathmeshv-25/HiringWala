import { useEffect, useRef, useState } from 'react';
import { getInitials } from '../../utils/helpers';
import {
  fetchProtectedImageUrl,
  isProtectedApiImageUrl,
  refreshSignedAvatarUrl,
} from '../../config/api';

function isRemoteHttpUrl(url) {
  return typeof url === 'string' && /^https?:\/\//i.test(url.trim());
}

function AvatarContent({
  src,
  refreshEndpoint,
  name = '',
  size = 'md',
  status,
  className = '',
}) {
  const [renewedSrc, setRenewedSrc] = useState(null);
  const [renewalAttempted, setRenewalAttempted] = useState(false);
  const [fetchedBlob, setFetchedBlob] = useState({ src: null, url: null });
  const [failedSrc, setFailedSrc] = useState(null);

  const renewControllerRef = useRef(null);
  const renewalStartedRef = useRef(false);
  const isMountedRef = useRef(true);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
      if (renewControllerRef.current) {
        renewControllerRef.current.abort();
        renewControllerRef.current = null;
      }
    };
  }, []);

  const effectiveSrc = renewedSrc || src;
  const isProtected = isProtectedApiImageUrl(effectiveSrc);

  useEffect(() => {
    if (!effectiveSrc || !isProtected) {
      return undefined;
    }

    let isActive = true;
    let createdObjectUrl = null;
    const controller = new AbortController();

    fetchProtectedImageUrl(effectiveSrc, { signal: controller.signal })
      .then((objectUrl) => {
        if (!isActive || controller.signal.aborted) {
          URL.revokeObjectURL(objectUrl);
          return;
        }
        createdObjectUrl = objectUrl;
        setFetchedBlob({ src: effectiveSrc, url: objectUrl });
      })
      .catch((err) => {
        if (err?.name === 'AbortError' || !isActive) return;
        setFailedSrc(effectiveSrc);
      });

    return () => {
      isActive = false;
      controller.abort();
      if (createdObjectUrl) {
        URL.revokeObjectURL(createdObjectUrl);
      }
    };
  }, [effectiveSrc, isProtected]);

  const handleImageError = () => {
    const canRenewSignedUrl =
      Boolean(refreshEndpoint) &&
      !renewalAttempted &&
      !renewalStartedRef.current &&
      !isProtected &&
      isRemoteHttpUrl(effectiveSrc);

    if (!canRenewSignedUrl) {
      setFailedSrc(effectiveSrc);
      return;
    }

    renewalStartedRef.current = true;
    setRenewalAttempted(true);
    if (renewControllerRef.current) {
      renewControllerRef.current.abort();
    }
    const controller = new AbortController();
    renewControllerRef.current = controller;

    refreshSignedAvatarUrl(refreshEndpoint, { signal: controller.signal })
      .then((freshUrl) => {
        if (!isMountedRef.current || controller.signal.aborted) return;
        if (!freshUrl || freshUrl === effectiveSrc) {
          setFailedSrc(effectiveSrc);
          return;
        }
        setRenewedSrc(freshUrl);
      })
      .catch((err) => {
        if (err?.name === 'AbortError' || !isMountedRef.current) return;
        setFailedSrc(effectiveSrc);
      });
  };

  const resolvedSrc = !effectiveSrc
    ? null
    : isProtected
      ? (fetchedBlob.src === effectiveSrc ? fetchedBlob.url : null)
      : effectiveSrc;
  const imageFailed = Boolean(effectiveSrc) && failedSrc === effectiveSrc;

  const sizes = {
    xs: 'h-6 w-6 text-[10px]',
    sm: 'h-8 w-8 text-xs',
    md: 'h-10 w-10 text-sm',
    lg: 'h-12 w-12 text-base',
    xl: 'h-16 w-16 text-xl',
    '2xl': 'h-20 w-20 text-2xl'
  };

  const statusSizes = {
    xs: 'h-1.5 w-1.5',
    sm: 'h-2 w-2',
    md: 'h-2.5 w-2.5',
    lg: 'h-3 w-3',
    xl: 'h-4 w-4',
    '2xl': 'h-5 w-5'
  };

  const statusColors = {
    online: 'bg-emerald-500',
    offline: 'bg-slate-400',
    busy: 'bg-red-500',
    away: 'bg-amber-500'
  };

  const showImage = Boolean(resolvedSrc) && !imageFailed;

  return (
    <div className={`relative inline-block rounded-full ${className}`}>
      {showImage ? (
        <img
          src={resolvedSrc}
          alt={name || 'Profile photo'}
          referrerPolicy="no-referrer"
          onError={handleImageError}
          className={`${sizes[size]} rounded-full object-cover ring-2 ring-white shadow-xs`}
        />
      ) : (
        <div className={`${sizes[size]} rounded-full bg-gradient-to-br from-primary-500 to-indigo-600 text-white font-semibold flex items-center justify-center ring-2 ring-white shadow-xs select-none`}>
          {getInitials(name || 'User')}
        </div>
      )}
      {status && (
        <span
          className={`absolute bottom-0 right-0 rounded-full ring-2 ring-white ${statusColors[status]} ${statusSizes[size]}`}
        />
      )}
    </div>
  );
}

export default function Avatar({
  src,
  refreshEndpoint,
  name = '',
  size = 'md',
  status,
  className = '',
}) {
  return (
    <AvatarContent
      key={`${src || '__empty__'}::${refreshEndpoint || ''}`}
      src={src}
      refreshEndpoint={refreshEndpoint}
      name={name}
      size={size}
      status={status}
      className={className}
    />
  );
}
