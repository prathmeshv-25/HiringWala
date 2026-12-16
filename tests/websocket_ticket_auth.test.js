import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {
  WS_READY_STATE,
  buildTicketWsUrl,
  createWebSocketTicketConnector,
  extractWsTicket,
} from '../src/utils/websocketClient.js';

function createMockSocketFactory() {
  const sockets = [];
  const createSocket = (url) => {
    const ws = {
      url,
      readyState: WS_READY_STATE.CONNECTING,
      sentFrames: [],
      closedCount: 0,
      onopen: null,
      onmessage: null,
      onclose: null,
      onerror: null,
      send(data) {
        this.sentFrames.push(data);
      },
      close() {
        this.closedCount += 1;
        this.readyState = WS_READY_STATE.CLOSED;
      },
      triggerOpen() {
        this.readyState = WS_READY_STATE.OPEN;
        this.onopen?.();
      },
      triggerClose(code = 1006, reason = '') {
        this.readyState = WS_READY_STATE.CLOSED;
        this.onclose?.({ code, reason });
      },
    };
    sockets.push(ws);
    return ws;
  };
  return { createSocket, sockets };
}

test('buildTicketWsUrl and extractWsTicket construct clean ticket URLs and reject invalid inputs', () => {
  assert.equal(extractWsTicket({ success: true, ticket: '  wst_abc123  ' }), 'wst_abc123');
  assert.equal(extractWsTicket({ data: { ticket: 'wst_nested' } }), 'wst_nested');
  assert.equal(extractWsTicket({ success: true }), null);

  const url = buildTicketWsUrl('wss://app.example.com/api/ws', 'wst_one+two');
  assert.equal(url, 'wss://app.example.com/api/ws?ticket=wst_one%2Btwo');
  assert.ok(!url.includes('token='));

  assert.throws(() => buildTicketWsUrl('wss://app.example.com/api/ws', ''), /Missing WebSocket/);
  assert.throws(() => buildTicketWsUrl('', 'wst_abc'), /Invalid WebSocket base URL/);
});

test('connects using POST /api/ws/ticket and never sends raw JWTs over WebSocket URL or handshake frame', async () => {
  const { createSocket, sockets } = createMockSocketFactory();
  let ticketCalls = 0;
  let openState = false;
  let pingTick = null;

  const connector = createWebSocketTicketConnector({
    fetchTicket: async () => {
      ticketCalls += 1;
      return { success: true, ticket: 'wst_initial_ticket', expires_in: 30 };
    },
    getBaseUrl: () => 'ws://localhost:5000/api/ws',
    createSocket,
    onOpen: () => {
      openState = true;
    },
    onClose: () => {
      openState = false;
    },
    setHeartbeat: (fn) => {
      pingTick = fn;
      return 1;
    },
    clearHeartbeat: () => {
      pingTick = null;
    },
  });

  const started = await connector.connect();
  assert.equal(started, true);
  assert.equal(ticketCalls, 1);
  assert.equal(sockets.length, 1);
  assert.equal(sockets[0].url, 'ws://localhost:5000/api/ws?ticket=wst_initial_ticket');

  sockets[0].triggerOpen();
  assert.equal(openState, true);
  // Must NOT send any raw JWT auth frame on open
  assert.equal(sockets[0].sentFrames.length, 0);

  // Heartbeat ping still operates normally
  assert.ok(pingTick);
  pingTick();
  assert.deepEqual(sockets[0].sentFrames, [JSON.stringify({ type: 'ping' })]);

  connector.disconnect();
});

test('prevents duplicate simultaneous connection attempts while ticket request or socket handshake is in flight', async () => {
  const { createSocket, sockets } = createMockSocketFactory();
  let resolveTicket;
  let ticketCalls = 0;

  const connector = createWebSocketTicketConnector({
    fetchTicket: () => {
      ticketCalls += 1;
      return new Promise((resolve) => {
        resolveTicket = resolve;
      });
    },
    getBaseUrl: () => 'ws://localhost:5000/api/ws',
    createSocket,
    setHeartbeat: () => 1,
    clearHeartbeat: () => {},
  });

  const p1 = connector.connect();
  const p2 = connector.connect();
  const p3 = connector.connect();
  assert.equal(connector.isConnecting(), true);
  assert.equal(ticketCalls, 1);

  resolveTicket({ success: true, ticket: 'wst_single_flight' });
  await Promise.all([p1, p2, p3]);

  assert.equal(sockets.length, 1);
  assert.equal(sockets[0].url, 'ws://localhost:5000/api/ws?ticket=wst_single_flight');

  // Calling connect() again while CONNECTING or OPEN must also be a no-op
  await connector.connect();
  sockets[0].triggerOpen();
  await connector.connect();
  assert.equal(ticketCalls, 1);
  assert.equal(sockets.length, 1);

  connector.disconnect();
});

