/**
 * Secure ticket-based WebSocket connection manager.
 * Obtains a short-lived, single-use ticket via POST /api/ws/ticket before opening
 * the WebSocket connection, ensuring raw JWTs are never sent over WebSocket URLs or frames.
 */

export const WS_READY_STATE = {
  CONNECTING: 0,
  OPEN: 1,
  CLOSING: 2,
  CLOSED: 3,
};

const DEFAULT_INITIAL_BACKOFF_MS = 1000;
const DEFAULT_MAX_BACKOFF_MS = 10000;
const DEFAULT_HEARTBEAT_INTERVAL_MS = 25000;
const DEFAULT_MAX_POLICY_RETRIES = 1;
const DEFAULT_MAX_RECONNECT_ATTEMPTS = 10;

/**
 * Extracts a validated WebSocket connection ticket string from POST /api/ws/ticket output.
 *
 * @param {object|null|undefined} ticketResponse
 * @returns {string|null}
 */
export function extractWsTicket(ticketResponse) {
  const raw = ticketResponse?.ticket ?? ticketResponse?.data?.ticket;
  if (typeof raw !== 'string') {
    return null;
  }
  const trimmed = raw.trim();
  return trimmed.length > 0 ? trimmed : null;
}

/**
 * Appends a single-use connection ticket to the base WebSocket URL.
 * Throws if either the base URL or ticket is invalid.
 *
 * @param {string} baseUrl
 * @param {string} ticket
 * @returns {string}
 */
export function buildTicketWsUrl(baseUrl, ticket) {
  if (!baseUrl || typeof baseUrl !== 'string') {
    throw new Error('Invalid WebSocket base URL.');
  }
  if (!ticket || typeof ticket !== 'string' || !ticket.trim()) {
    throw new Error('Missing WebSocket connection ticket.');
  }
  const separator = baseUrl.includes('?') ? '&' : '?';
  return `${baseUrl}${separator}ticket=${encodeURIComponent(ticket.trim())}`;
}

/**
 * Creates a controller managing ticket-authenticated WebSocket lifecycles,
 * single-flight deduplication, heartbeats, and bounded exponential-backoff reconnects.
 *
 * @param {object} options
 */
