/**
 * Pure helper to merge an avatar upload or removal response into a user/profile object
 * without persisting signed URLs to browser storage.
 *
 * @template T
 * @param {T | null | undefined} prevProfile
 * @param {{ hasAvatar?: boolean, avatarUrl?: string | null, avatar_url?: string | null, updatedAt?: string | null } | null | undefined} avatarData
 * @returns {T | null | undefined}
 */
export function applyAvatarUpdateToProfile(prevProfile, avatarData) {
  if (!prevProfile) return prevProfile;

  const nextUrl = avatarData?.avatarUrl ?? avatarData?.avatar_url ?? null;
  const hasAvatar = Boolean(avatarData && (avatarData.hasAvatar ?? nextUrl));

  if (!hasAvatar || !nextUrl) {
    return {
      ...prevProfile,
      avatarUrl: null,
      avatar_url: null,
      hasAvatar: false,
      avatarUpdatedAt: null,
    };
  }

  return {
    ...prevProfile,
    avatarUrl: nextUrl,
    avatar_url: nextUrl,
    hasAvatar: true,
    avatarUpdatedAt: avatarData?.updatedAt ?? prevProfile.avatarUpdatedAt ?? null,
  };
}
