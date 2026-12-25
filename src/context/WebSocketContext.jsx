import { createContext, useContext, useEffect, useRef, useState, useCallback } from 'react';
import { useAuth } from './AuthContext';
import { apiFetch } from '../config/api';
import { getWsUrl } from '../utils/websocketUrl';
import { createWebSocketTicketConnector } from '../utils/websocketClient';
import {
  isNotificationUnread,
  performDeleteNotification,
  performMarkAllNotificationsRead,
  performMarkNotificationRead,
} from '../utils/notificationReadState';

export { getWsUrl };

const WebSocketContext = createContext(null);

export function WebSocketProvider({ children }) {
  const { isAuthenticated } = useAuth();
  const [isConnected, setIsConnected] = useState(false);
  const [unreadCount, setUnreadCount] = useState(0);
  const [lastEvent, setLastEvent] = useState(null);
  const [notifications, setNotifications] = useState([]);
  const [notificationsTotal, setNotificationsTotal] = useState(0);
  const [notificationsLoading, setNotificationsLoading] = useState(false);
  const [notificationsError, setNotificationsError] = useState('');

  const connectorRef = useRef(null);
  const isAuthenticatedRef = useRef(isAuthenticated);
  const lastSyncTimestampRef = useRef(null);
  const subscribersRef = useRef(new Map());
  const seenNotificationIdsRef = useRef(new Set());
  const notificationsRef = useRef([]);
  const unreadCountRef = useRef(0);
  const notificationsTotalRef = useRef(0);
  const serverSyncSeqRef = useRef(0);
  const markingReadInFlightRef = useRef(new Map());
  const deletingInFlightRef = useRef(new Map());

  useEffect(() => {
    notificationsRef.current = notifications;
  }, [notifications]);

  useEffect(() => {
    unreadCountRef.current = unreadCount;
  }, [unreadCount]);

  useEffect(() => {
    notificationsTotalRef.current = notificationsTotal;
  }, [notificationsTotal]);

  const applyNotificationsState = useCallback((updater) => {
    const next = typeof updater === 'function' ? updater(notificationsRef.current) : updater;
    const normalized = Array.isArray(next) ? next : [];
    notificationsRef.current = normalized;
    setNotifications(normalized);
    return normalized;
  }, []);

  const applyUnreadCountState = useCallback((updater, { bumpServerSeq = false } = {}) => {
    const rawNext = typeof updater === 'function' ? updater(unreadCountRef.current) : updater;
    const next = Math.max(0, Number(rawNext || 0));
    unreadCountRef.current = next;
    if (bumpServerSeq) {
      serverSyncSeqRef.current += 1;
    }
    setUnreadCount(next);
    return next;
  }, []);

  const applyNotificationsTotalState = useCallback((updater) => {
    const rawNext = typeof updater === 'function' ? updater(notificationsTotalRef.current) : updater;
    const next = Math.max(0, Number(rawNext || 0));
    notificationsTotalRef.current = next;
    setNotificationsTotal(next);
    return next;
  }, []);

  // Fetch initial notifications and unread count via REST
  const refreshNotificationsFromApi = useCallback(async ({ preserveError = false } = {}) => {
    if (!isAuthenticated) return;
    setNotificationsLoading(true);
    if (!preserveError) {
      setNotificationsError('');
    }
    try {
      const res = await apiFetch('/api/notifications?limit=30');
      if (res && res.success && Array.isArray(res.data)) {
        res.data.forEach((n) => {
          if (n?.id) seenNotificationIdsRef.current.add(n.id);
        });
        applyNotificationsState(res.data);
        if (typeof res.total_count === 'number') {
          applyNotificationsTotalState(res.total_count);
        } else {
          applyNotificationsTotalState(res.data.length);
        }
        if (typeof res.unread_count === 'number') {
          applyUnreadCountState(res.unread_count, { bumpServerSeq: true });
        }
      }
    } catch (err) {
      if (!preserveError) {
        setNotificationsError(err?.message || 'Unable to load notifications.');
      }
    } finally {
      setNotificationsLoading(false);
    }
  }, [applyNotificationsState, applyNotificationsTotalState, applyUnreadCountState, isAuthenticated]);

  const loadMoreNotifications = useCallback(async () => {
    if (!isAuthenticated) return;
    setNotificationsLoading(true);
    setNotificationsError('');
    try {
      const offset = notificationsRef.current.length;
      const res = await apiFetch(`/api/notifications?limit=30&offset=${offset}`);
      if (res && res.success && Array.isArray(res.data)) {
        res.data.forEach((n) => {
          if (n?.id) seenNotificationIdsRef.current.add(n.id);
        });
        applyNotificationsState((prev) => {
          const existing = new Set(prev.map((item) => item.id));
          return [...prev, ...res.data.filter((item) => !existing.has(item.id))];
        });
        if (typeof res.total_count === 'number') {
          applyNotificationsTotalState(res.total_count);
        }
      }
    } catch (err) {
      setNotificationsError(err?.message || 'Unable to load older notifications.');
    } finally {
      setNotificationsLoading(false);
    }
  }, [applyNotificationsState, applyNotificationsTotalState, isAuthenticated]);

  // Request missed events after reconnect
  const syncMissedEvents = useCallback(async () => {
    const since = lastSyncTimestampRef.current;
    const sentOverWs = connectorRef.current?.sendJson({
      type: 'refresh_missed_events',
      since: since || '',
    });
    if (!sentOverWs) {
      // Fallback to REST sync endpoint
      try {
        const query = since ? `?since=${encodeURIComponent(since)}` : '';
        const res = await apiFetch(`/api/notifications/sync${query}`);
        if (res && res.success && Array.isArray(res.data)) {
          res.data.forEach((n) => {
            if (n?.id) seenNotificationIdsRef.current.add(n.id);
          });
          applyNotificationsState((prev) => {
            const existingIds = new Set(prev.map((n) => n.id));
            const fresh = res.data.filter((n) => !existingIds.has(n.id));
            return [...fresh, ...prev];
          });
          if (typeof res.unread_count === 'number') {
            applyUnreadCountState(res.unread_count, { bumpServerSeq: true });
          }
        }
      } catch {
        // Non-blocking
      }
    }
  }, [applyNotificationsState, applyUnreadCountState]);

  // Subscribe to specific real-time event types
  const subscribe = useCallback((eventType, callback) => {
    if (!subscribersRef.current.has(eventType)) {
      subscribersRef.current.set(eventType, new Set());
    }
    subscribersRef.current.get(eventType).add(callback);

    return () => {
      const subs = subscribersRef.current.get(eventType);
      if (subs) {
        subs.delete(callback);
        if (subs.size === 0) {
          subscribersRef.current.delete(eventType);
        }
      }
    };
  }, []);

  // Dispatch event to local subscribers
  const dispatchToSubscribers = useCallback((eventType, data) => {
    const subs = subscribersRef.current.get(eventType);
    if (subs) {
      subs.forEach((cb) => {
        try {
          cb(data);
        } catch (err) {
          console.error(`Error in WebSocket subscriber for '${eventType}':`, err);
        }
      });
    }
  }, []);

  // Mark a single notification as read cleanly via synchronized state + REST + WS
  const markAsRead = useCallback(async (notifId) => {
    return performMarkNotificationRead({
      notifId,
      notificationsRef,
      unreadCountRef,
      serverSyncSeqRef,
      inFlightMap: markingReadInFlightRef.current,
      setNotifications: applyNotificationsState,
      setUnreadCount: applyUnreadCountState,
      setNotificationsError,
      persistMarkRead: (id) => apiFetch(`/api/notifications/${id}/read`, { method: 'PATCH' }),
      sendWsMarkRead: (id) =>
        connectorRef.current?.sendJson({
          type: 'mark_read',
          notification_id: id,
        }),
      refreshNotifications: refreshNotificationsFromApi,
    });
  }, [applyNotificationsState, applyUnreadCountState, refreshNotificationsFromApi]);

  // Mark all notifications as read cleanly with synchronous ref tracking & rollback
  const markAllAsRead = useCallback(async () => {
    return performMarkAllNotificationsRead({
      notificationsRef,
      unreadCountRef,
      serverSyncSeqRef,
      setNotifications: applyNotificationsState,
      setUnreadCount: applyUnreadCountState,
      setNotificationsError,
      persistMarkAll: () => apiFetch('/api/notifications/read-all', { method: 'PATCH' }),
      refreshNotifications: refreshNotificationsFromApi,
    });
  }, [applyNotificationsState, applyUnreadCountState, refreshNotificationsFromApi]);

  const clearReadNotifications = useCallback(async () => {
    setNotificationsError('');
    try {
      const res = await apiFetch('/api/notifications/clear-read', { method: 'DELETE' });
      applyNotificationsState((prev) =>
        prev.filter((n) => isNotificationUnread(n))
      );
      if (typeof res?.deleted_count === 'number') {
        applyNotificationsTotalState((t) => Math.max(0, t - res.deleted_count));
      }
    } catch (err) {
      setNotificationsError(err?.message || 'Unable to clear read notifications.');
    }
  }, [applyNotificationsState, applyNotificationsTotalState]);

  const deleteNotification = useCallback(async (notifId) => {
    return performDeleteNotification({
      notifId,
      notificationsRef,
      unreadCountRef,
      notificationsTotalRef,
      serverSyncSeqRef,
      inFlightDeleteMap: deletingInFlightRef.current,
      setNotifications: applyNotificationsState,
      setUnreadCount: applyUnreadCountState,
      setNotificationsTotal: applyNotificationsTotalState,
      setNotificationsError,
      persistDelete: (id) => apiFetch(`/api/notifications/${id}`, { method: 'DELETE' }),
      refreshNotifications: refreshNotificationsFromApi,
    });
  }, [applyNotificationsState, applyNotificationsTotalState, applyUnreadCountState, refreshNotificationsFromApi]);

  const handleIncomingMessage = useCallback((event) => {
    try {
      const packet = JSON.parse(event.data);
      const type = packet.type;
      const data = packet.data;

      setLastEvent(packet);
      lastSyncTimestampRef.current = packet.timestamp || new Date().toISOString();

      // Connection handshake ack
      if (type === 'connection_established') {
        if (data && typeof data.unread_notifications_count === 'number') {
          applyUnreadCountState(data.unread_notifications_count, { bumpServerSeq: true });
        }
      }

      // New in-app notification arrived in real-time
      else if (type === 'new_notification') {
        const notifId = data?.id;
        if (notifId && seenNotificationIdsRef.current.has(notifId)) {
          return;
        }
        if (notifId) {
          seenNotificationIdsRef.current.add(notifId);
        }
        const alreadyInList = notifId && notificationsRef.current.some((n) => n?.id === notifId);
        if (!alreadyInList && data) {
          applyNotificationsState((prev) => [data, ...prev]);
          applyNotificationsTotalState((t) => t + 1);
          if (isNotificationUnread(data)) {
            applyUnreadCountState((c) => c + 1);
          }
        }
        dispatchToSubscribers('new_notification', data);
      }

      // In-socket unread notifications response
      else if (type === 'unread_notifications') {
        if (Array.isArray(data)) {
          data.forEach((n) => {
            if (n?.id) seenNotificationIdsRef.current.add(n.id);
          });
          applyNotificationsState(data);
          applyUnreadCountState(packet.count ?? data.length, { bumpServerSeq: true });
        }
      }

      // Missed events after reconnect
      else if (type === 'missed_events_refresh') {
        if (Array.isArray(data)) {
          const existingIds = new Set(notificationsRef.current.map((n) => n?.id));
          const fresh = [];
          let newUnreadAdded = 0;
          data.forEach((n) => {
            if (n?.id) seenNotificationIdsRef.current.add(n.id);
            if (!n?.id || !existingIds.has(n.id)) {
              fresh.push(n);
              if (isNotificationUnread(n)) {
                newUnreadAdded += 1;
              }
            }
          });
          if (fresh.length > 0) {
            applyNotificationsState((prev) => [...fresh, ...prev]);
            applyNotificationsTotalState((t) => t + fresh.length);
          }
          if (newUnreadAdded > 0) {
            applyUnreadCountState((c) => c + newUnreadAdded);
          }
        }
      }

      // Notification read ack
      else if (type === 'notification_marked_read') {
        const notifId = packet.notification_id;
        applyNotificationsState((prev) =>
          prev.map((n) => (n.id === notifId ? { ...n, is_read: true, read: true, isRead: true } : n))
        );
      }

      // Dispatch any general workflow events (application_created, application_status_updated, interview_scheduled, etc.)
      dispatchToSubscribers(type, data);

      if (['application_created', 'application_status_updated', 'interview_scheduled', 'offer_issued'].includes(type)) {
        refreshNotificationsFromApi();
      }
    } catch (parseErr) {
      console.warn('Failed to parse incoming WebSocket message:', parseErr);
    }
  }, [applyNotificationsState, applyNotificationsTotalState, applyUnreadCountState, dispatchToSubscribers, refreshNotificationsFromApi]);

  const getConnector = useCallback(() => {
    if (!connectorRef.current) {
      connectorRef.current = createWebSocketTicketConnector({
        fetchTicket: () => apiFetch('/api/ws/ticket', { method: 'POST' }),
        getBaseUrl: () => getWsUrl(),
        shouldConnect: () => isAuthenticatedRef.current,
        onOpen: () => {
          setIsConnected(true);
          if (lastSyncTimestampRef.current) {
            syncMissedEvents();
          }
        },
        onMessage: (event) => {
          handleIncomingMessage(event);
        },
        onClose: () => {
          setIsConnected(false);
        },
        onError: (err) => {
          console.warn('WebSocket connection error:', err);
        },
        onTicketError: (err) => {
          console.warn('Failed to obtain WebSocket connection ticket:', err);
        },
        onAuthFailure: () => {
          setIsConnected(false);
        },
        onPolicyHalt: () => {
          console.warn('WebSocket authentication policy violation. Reconnection halted.');
        },
        onReconnectExhausted: () => {
          console.warn('WebSocket maximum reconnection attempts reached.');
        },
      });
    }
    return connectorRef.current;
  }, [handleIncomingMessage, syncMissedEvents]);

  // Connect to WebSocket using a fresh single-use ticket from POST /api/ws/ticket
  const connectWs = useCallback(() => {
    return getConnector().reconnect();
  }, [getConnector]);

  // Clean up all subscriber callbacks on provider unmount
  useEffect(() => {
    const subs = subscribersRef.current;
    return () => {
      subs.clear();
    };
  }, []);

  // Lifecycle: connect on login, disconnect on logout
  useEffect(() => {
    isAuthenticatedRef.current = isAuthenticated;
    const connector = getConnector();

    if (isAuthenticated) {
      refreshNotificationsFromApi();
      connector.connect();
    } else {
      connector.disconnect();
      seenNotificationIdsRef.current.clear();
      markingReadInFlightRef.current.clear();
      deletingInFlightRef.current.clear();
      serverSyncSeqRef.current = 0;
      setIsConnected(false);
      applyNotificationsState([]);
      applyUnreadCountState(0);
      applyNotificationsTotalState(0);
      setNotificationsError('');
    }

    return () => {
      connector.disconnect();
    };
  }, [isAuthenticated, getConnector, refreshNotificationsFromApi, applyNotificationsState, applyUnreadCountState, applyNotificationsTotalState]);

  const value = {
    isConnected,
    unreadCount,
    lastEvent,
    notifications,
    notificationsTotal,
    notificationsLoading,
    notificationsError,
    subscribe,
    markAsRead,
    markAllAsRead,
    clearReadNotifications,
    deleteNotification,
    loadMoreNotifications,
    refreshNotifications: refreshNotificationsFromApi,
    syncMissedEvents,
    reconnect: connectWs,
  };

  return (
    <WebSocketContext.Provider value={value}>
      {children}
    </WebSocketContext.Provider>
  );
}

export function useWebSocket() {
  const context = useContext(WebSocketContext);
  if (!context) {
    throw new Error('useWebSocket must be used within a WebSocketProvider');
  }
  return context;
}

export default WebSocketContext;