test('obtains a fresh single-use ticket on every automatic reconnection', async () => {
  const { createSocket, sockets } = createMockSocketFactory();
  const issuedTickets = ['wst_first_111', 'wst_second_222', 'wst_third_333'];
  let ticketCalls = 0;
  const scheduled = [];

  const connector = createWebSocketTicketConnector({
    fetchTicket: async () => {
      const next = issuedTickets[ticketCalls];
      ticketCalls += 1;
      return { success: true, ticket: next, expires_in: 30 };
    },
    getBaseUrl: () => 'wss://api.hiringwala.in/api/ws',
    createSocket,
    setTimer: (fn, delay) => {
      scheduled.push({ fn, delay });
      return scheduled.length;
    },
    clearTimer: () => {},
    setHeartbeat: () => 1,
    clearHeartbeat: () => {},
  });

  await connector.connect();
  assert.equal(sockets[0].url, 'wss://api.hiringwala.in/api/ws?ticket=wst_first_111');
  sockets[0].triggerOpen();

  // Drop connection -> should schedule backoff reconnect and fetch fresh ticket
  sockets[0].triggerClose(1006, 'Connection dropped');
  assert.equal(scheduled.length, 1);
  assert.equal(scheduled[0].delay, 1000);

  await scheduled[0].fn();
  assert.equal(sockets.length, 2);
  assert.equal(sockets[1].url, 'wss://api.hiringwala.in/api/ws?ticket=wst_second_222');

  // Drop immediately before open -> exponential backoff grows and fetches a 3rd fresh ticket
  sockets[1].triggerClose(1006, 'Transient drop');
  assert.equal(scheduled.length, 2);
  assert.equal(scheduled[1].delay, 1500);

  await scheduled[1].fn();
  assert.equal(sockets.length, 3);
  assert.equal(sockets[2].url, 'wss://api.hiringwala.in/api/ws?ticket=wst_third_333');

  connector.disconnect();
});

test('handles expired tickets (1008), transient ticket failures (503), and auth failures (401) gracefully', async () => {
  const { createSocket, sockets } = createMockSocketFactory();
  const scheduled = [];
  let policyHalts = 0;
  let authFailures = 0;
  let ticketErrors = 0;
  let mode = 'recover_1008';

  const connector = createWebSocketTicketConnector({
    fetchTicket: async () => {
      if (mode === 'transient_503') {
        const err = new Error('Redis unavailable');
        err.status = 503;
        throw err;
      }
      if (mode === 'auth_401') {
        const err = new Error('Session expired');
        err.status = 401;
        throw err;
      }
      return { success: true, ticket: `wst_${mode}_${sockets.length + 1}` };
    },
    getBaseUrl: () => 'ws://localhost:5000/api/ws',
    createSocket,
    onTicketError: () => {
      ticketErrors += 1;
    },
    onAuthFailure: () => {
      authFailures += 1;
    },
    onPolicyHalt: () => {
      policyHalts += 1;
    },
    setTimer: (fn, delay) => {
      scheduled.push({ fn, delay });
      return scheduled.length;
    },
    clearTimer: () => {},
    setHeartbeat: () => 1,
    clearHeartbeat: () => {},
  });

  // 1. Single 1008 expired-ticket recovery obtains fresh ticket and opens cleanly
  await connector.connect();
  sockets[0].triggerClose(1008, 'Invalid connection ticket');
  assert.equal(scheduled.length, 1);
  assert.equal(policyHalts, 0);

  await scheduled[0].fn();
  assert.equal(sockets.length, 2);
  sockets[1].triggerOpen(); // Resets policy retry budget

  // 2. Persistent 1008 halts after maxPolicyRetries (1 retry -> 2nd consecutive 1008 halts)
  sockets[1].triggerClose(1008, 'Invalid connection ticket');
  assert.equal(scheduled.length, 2);
  await scheduled[1].fn();
  sockets[2].triggerClose(1008, 'Policy denied');
  assert.equal(policyHalts, 1);
  assert.equal(scheduled.length, 2); // No further timer scheduled

  // 3. Transient 503 schedules reconnect; 401 halts retries immediately
  connector.disconnect();
  mode = 'transient_503';
  const transientOk = await connector.connect();
  assert.equal(transientOk, false);
  assert.equal(ticketErrors, 1);
  assert.equal(scheduled.length, 3);

  mode = 'auth_401';
  await scheduled[2].fn();
  assert.equal(authFailures, 1);
  assert.equal(scheduled.length, 3); // Halted cleanly without retry

  connector.disconnect();
});