export function createWebSocketTicketConnector({
  fetchTicket,
  getBaseUrl,
  createSocket = (url) => new WebSocket(url),
  shouldConnect = () => true,
  onOpen,
  onMessage,
  onClose,
  onError,
  onTicketError,
  onAuthFailure,
  onPolicyHalt,
  onReconnectExhausted,
  initialBackoffMs = DEFAULT_INITIAL_BACKOFF_MS,
  maxBackoffMs = DEFAULT_MAX_BACKOFF_MS,
  heartbeatIntervalMs = DEFAULT_HEARTBEAT_INTERVAL_MS,
  maxPolicyRetries = DEFAULT_MAX_POLICY_RETRIES,
  maxReconnectAttempts = DEFAULT_MAX_RECONNECT_ATTEMPTS,
  setTimer = setTimeout,
  clearTimer = clearTimeout,
  setHeartbeat = setInterval,
  clearHeartbeat = clearInterval,
}) {
  let generation = 0;
  let currentWs = null;
  let inFlightAttempt = null;
  let reconnectTimer = null;
  let pingInterval = null;
  let backoffDelay = initialBackoffMs;
  let policyViolationCount = 0;
  let reconnectAttempts = 0;

  const stopHeartbeat = () => {
    if (pingInterval !== null) {
      clearHeartbeat(pingInterval);
      pingInterval = null;
    }
  };

  const stopReconnectTimer = () => {
    if (reconnectTimer !== null) {
      clearTimer(reconnectTimer);
      reconnectTimer = null;
    }
  };

  const scheduleReconnect = (attemptGeneration) => {
    if (attemptGeneration !== generation || !shouldConnect()) {
      return;
    }
    if (reconnectAttempts >= maxReconnectAttempts) {
      onReconnectExhausted?.();
      return;
    }
    stopReconnectTimer();
    reconnectAttempts += 1;
    const delay = backoffDelay;
    backoffDelay = Math.min(Math.round(delay * 1.5), maxBackoffMs);
    reconnectTimer = setTimer(() => {
      reconnectTimer = null;
      if (attemptGeneration !== generation || !shouldConnect()) {
        return;
      }
      connect();
    }, delay);
  };

  const connect = () => {
    if (!shouldConnect()) {
      return Promise.resolve(false);
    }

    // Prevent duplicate simultaneous connection attempts while a ticket fetch or handshake is in flight
    if (inFlightAttempt) {
      return inFlightAttempt.promise;
    }

    if (
      currentWs &&
      (currentWs.readyState === WS_READY_STATE.OPEN ||
        currentWs.readyState === WS_READY_STATE.CONNECTING)
    ) {
      return Promise.resolve(false);
    }

    stopReconnectTimer();
    const attemptGeneration = generation;
    const attempt = { id: attemptGeneration, promise: null, settled: false };
    inFlightAttempt = attempt;

    const clearInFlight = () => {
      attempt.settled = true;
      if (inFlightAttempt === attempt) {
        inFlightAttempt = null;
      }
    };

    const promise = (async () => {
      let ticket = null;
      try {
        const ticketRes = await fetchTicket();
        clearInFlight();
        if (attemptGeneration !== generation || !shouldConnect()) {
          return false;
        }
        ticket = extractWsTicket(ticketRes);
        if (!ticket) {
          throw new Error('WebSocket ticket endpoint returned no valid ticket.');
        }
      } catch (err) {
        clearInFlight();
        if (attemptGeneration !== generation || !shouldConnect()) {
          return false;
        }
        const statusCode = err?.status ?? err?.response?.status;
        if (statusCode === 401 || statusCode === 403) {
          onAuthFailure?.(err);
          return false;
        }
        onTicketError?.(err);
        scheduleReconnect(attemptGeneration);
        return false;
      }

      if (attemptGeneration !== generation || !shouldConnect()) {
        return false;
      }

      try {
        const wsUrl = buildTicketWsUrl(getBaseUrl(), ticket);
        const ws = createSocket(wsUrl);
        currentWs = ws;

        ws.onopen = () => {
          if (attemptGeneration !== generation || !shouldConnect()) {
            try {
              ws.close();
            } catch {
              // Ignore close errors on stale socket
            }
            return;
          }

          backoffDelay = initialBackoffMs;
          policyViolationCount = 0;
          reconnectAttempts = 0;

          stopHeartbeat();
          pingInterval = setHeartbeat(() => {
            if (ws.readyState === WS_READY_STATE.OPEN) {
              try {
                ws.send(JSON.stringify({ type: 'ping' }));
              } catch {
                // Ignore send errors on closing socket
              }
            }
          }, heartbeatIntervalMs);

          onOpen?.(ws);
        };

        ws.onmessage = (event) => {
          if (attemptGeneration !== generation) {
            return;
          }
          onMessage?.(event);
        };

        ws.onclose = (event) => {
          if (currentWs === ws) {
            currentWs = null;
          }
          if (attemptGeneration !== generation) {
            return;
          }

          stopHeartbeat();
          onClose?.(event);

          if (!shouldConnect()) {
            return;
          }

          if (event?.code === 1008) {
            // Allow bounded recovery if a short-lived ticket expired in transit; halt on persistent policy errors
            if (policyViolationCount < maxPolicyRetries) {
              policyViolationCount += 1;
              scheduleReconnect(attemptGeneration);
            } else {
              onPolicyHalt?.(event);
            }
            return;
          }

          scheduleReconnect(attemptGeneration);
        };

        ws.onerror = (err) => {
          if (attemptGeneration !== generation) {
            return;
          }
          onError?.(err);
        };

        return true;
      } catch (err) {
        if (attemptGeneration === generation) {
          onError?.(err);
          scheduleReconnect(attemptGeneration);
        }
        return false;
      }
    })();

    if (!attempt.settled && inFlightAttempt === attempt) {
      attempt.promise = promise;
    }
    return promise;
  };

  const disconnect = ({ resetBackoff = true } = {}) => {
    generation += 1;
    inFlightAttempt = null;
    stopReconnectTimer();
    stopHeartbeat();
    if (resetBackoff) {
      backoffDelay = initialBackoffMs;
      policyViolationCount = 0;
      reconnectAttempts = 0;
    }

    const wsToClose = currentWs;
    currentWs = null;
    if (wsToClose) {
      wsToClose.onopen = null;
      wsToClose.onmessage = null;
      wsToClose.onclose = null;
      wsToClose.onerror = null;
      try {
        wsToClose.close();
      } catch {
        // Ignore close failures during cleanup
      }
    }
  };

  const reconnect = () => {
    backoffDelay = initialBackoffMs;
    policyViolationCount = 0;
    reconnectAttempts = 0;
    stopReconnectTimer();
    return connect();
  };

  const sendJson = (payload) => {
    if (currentWs && currentWs.readyState === WS_READY_STATE.OPEN) {
      try {
        currentWs.send(JSON.stringify(payload));
        return true;
      } catch {
        return false;
      }
    }
    return false;
  };

  return {
    connect,
    reconnect,
    disconnect,
    sendJson,
    getSocket: () => currentWs,
    isConnecting: () => inFlightAttempt !== null,
  };
}
