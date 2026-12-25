/**
 * Deterministic notification state-orchestration helpers used by WebSocketContext.
 *
 * Avoids relying on synchronous side-effects inside React state updater callbacks (which
 * React 19 batches asynchronously), keeps refs synchronized across immediate actions, and
 * rolls back failed API mutations without hiding actionable errors.
 */

export function isNotificationUnread(notif) {
  if (!notif || typeof notif !== 'object') return false;
  return !notif.is_read && !notif.read && !notif.isRead;
}

export async function performMarkNotificationRead({
  notifId,
  notificationsRef,
  unreadCountRef,
  serverSyncSeqRef,
  inFlightMap,
  setNotifications,
  setUnreadCount,
  setNotificationsError,
  persistMarkRead,
  sendWsMarkRead,
  refreshNotifications,
}) {
  if (!notifId) {
    return { updated: false, reason: 'missing_id' };
  }

  const existingPromise = inFlightMap.get(notifId);
  if (existingPromise) {
    return existingPromise;
  }

  const currentList = Array.isArray(notificationsRef?.current) ? notificationsRef.current : [];
  const target = currentList.find((n) => n?.id === notifId);
  if (!target || !isNotificationUnread(target)) {
    return { updated: false, reason: target ? 'already_read' : 'not_found' };
  }

  const prevFlags = {
    is_read: Boolean(target.is_read),
    read: Boolean(target.read),
    isRead: Boolean(target.isRead),
  };

  const applyReadList = (list) =>
    (Array.isArray(list) ? list : []).map((n) =>
      n?.id === notifId ? { ...n, is_read: true, read: true, isRead: true } : n
    );

  const nextList = applyReadList(notificationsRef.current);
  notificationsRef.current = nextList;
  setNotifications(nextList);
  setNotificationsError?.('');

  const hadPositiveUnread = Number(unreadCountRef?.current || 0) > 0;
  const nextUnread = Math.max(0, Number(unreadCountRef?.current || 0) - 1);
  if (unreadCountRef) {
    unreadCountRef.current = nextUnread;
  }
  setUnreadCount(nextUnread);

  const startSyncSeq = serverSyncSeqRef?.current || 0;

  const promise = (async () => {
    try {
      const response = await persistMarkRead(notifId);
      sendWsMarkRead?.(notifId);
      if (typeof response?.unread_count === 'number') {
        const nextCount = Math.max(0, response.unread_count);
        if (unreadCountRef) unreadCountRef.current = nextCount;
        if (serverSyncSeqRef) serverSyncSeqRef.current += 1;
        setUnreadCount(nextCount);
      }
      return { updated: true, status: 'read', response };
    } catch (err) {
      const rolledList = (Array.isArray(notificationsRef.current) ? notificationsRef.current : []).map((n) =>
        n?.id === notifId ? { ...n, ...prevFlags } : n
      );
      notificationsRef.current = rolledList;
      setNotifications(rolledList);

      // Only restore local -1 delta if no newer authoritative server count arrived while in flight
      if (hadPositiveUnread && (!serverSyncSeqRef || serverSyncSeqRef.current === startSyncSeq)) {
        const restoredUnread = Math.max(0, Number(unreadCountRef?.current || 0) + 1);
        if (unreadCountRef) {
          unreadCountRef.current = restoredUnread;
        }
        setUnreadCount(restoredUnread);
      }

      setNotificationsError?.(err?.message || 'Unable to mark notification as read.');
      try {
        await refreshNotifications?.({ preserveError: true });
      } catch {
        // Local state already rolled back safely above
      }
      return { updated: false, status: 'error', error: err };
    } finally {
      inFlightMap.delete(notifId);
    }
  })();

  inFlightMap.set(notifId, promise);
  return promise;
}

