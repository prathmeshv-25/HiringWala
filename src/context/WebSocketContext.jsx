import { createContext, useContext, useEffect, useRef, useState, useCallback } from 'react';
import { useAuth } from './AuthContext';
import { apiFetch } from '../config/api';
import { getWsUrl } from '../utils/websocketUrl';
import { createWebSocketTicketConnector } from '../utils/websocketClient';

export { getWsUrl };

const WebSocketContext = createContext(null);

export function WebSocketProvider({ children }) {
  const { isAuthenticated } = useAuth();
  const [isConnected, setIsConnected] = useState(false);
  const [unreadCount, setUnreadCount] = useState(0);
  const [lastEvent, setLastEvent] = useState(null);
  const [notifications, setNotifications] = useState([]);

  const connectorRef = useRef(null);
  const isAuthenticatedRef = useRef(isAuthenticated);
  const lastSyncTimestampRef = useRef(null);
  const subscribersRef = useRef(new Map());
  const seenNotificationIdsRef = useRef(new Set());

  // Fetch initial notifications and unread count via REST
  const refreshNotificationsFromApi = useCallback(async () => {
    if (!isAuthenticated) return;
    try {
      const res = await apiFetch('/api/notifications?limit=30');
      if (res && res.success && Array.isArray(res.data)) {
        res.data.forEach((n) => {
          if (n?.id) seenNotificationIdsRef.current.add(n.id);
        });
        setNotifications(res.data);
        if (typeof res.unread_count === 'number') {
          setUnreadCount(res.unread_count);
        }
      }
    } catch {
      // Non-blocking
    }
  }, [isAuthenticated]);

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
          setNotifications((prev) => {
            const existingIds = new Set(prev.map((n) => n.id));
            const fresh = res.data.filter((n) => !existingIds.has(n.id));
            return [...fresh, ...prev];
          });
          if (typeof res.unread_count === 'number') {
            setUnreadCount(res.unread_count);
          }
        }
      } catch {
        // Non-blocking
      }
    }
  }, []);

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

  // Mark a single notification as read
  const markAsRead = useCallback(async (notifId) => {
    // Optimistic local update
    setNotifications((prev) =>
      prev.map((n) => (n.id === notifId ? { ...n, is_read: true, read: true } : n))
    );
    setUnreadCount((c) => Math.max(0, c - 1));

    // Try over WS first cleanly
    connectorRef.current?.sendJson({
      type: 'mark_read',
      notification_id: notifId,
    });

    // Persist via REST
    try {
      await apiFetch(`/api/notifications/${notifId}/read`, { method: 'PATCH' });
    } catch {
      // Non-blocking
    }
  }, []);

  // Mark all notifications as read
  const markAllAsRead = useCallback(async () => {
    setNotifications((prev) =>
      prev.map((n) => ({ ...n, is_read: true, read: true }))
    );
    setUnreadCount(0);

    try {
      await apiFetch('/api/notifications/read-all', { method: 'PATCH' });
    } catch {
      // Non-blocking
    }
  }, []);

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
          setUnreadCount(data.unread_notifications_count);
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
        setNotifications((prev) => {
          if (notifId && prev.some((n) => n.id === notifId)) return prev;
          return [data, ...prev];
        });
        setUnreadCount((c) => c + 1);
        dispatchToSubscribers('new_notification', data);
      }

      // In-socket unread notifications response
      else if (type === 'unread_notifications') {
        if (Array.isArray(data)) {
          data.forEach((n) => {
            if (n?.id) seenNotificationIdsRef.current.add(n.id);
          });
          setNotifications(data);
          setUnreadCount(packet.count ?? data.length);
        }
      }

      // Missed events after reconnect
      else if (type === 'missed_events_refresh') {
        if (Array.isArray(data)) {
          let newUnreadAdded = 0;
          data.forEach((n) => {
            if (n?.id && !seenNotificationIdsRef.current.has(n.id)) {
              seenNotificationIdsRef.current.add(n.id);
              if (!n.is_read) {
                newUnreadAdded += 1;
              }
            }
          });
          setNotifications((prev) => {
            const existingIds = new Set(prev.map((n) => n.id));
            const fresh = data.filter((n) => !existingIds.has(n.id));
            return [...fresh, ...prev];
          });
          if (newUnreadAdded > 0) {
            setUnreadCount((c) => c + newUnreadAdded);
          }
        }
      }

      // Notification read ack
      else if (type === 'notification_marked_read') {
        const notifId = packet.notification_id;
        setNotifications((prev) =>
          prev.map((n) => (n.id === notifId ? { ...n, is_read: true, read: true } : n))
        );
      }

      // Dispatch any general workflow events (application_created, application_status_updated, interview_scheduled, etc.)
      dispatchToSubscribers(type, data);

      if (type === 'application_created') {
        refreshNotificationsFromApi();
      }
    } catch (parseErr) {
      console.warn('Failed to parse incoming WebSocket message:', parseErr);
    }
  }, [dispatchToSubscribers, refreshNotificationsFromApi]);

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
      setIsConnected(false);
      setNotifications([]);
      setUnreadCount(0);
    }

    return () => {
      connector.disconnect();
    };
  }, [isAuthenticated, getConnector, refreshNotificationsFromApi]);

  const value = {
    isConnected,
    unreadCount,
    lastEvent,
    notifications,
    subscribe,
    markAsRead,
    markAllAsRead,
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