test('aborts in-flight ticket connection cleanly on disconnect/logout and supports token refresh compatibility', async () => {
  const { createSocket, sockets } = createMockSocketFactory();
  let resolveSlowTicket;
  let currentToken = 'expired-access-jwt';
  let refreshed = false;

  const abortingConnector = createWebSocketTicketConnector({
    fetchTicket: () => new Promise((resolve) => {
      resolveSlowTicket = resolve;
    }),
    getBaseUrl: () => 'ws://localhost:5000/api/ws',
    createSocket,
    setHeartbeat: () => 1,
    clearHeartbeat: () => {},
  });

  const pending = abortingConnector.connect();
  abortingConnector.disconnect();
  resolveSlowTicket({ success: true, ticket: 'wst_stale_after_logout' });
  assert.equal(await pending, false);
  assert.equal(sockets.length, 0);

  // Token refresh compatibility: fetchTicket refreshes JWT transparently via HTTP before opening WS
  const refreshCompatibleConnector = createWebSocketTicketConnector({
    fetchTicket: async () => {
      if (currentToken === 'expired-access-jwt') {
        currentToken = 'fresh-rotated-access-jwt';
        refreshed = true;
      }
      return { success: true, ticket: 'wst_post_refresh_ticket' };
    },
    getBaseUrl: () => 'ws://localhost:5000/api/ws',
    createSocket,
    setHeartbeat: () => 1,
    clearHeartbeat: () => {},
  });

  await refreshCompatibleConnector.connect();
  assert.equal(refreshed, true);
  assert.equal(sockets.length, 1);
  assert.equal(sockets[0].url, 'ws://localhost:5000/api/ws?ticket=wst_post_refresh_ticket');
  assert.ok(!sockets[0].url.includes('fresh-rotated-access-jwt'));
  sockets[0].triggerOpen();
  assert.equal(sockets[0].sentFrames.length, 0);
  refreshCompatibleConnector.disconnect();
});

test('WebSocketContext.jsx fetches POST /api/ws/ticket, deduplicates notifications, and never sends raw JWTs over WebSocket', () => {
  const ctxPath = path.resolve(process.cwd(), 'src/context/WebSocketContext.jsx');
  const source = fs.readFileSync(ctxPath, 'utf8');

  assert.match(source, /\/api\/ws\/ticket/);
  assert.match(source, /createWebSocketTicketConnector/);
  assert.match(source, /seenNotificationIdsRef/);
  assert.match(source, /subs\.clear\(\)/);
  assert.doesNotMatch(source, /type:\s*['"]auth['"]/);
  assert.doesNotMatch(source, /localStorage\.getItem\(\s*['"]token['"]\s*\)/);
});

test('reconnect uses bounded exponential backoff, resets on manual reconnect, and detaches stale socket handlers on disconnect', async () => {
  const { createSocket, sockets } = createMockSocketFactory();
  const scheduled = [];
  let exhaustedCalls = 0;

  const connector = createWebSocketTicketConnector({
    fetchTicket: async () => ({ success: true, ticket: `wst_${sockets.length + 1}` }),
    getBaseUrl: () => 'ws://localhost:5000/api/ws',
    createSocket,
    initialBackoffMs: 100,
    maxBackoffMs: 160,
    maxReconnectAttempts: 3,
    onReconnectExhausted: () => {
      exhaustedCalls += 1;
    },
    setTimer: (fn, delay) => {
      scheduled.push({ fn, delay });
      return scheduled.length;
    },
    clearTimer: () => {},
    setHeartbeat: () => 1,
    clearHeartbeat: () => {},
  });

  await connector.connect();
  const firstSocket = sockets[0];
  firstSocket.triggerClose(1006, 'Drop 1');
  assert.equal(scheduled[0].delay, 100);

  await scheduled[0].fn();
  sockets[1].triggerClose(1006, 'Drop 2');
  assert.equal(scheduled[1].delay, 150);

  await scheduled[1].fn();
  sockets[2].triggerClose(1006, 'Drop 3');
  assert.equal(scheduled[2].delay, 160); // Clamped to maxBackoffMs

  await scheduled[2].fn();
  sockets[3].triggerClose(1006, 'Drop 4');
  // Budget of 3 automatic retries exhausted -> halted safely without scheduling a 4th timer
  assert.equal(scheduled.length, 3);
  assert.equal(exhaustedCalls, 1);

  // Manual reconnect resets backoff and retry budget cleanly
  await connector.reconnect();
  assert.equal(sockets.length, 5);
  sockets[4].triggerOpen();

  // Disconnect cleans up handlers so stale socket cannot trigger late reconnects
  connector.disconnect();
  assert.equal(sockets[4].onclose, null);
  assert.equal(sockets[4].onmessage, null);
  assert.equal(sockets[4].closedCount, 1);
});

test('api.js dispatches hw:auth-expired on failed token refresh and AuthContext clears session state', () => {
  const apiSource = fs.readFileSync(path.resolve(process.cwd(), 'src/config/api.js'), 'utf8');
  const authSource = fs.readFileSync(path.resolve(process.cwd(), 'src/context/AuthContext.jsx'), 'utf8');

  assert.match(apiSource, /hw:auth-expired/);
  assert.match(authSource, /hw:auth-expired/);
  assert.match(authSource, /removeEventListener\(\s*['"]hw:auth-expired['"]/);
});