export async function performDeleteNotification({
  notifId,
  notificationsRef,
  unreadCountRef,
  notificationsTotalRef,
  serverSyncSeqRef,
  inFlightDeleteMap,
  setNotifications,
  setUnreadCount,
  setNotificationsTotal,
  setNotificationsError,
  persistDelete,
  refreshNotifications,
}) {
  if (!notifId) {
    return { deleted: false, reason: 'missing_id' };
  }

  const existingPromise = inFlightDeleteMap.get(notifId);
  if (existingPromise) {
    return existingPromise;
  }

  const currentList = Array.isArray(notificationsRef?.current) ? notificationsRef.current : [];
  const targetIndex = currentList.findIndex((n) => n?.id === notifId);
  if (targetIndex < 0) {
    return { deleted: false, reason: 'not_found' };
  }

  const target = currentList[targetIndex];
  const wasUnread = isNotificationUnread(target);
  const hadPositiveUnread = Number(unreadCountRef?.current || 0) > 0;
  const hadPositiveTotal = Number(notificationsTotalRef?.current || 0) > 0;

  const nextList = currentList.filter((n) => n?.id !== notifId);
  notificationsRef.current = nextList;
  setNotifications(nextList);
  setNotificationsError?.('');

  if (wasUnread) {
    const nextUnread = Math.max(0, Number(unreadCountRef?.current || 0) - 1);
    if (unreadCountRef) {
      unreadCountRef.current = nextUnread;
    }
    setUnreadCount(nextUnread);
  }

  const nextTotal = Math.max(0, Number(notificationsTotalRef?.current || 0) - 1);
  if (notificationsTotalRef) {
    notificationsTotalRef.current = nextTotal;
  }
  setNotificationsTotal?.(nextTotal);

  const startSyncSeq = serverSyncSeqRef?.current || 0;

  const promise = (async () => {
    try {
      const response = await persistDelete(notifId);
      if (typeof response?.unread_count === 'number') {
        const nextCount = Math.max(0, response.unread_count);
        if (unreadCountRef) unreadCountRef.current = nextCount;
        if (serverSyncSeqRef) serverSyncSeqRef.current += 1;
        setUnreadCount(nextCount);
      }
      return { deleted: true, status: 'deleted', response };
    } catch (err) {
      const items = Array.isArray(notificationsRef.current) ? [...notificationsRef.current] : [];
      if (!items.some((n) => n?.id === notifId)) {
        const insertAt = Math.min(targetIndex, items.length);
        items.splice(insertAt, 0, target);
      }
      notificationsRef.current = items;
      setNotifications(items);

      if (wasUnread && hadPositiveUnread && (!serverSyncSeqRef || serverSyncSeqRef.current === startSyncSeq)) {
        const restoredUnread = Math.max(0, Number(unreadCountRef?.current || 0) + 1);
        if (unreadCountRef) {
          unreadCountRef.current = restoredUnread;
        }
        setUnreadCount(restoredUnread);
      }

      if (hadPositiveTotal) {
        const restoredTotal = Math.max(0, Number(notificationsTotalRef?.current || 0) + 1);
        if (notificationsTotalRef) {
          notificationsTotalRef.current = restoredTotal;
        }
        setNotificationsTotal?.(restoredTotal);
      }

      setNotificationsError?.(err?.message || 'Unable to delete notification.');
      try {
        await refreshNotifications?.({ preserveError: true });
      } catch {
        // Local rollback preserved above
      }
      return { deleted: false, status: 'error', error: err };
    } finally {
      inFlightDeleteMap.delete(notifId);
    }
  })();

  inFlightDeleteMap.set(notifId, promise);
  return promise;
}

export async function performMarkAllNotificationsRead({
  notificationsRef,
  unreadCountRef,
  serverSyncSeqRef,
  setNotifications,
  setUnreadCount,
  setNotificationsError,
  persistMarkAll,
  refreshNotifications,
}) {
  const currentList = Array.isArray(notificationsRef?.current) ? notificationsRef.current : [];
  const prevReadStates = new Map(
    currentList.map((n) => [
      n?.id,
      {
        is_read: Boolean(n?.is_read),
        read: Boolean(n?.read),
        isRead: Boolean(n?.isRead),
      },
    ])
  );
  const prevUnread = Math.max(0, Number(unreadCountRef?.current || 0));

  const nextList = currentList.map((n) => ({
    ...n,
    is_read: true,
    read: true,
    isRead: true,
  }));

  notificationsRef.current = nextList;
  setNotifications(nextList);
  setNotificationsError?.('');

  if (unreadCountRef) {
    unreadCountRef.current = 0;
  }
  const markAllSeq = (serverSyncSeqRef?.current || 0) + 1;
  if (serverSyncSeqRef) {
    serverSyncSeqRef.current = markAllSeq;
  }
  setUnreadCount(0);

  try {
    const response = await persistMarkAll();
    return { updated: true, status: 'read_all', response };
  } catch (err) {
    const rolledList = (Array.isArray(notificationsRef.current) ? notificationsRef.current : []).map((n) => {
      const prev = prevReadStates.get(n?.id);
      return prev ? { ...n, ...prev } : n;
    });
    notificationsRef.current = rolledList;
    setNotifications(rolledList);

    if (!serverSyncSeqRef || serverSyncSeqRef.current === markAllSeq) {
      if (unreadCountRef) {
        unreadCountRef.current = prevUnread;
      }
      setUnreadCount(prevUnread);
    }
    setNotificationsError?.(err?.message || 'Unable to mark all notifications as read.');
    try {
      await refreshNotifications?.({ preserveError: true });
    } catch {
      // Local rollback preserved above
    }
    return { updated: false, status: 'error', error: err };
  }
}
