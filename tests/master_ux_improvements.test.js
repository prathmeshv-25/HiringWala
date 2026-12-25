import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

import {
  formatDate,
  formatDateTime,
  formatSalary,
  formatSalaryRange,
  getStatusConfig,
  parseSalaryForCurrency,
  validateAndParseSalaryInput,
} from '../src/utils/helpers.js';
import {
  adaptSalaryRangeForCurrencySwitch,
  getExperienceMinYears,
  getExperienceSelectOptions,
  JOB_EXPERIENCE_OPTIONS,
  normalizeExperienceLevel,
  resolveJobCurrency,
} from '../src/utils/jobNormalization.js';
import {
  buildDefaultWorkspaceSettings,
  getNextSettingsTabOnKeyDown,
  getSettingsTabDomIds,
  HR_SETTINGS_TABS,
  normalizeWorkspaceSettings,
  resolveWorkspaceSettingsForDisplay,
} from '../src/utils/hrSettingsUtils.js';
import {
  isNotificationUnread,
  performDeleteNotification,
  performMarkAllNotificationsRead,
  performMarkNotificationRead,
} from '../src/utils/notificationReadState.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const SRC_ROOT = path.resolve(__dirname, '../src');

function readSrc(relPath) {
  return fs.readFileSync(path.join(SRC_ROOT, relPath), 'utf8');
}

test('helpers.js formats USD, hourly/monthly rates, INR LPA, dates, and withdrawn status accurately', () => {
  assert.equal(formatSalary(90000, 'USD'), '$90,000');
  assert.equal(formatSalary('$45/hr', 'USD'), '$45/hr');
  assert.equal(formatSalary('₹800/hr'), '₹800/hr');
  assert.equal(formatSalaryRange(80000, 120000, 'USD'), '$80k - $120k');
  assert.equal(formatSalaryRange(1200000, 1800000, 'INR'), '₹12 - ₹18 LPA');

  assert.equal(formatDate(null), '—');
  assert.equal(formatDate('invalid-date'), '—');
  assert.notEqual(formatDate('2026-04-15T10:30:00Z'), '—');
  assert.equal(formatDateTime(''), '—');
  assert.notEqual(formatDateTime('2026-04-15T10:30:00'), '—');

  assert.equal(getStatusConfig('under_review').label, 'Under Review');
  assert.match(getStatusConfig('withdrawn').color, /slate/);
  assert.match(getStatusConfig('rejected').color, /red/);
});

test('Master UX routing, org switching, and dark Card contrast invariants', () => {
  const cardSrc = readSrc('components/ui/Card.jsx');
  assert.match(cardSrc, /variant\s*=\s*['"]default['"]/);
  assert.match(cardSrc, /hasCustomBg/);

  const jobTableSrc = readSrc('components/jobs/JobTable.jsx');
  assert.match(jobTableSrc, /\/hr\/jobs\/edit\/\$\{row\.id\}/);
  assert.match(jobTableSrc, /\/hr\/rankings\?jobId=\$\{row\.id\}/);

  const sidebarSrc = readSrc('components/layout/Sidebar.jsx');
  assert.doesNotMatch(sidebarSrc, /window\.location\.reload\s*\(/);

  const hrLayoutSrc = readSrc('components/layout/HRLayout.jsx');
  assert.match(hrLayoutSrc, /<Outlet\s+key=\{/);
});

test('Master UX truthful telemetry removes hardcoded demo numbers and external-site fiction', () => {
  const appsSrc = readSrc('pages/candidate/CandidateApplications.jsx');
  assert.doesNotMatch(appsSrc, /Jobaaj Com/);
  assert.doesNotMatch(appsSrc, /4175/);
  assert.doesNotMatch(appsSrc, /Applies on External Site/);
  assert.doesNotMatch(appsSrc, /15 Reviews|67 Reviews/);
  assert.doesNotMatch(appsSrc, /fallbackDays\s*=\s*2/);
  assert.match(appsSrc, /ConfirmDialog/);

  const reportSrc = readSrc('components/candidate/TransparencyReportModal.jsx');
  assert.doesNotMatch(reportSrc, /\|\|\s*82\b|\|\|\s*76\b|\?\s*80\s*:/);
  assert.doesNotMatch(reportSrc, /idx % 2 === 0/);
  assert.doesNotMatch(reportSrc, /window\.location\.href\s*=\s*['"]\/candidate\/offers['"]/);

  const rankingsSrc = readSrc('pages/hr/HRRankings.jsx');
  assert.doesNotMatch(rankingsSrc, /Viva Compliant|Phase 8/i);

  const hrCandidatesSrc = readSrc('pages/hr/HRCandidates.jsx');
  assert.doesNotMatch(hrCandidatesSrc, /↑\s*12%|from last month/);
});

test('Master UX candidate application fail-closed guard, offer expiry guard, and featured jobs snake_case mapping', () => {
  const applySrc = readSrc('pages/candidate/CandidateApplyJob.jsx');
  assert.doesNotMatch(applySrc, /candidateProfile\s*\?\s*0\s*:\s*100/);
  assert.match(applySrc, /Boolean\(candidateProfile\?\.completeness\?\.is_eligible && completionPct >= 85\)/);

  const offersSrc = readSrc('pages/candidate/CandidateOffers.jsx');
  assert.match(offersSrc, /\['sent',\s*'released',\s*'pending'\]\.includes/);
  assert.match(offersSrc, /isExpired/);

  const featuredSrc = readSrc('components/landing/FeaturedJobs.jsx');
  assert.match(featuredSrc, /workplace_type/);
  assert.match(featuredSrc, /skills_required/);
  assert.match(featuredSrc, /applicants_count/);
  assert.match(featuredSrc, /formatSalaryRange/);

  const jobFiltersSrc = readSrc('components/jobs/JobFilters.jsx');
  assert.match(jobFiltersSrc, /onLocationChange/);
  assert.match(jobFiltersSrc, /onSalaryChange/);
  assert.match(jobFiltersSrc, /onSkillChange/);
  assert.match(jobFiltersSrc, /Clear All/);

  const candJobsSrc = readSrc('pages/candidate/CandidateJobs.jsx');
  assert.match(candJobsSrc, /salaryFilter/);
  assert.match(candJobsSrc, /skillFilter/);
  assert.match(candJobsSrc, /locationFilter/);

  const profileSrc = readSrc('pages/candidate/CandidateProfile.jsx');
  assert.doesNotMatch(profileSrc, /`?\$\{experience\.length\}\s*\{experience\.length/);
  assert.match(profileSrc, /Save Changes/);

  const detailsSectionSrc = readSrc('components/rankings/CandidateDetailsSection.jsx');
  assert.match(detailsSectionSrc, /flex flex-wrap gap-1\.5/);
  assert.match(detailsSectionSrc, /No clear evidence found in candidate profile or resume text/);
});

test('Defect 2: performMarkNotificationRead updates read state, deduplicates rapid clicks, isolates sequential updates, and rolls back cleanly on API failure', async () => {
  const createHarness = (initialList, initialUnread, persistImpl) => {
    let stateList = initialList;
    let unread = initialUnread;
    let errorMsg = '';
    let refreshCalls = 0;
    const wsSent = [];
    const notificationsRef = { current: initialList };
    const unreadCountRef = { current: initialUnread };
    const serverSyncSeqRef = { current: 0 };
    const inFlightMap = new Map();

    const setNotifications = (updater) => {
      stateList = typeof updater === 'function' ? updater(stateList) : updater;
    };
    const setUnreadCount = (updater) => {
      unread = typeof updater === 'function' ? updater(unread) : updater;
    };

    const markAsRead = (notifId) =>
      performMarkNotificationRead({
        notifId,
        notificationsRef,
        unreadCountRef,
        serverSyncSeqRef,
        inFlightMap,
        setNotifications,
        setUnreadCount,
        setNotificationsError: (msg) => { errorMsg = msg; },
        persistMarkRead: persistImpl,
        sendWsMarkRead: (id) => wsSent.push(id),
        refreshNotifications: async () => { refreshCalls += 1; },
      });

    return {
      markAsRead,
      getList: () => stateList,
      getUnread: () => unread,
      getError: () => errorMsg,
      getRefreshCalls: () => refreshCalls,
      wsSent,
    };
  };

  // 1. Unread click succeeds + rapid duplicate click deduplication + sequential independent reads + already-read no-op
  const patchCalls = [];
  let releaseFirst;
  const firstGate = new Promise((resolve) => { releaseFirst = resolve; });
  const h1 = createHarness(
    [
      { id: 'n1', is_read: false, read: false, isRead: false },
      { id: 'n2', is_read: false, read: false, isRead: false },
      { id: 'n3', is_read: true, read: true, isRead: true },
    ],
    2,
    async (id) => {
      patchCalls.push(id);
      if (id === 'n1') await firstGate;
      return { success: true, unread_count: id === 'n1' ? 1 : 0 };
    }
  );

  const p1a = h1.markAsRead('n1');
  const p1b = h1.markAsRead('n1'); // Duplicate rapid click while in-flight
  assert.equal(h1.getUnread(), 1);
  assert.equal(h1.getList().find((n) => n.id === 'n1').is_read, true);
  releaseFirst();
  await Promise.all([p1a, p1b]);
  assert.deepEqual(patchCalls, ['n1']); // Single PATCH despite double click
  assert.deepEqual(h1.wsSent, ['n1']);
  assert.equal(h1.getUnread(), 1);

  // Clicking already-read notification triggers zero PATCH requests and never decrements below 0
  await h1.markAsRead('n1');
  await h1.markAsRead('n3');
  assert.deepEqual(patchCalls, ['n1']);
  assert.equal(h1.getUnread(), 1);

  // Clicking second distinct unread notification works independently
  await h1.markAsRead('n2');
  assert.deepEqual(patchCalls, ['n1', 'n2']);
  assert.equal(h1.getUnread(), 0);
  assert.equal(isNotificationUnread(h1.getList()[1]), false);

  // 2. Failed PATCH rolls back only the failed notification and restores unreadCount safely
  const hFail = createHarness(
    [
      { id: 'fail-1', is_read: false, read: false, isRead: false },
      { id: 'ok-2', is_read: false, read: false, isRead: false },
    ],
    2,
    async (id) => {
      if (id === 'fail-1') throw new Error('500 Server Error');
      return { success: true, unread_count: 1 };
    }
  );
  const failRes = await hFail.markAsRead('fail-1');
  assert.equal(failRes.updated, false);
  assert.equal(failRes.status, 'error');
  assert.equal(hFail.getList().find((n) => n.id === 'fail-1').is_read, false);
  assert.equal(hFail.getList().find((n) => n.id === 'fail-1').read, false);
  assert.equal(hFail.getUnread(), 2);
  assert.equal(hFail.getRefreshCalls(), 1);
  assert.match(hFail.getError(), /500 Server Error/);

  // 3. Concurrent success returning server unread_count + other failure keeps server truth (no double-increment)
  let rejectConcFail;
  const hConc = createHarness(
    [
      { id: 'c-fail', is_read: false, read: false, isRead: false },
      { id: 'c-ok', is_read: false, read: false, isRead: false },
    ],
    2,
    (id) => {
      if (id === 'c-fail') return new Promise((_, rej) => { rejectConcFail = rej; });
      return Promise.resolve({ success: true, unread_count: 1 });
    }
  );
  const pConcFail = hConc.markAsRead('c-fail');
  await hConc.markAsRead('c-ok');
  assert.equal(hConc.getUnread(), 1);
  rejectConcFail(new Error('Network timeout'));
  await pConcFail;
  assert.equal(hConc.getList().find((n) => n.id === 'c-fail').is_read, false);
  assert.equal(hConc.getList().find((n) => n.id === 'c-ok').is_read, true);
  assert.equal(hConc.getUnread(), 1);

  const wsContextSrc = readSrc('context/WebSocketContext.jsx');
  assert.match(wsContextSrc, /performMarkNotificationRead/);
  assert.match(wsContextSrc, /performDeleteNotification/);
  assert.match(wsContextSrc, /performMarkAllNotificationsRead/);
  assert.doesNotMatch(wsContextSrc, /let wasUnread = false/);
  assert.doesNotMatch(wsContextSrc, /let removedUnread = false/);
});

test('Defect 2 Remediation: deleteNotification, WS arrival -> immediate markAsRead, markAllAsRead -> next action, and error preservation', async () => {
  const createFullHarness = (initialList, initialUnread, initialTotal, handlers = {}) => {
    let list = initialList;
    let unread = initialUnread;
    let total = initialTotal;
    let errorMsg = '';
    const deleteCalls = [];
    const patchCalls = [];
    const notificationsRef = { current: initialList };
    const unreadCountRef = { current: initialUnread };
    const notificationsTotalRef = { current: initialTotal };
    const serverSyncSeqRef = { current: 0 };
    const inFlightRead = new Map();
    const inFlightDelete = new Map();

    const applyList = (updater) => {
      list = typeof updater === 'function' ? updater(notificationsRef.current) : updater;
      notificationsRef.current = list;
    };
    const applyUnread = (updater, { bumpServerSeq = false } = {}) => {
      const raw = typeof updater === 'function' ? updater(unreadCountRef.current) : updater;
      unread = Math.max(0, Number(raw || 0));
      unreadCountRef.current = unread;
      if (bumpServerSeq) serverSyncSeqRef.current += 1;
    };
    const applyTotal = (updater) => {
      const raw = typeof updater === 'function' ? updater(notificationsTotalRef.current) : updater;
      total = Math.max(0, Number(raw || 0));
      notificationsTotalRef.current = total;
    };

    const refreshNotifications = async ({ preserveError = false } = {}) => {
      if (!preserveError) errorMsg = '';
      if (handlers.onRefresh) await handlers.onRefresh({ preserveError });
    };

    return {
      pushIncomingWsNotification: (notif) => {
        applyList((prev) => [notif, ...prev]);
        applyTotal((t) => t + 1);
        if (isNotificationUnread(notif)) applyUnread((c) => c + 1);
      },
      markAsRead: (notifId) =>
        performMarkNotificationRead({
          notifId,
          notificationsRef,
          unreadCountRef,
          serverSyncSeqRef,
          inFlightMap: inFlightRead,
          setNotifications: applyList,
          setUnreadCount: applyUnread,
          setNotificationsError: (m) => { errorMsg = m; },
          persistMarkRead: async (id) => {
            patchCalls.push(id);
            return handlers.persistMarkRead ? handlers.persistMarkRead(id) : { success: true };
          },
          sendWsMarkRead: () => {},
          refreshNotifications,
        }),
      markAllAsRead: () =>
        performMarkAllNotificationsRead({
          notificationsRef,
          unreadCountRef,
          serverSyncSeqRef,
          setNotifications: applyList,
          setUnreadCount: applyUnread,
          setNotificationsError: (m) => { errorMsg = m; },
          persistMarkAll: async () => (handlers.persistMarkAll ? handlers.persistMarkAll() : { success: true }),
          refreshNotifications,
        }),
      deleteNotification: (notifId) =>
        performDeleteNotification({
          notifId,
          notificationsRef,
          unreadCountRef,
          notificationsTotalRef,
          serverSyncSeqRef,
          inFlightDeleteMap: inFlightDelete,
          setNotifications: applyList,
          setUnreadCount: applyUnread,
          setNotificationsTotal: applyTotal,
          setNotificationsError: (m) => { errorMsg = m; },
          persistDelete: async (id) => {
            deleteCalls.push(id);
            return handlers.persistDelete ? handlers.persistDelete(id) : { success: true };
          },
          refreshNotifications,
        }),
      getList: () => list,
      getUnread: () => unread,
      getTotal: () => total,
      getError: () => errorMsg,
      deleteCalls,
      patchCalls,
    };
  };

  // 1. Delete unread vs already-read vs duplicate deletion
  let releaseDelete;
  const delGate = new Promise((r) => { releaseDelete = r; });
  const hDel = createFullHarness(
    [
      { id: 'u1', is_read: false, read: false },
      { id: 'r1', is_read: true, read: true },
    ],
    1,
    2,
    {
      persistDelete: async (id) => {
        if (id === 'u1') await delGate;
        return { success: true };
      },
    }
  );
  const pDel1 = hDel.deleteNotification('u1');
  const pDelDup = hDel.deleteNotification('u1'); // Duplicate concurrent delete
  assert.equal(hDel.getUnread(), 0);
  assert.equal(hDel.getTotal(), 1);
  releaseDelete();
  await Promise.all([pDel1, pDelDup]);
  assert.deepEqual(hDel.deleteCalls, ['u1']);

  await hDel.deleteNotification('r1'); // Already-read delete keeps unreadCount at 0
  assert.equal(hDel.getUnread(), 0);
  assert.equal(hDel.getTotal(), 0);
  assert.deepEqual(hDel.deleteCalls, ['u1', 'r1']);

  // 2. Delete failure rolls back item at original index, unreadCount, total, and preserves error after refresh
  const hDelFail = createFullHarness(
    [
      { id: 'keep-top', is_read: true, read: true },
      { id: 'fail-unread', is_read: false, read: false },
    ],
    1,
    2,
    {
      persistDelete: async () => { throw new Error('Delete endpoint unavailable'); },
    }
  );
  const failDelRes = await hDelFail.deleteNotification('fail-unread');
  assert.equal(failDelRes.deleted, false);
  assert.equal(hDelFail.getUnread(), 1);
  assert.equal(hDelFail.getTotal(), 2);
  assert.deepEqual(hDelFail.getList().map((n) => n.id), ['keep-top', 'fail-unread']);
  assert.match(hDelFail.getError(), /Delete endpoint unavailable/);

  // 3. WS arrival immediately followed by markAsRead, and markAllAsRead immediately followed by WS arrival + action
  const hWs = createFullHarness(
    [{ id: 'old-1', is_read: false, read: false }],
    1,
    1,
    {
      persistMarkRead: async (id) => {
        if (id === 'ws-fail') throw new Error('Read sync failed');
        return { success: true };
      },
    }
  );
  hWs.pushIncomingWsNotification({ id: 'ws-1', is_read: false, read: false });
  assert.equal(hWs.getUnread(), 2);
  await hWs.markAsRead('ws-1');
  assert.equal(hWs.getUnread(), 1);
  assert.deepEqual(hWs.patchCalls, ['ws-1']);

  await hWs.markAllAsRead();
  assert.equal(hWs.getUnread(), 0);
  hWs.pushIncomingWsNotification({ id: 'ws-after-all', is_read: false, read: false });
  assert.equal(hWs.getUnread(), 1);
  await hWs.markAsRead('ws-after-all');
  assert.equal(hWs.getUnread(), 0);

  // 4. markAsRead failure keeps error visible even after background refresh succeeds & NotificationPopover renders it
  hWs.pushIncomingWsNotification({ id: 'ws-fail', is_read: false, read: false });
  await hWs.markAsRead('ws-fail');
  assert.equal(hWs.getUnread(), 1);
  assert.match(hWs.getError(), /Read sync failed/);

  const popoverSrc = readSrc('components/notifications/NotificationPopover.jsx');
  assert.match(popoverSrc, /notificationsError &&/);
  assert.match(popoverSrc, /role="alert"/);
});

test('Defect 3: UTC ISO interview timestamps convert accurately into localized time across timezones', () => {
  const utcIsoOffset = '2026-12-25T09:00:00+00:00';
  const utcIsoZ = '2026-12-25T09:00:00Z';
  assert.equal(Date.parse(utcIsoOffset), Date.parse(utcIsoZ));

  const outIst = execFileSync(
    process.execPath,
    [
      '--input-type=module',
      '-e',
      "import { formatDateTime } from './src/utils/helpers.js'; console.log(JSON.stringify({ utc: formatDateTime('2026-12-25T09:00:00+00:00'), z: formatDateTime('2026-12-25T09:00:00Z') }));",
    ],
    { cwd: path.resolve(SRC_ROOT, '..'), env: { ...process.env, TZ: 'Asia/Kolkata' }, encoding: 'utf8' }
  );
  const parsedIst = JSON.parse(outIst.trim());
  assert.match(parsedIst.utc, /2:30\s*pm/i);
  assert.equal(parsedIst.utc, parsedIst.z);
  assert.notEqual(formatDateTime(utcIsoOffset), '—');
});

test('Defect 3 Remediation: salary currency selection, 12.25 LPA precision, validation, and offer currency formatting', () => {
  assert.equal(formatSalaryRange(1200000, 1800000, 'INR'), '₹12 - ₹18 LPA');
  assert.equal(formatSalaryRange(1225000, 1225000, 'INR'), '₹12.25 LPA');
  assert.equal(formatSalaryRange(1225000, 1875000, 'INR'), '₹12.25 - ₹18.75 LPA');
  assert.equal(formatSalaryRange(80000, 120000, 'USD'), '$80k - $120k');
  assert.equal(formatSalaryRange(1200000, 1800000), '₹12 - ₹18 LPA');
  assert.equal(formatSalaryRange(null, 150000, 'USD'), 'Up to $150k');
  assert.equal(formatSalaryRange(0, 0, 'INR'), 'Competitive');
  assert.equal(formatSalaryRange(0, 0, 'USD'), 'Competitive');
  assert.equal(formatSalaryRange(null, null), 'Competitive');

  // Round-trip 12.25 LPA and USD parsing
  assert.deepEqual(parseSalaryForCurrency('₹12.25 LPA', 'INR'), { salaryMin: 1225000, salaryMax: 1225000 });
  assert.deepEqual(parseSalaryForCurrency('$80k - $120k', 'USD'), { salaryMin: 80000, salaryMax: 120000 });
  assert.deepEqual(parseSalaryForCurrency('$95,000', 'USD'), { salaryMin: 95000, salaryMax: 95000 });
  assert.deepEqual(parseSalaryForCurrency('80k - 120k', 'USD', { strictCurrency: true }), {
    salaryMin: 80000,
    salaryMax: 120000,
  });

  // Explicit currency resolution does not override on ambiguous text, and currency switch stays consistent
  assert.equal(resolveJobCurrency({ salaryCurrency: 'USD' }), 'USD');
  assert.equal(resolveJobCurrency({ salaryCurrency: 'INR' }), 'INR');
  assert.equal(resolveJobCurrency({}), 'INR');
  assert.equal(adaptSalaryRangeForCurrencySwitch('₹18 - ₹25 LPA', 'INR', 'USD'), '$80k - $120k');
  assert.equal(adaptSalaryRangeForCurrencySwitch('$80k - $120k', 'USD', 'INR'), '₹18 - ₹25 LPA');

  // Negative, inverted, conflicting-currency, and malformed inputs rejected cleanly
  assert.equal(validateAndParseSalaryInput('-10 LPA', 'INR').valid, false);
  assert.equal(validateAndParseSalaryInput('$-80k', 'USD').valid, false);
  assert.equal(validateAndParseSalaryInput('25 - 15 LPA', 'INR').valid, false);
  assert.equal(validateAndParseSalaryInput('invalid text', 'INR').valid, false);
  assert.equal(validateAndParseSalaryInput('$80k - $120k', 'INR', { strictCurrency: true }).valid, false);
  assert.equal(validateAndParseSalaryInput('₹18 - ₹25 LPA', 'USD', { strictCurrency: true }).valid, false);

  // Offer currency formatting (INR, USD, missing default)
  assert.equal(formatSalary('1800000', 'INR'), '₹18 LPA');
  assert.equal(formatSalary('120000', 'USD'), '$120,000');
  assert.equal(formatSalary('$120,000', 'USD'), '$120,000');
  assert.equal(formatSalary(1200000), '₹12 LPA');

  const hrDashSrc = readSrc('pages/hr/HRDashboard.jsx');
  assert.match(hrDashSrc, /formatSalary\(off\.offeredSalary \|\| off\.salary,\s*off\.salaryCurrency \|\| off\.salary_currency \|\| off\.currency \|\| 'INR'\)/);

  assert.equal(normalizeExperienceLevel('Senior'), 'Senior Level (5+ yrs)');
  assert.equal(normalizeExperienceLevel('Entry'), 'Entry Level (0-1 yrs)');
  assert.equal(normalizeExperienceLevel('Mid'), 'Mid Level (2-4 yrs)');
  assert.equal(normalizeExperienceLevel('2-4 years'), 'Mid Level (2-4 yrs)');
  assert.equal(normalizeExperienceLevel('Lead'), 'Lead / Manager (8+ yrs)');
  assert.equal(normalizeExperienceLevel('Senior Level (5+ yrs)'), 'Senior Level (5+ yrs)');
  assert.equal(normalizeExperienceLevel('Principal Architect (12+ yrs)'), 'Principal Architect (12+ yrs)');
  assert.equal(getExperienceMinYears('Senior'), 5.0);

  const customOpts = getExperienceSelectOptions('Principal Architect (12+ yrs)');
  assert.ok(customOpts.includes('Principal Architect (12+ yrs)'));
  assert.deepEqual(getExperienceSelectOptions('Senior'), JOB_EXPERIENCE_OPTIONS);

  const hrJobsSrc = readSrc('pages/hr/HRJobs.jsx');
  const hrCreateJobSrc = readSrc('pages/hr/HRCreateJob.jsx');
  const jobFormSrc = readSrc('components/jobs/JobForm.jsx');
  assert.match(hrJobsSrc, /formatSalaryRange\(j\.salary_min,\s*j\.salary_max,\s*j\.salary_currency \|\| 'INR'\)/);
  assert.match(hrJobsSrc, /normalizeExperienceLevel\(j\.experience_level\)/);
  assert.match(hrCreateJobSrc, /formatSalaryRange\(j\.salary_min,\s*j\.salary_max,\s*j\.salary_currency \|\| 'INR'\)/);
  assert.match(hrCreateJobSrc, /salaryCurrency:\s*j\.salary_currency \|\| 'INR'/);
  assert.match(jobFormSrc, /validateAndParseSalaryInput/);
  assert.match(jobFormSrc, /JOB_CURRENCY_OPTIONS/);
  assert.match(jobFormSrc, /adaptSalaryRangeForCurrencySwitch/);
  assert.match(jobFormSrc, /getExperienceSelectOptions/);
});

test('Defect 5 & Copy Cleanup: HRSettings ARIA tabs, keyboard navigation, non-null inputs, async user hydration, and user-facing dashboard labels', () => {
  assert.equal(HR_SETTINGS_TABS.length, 5);
  assert.equal(getNextSettingsTabOnKeyDown('pipeline', 'ArrowRight'), 'workspace');
  assert.equal(getNextSettingsTabOnKeyDown('security', 'ArrowRight'), 'pipeline');
  assert.equal(getNextSettingsTabOnKeyDown('pipeline', 'ArrowLeft'), 'security');
  assert.equal(getNextSettingsTabOnKeyDown('team', 'Home'), 'pipeline');
  assert.equal(getNextSettingsTabOnKeyDown('pipeline', 'End'), 'security');
  assert.equal(getNextSettingsTabOnKeyDown('pipeline', 'Enter'), null);

  assert.deepEqual(getSettingsTabDomIds('workspace'), {
    tabDomId: 'hr-settings-tab-workspace',
    panelDomId: 'hr-settings-panel-workspace',
  });

  const defaults = buildDefaultWorkspaceSettings({ companyName: 'Acme Corp' });
  const normalized = normalizeWorkspaceSettings(
    {
      workspaceName: null,
      companyWebsite: null,
      industry: undefined,
      timezone: null,
      currency: null,
      skillWeight: 50,
      autoAcknowledge: false,
    },
    defaults
  );
  assert.equal(normalized.workspaceName, 'Acme Corp');
  assert.equal(normalized.companyWebsite, '');
  assert.equal(normalized.industry, 'Software & Technology');
  assert.equal(normalized.timezone, 'Asia/Kolkata (IST)');
  assert.equal(normalized.skillWeight, 50);
  assert.equal(normalized.autoAcknowledge, false);
  for (const [k, v] of Object.entries(normalized)) {
    assert.notEqual(v, null, `Normalized field ${k} must never be null`);
    assert.notEqual(v, undefined, `Normalized field ${k} must never be undefined`);
  }

  // Async user loading updates untouched default when API settings failed, without overwriting saved or user-edited values
  const initialMountDefaults = buildDefaultWorkspaceSettings(null);
  assert.equal(initialMountDefaults.workspaceName, 'Recruitment Workspace');
  const hydratedFallback = resolveWorkspaceSettingsForDisplay(
    initialMountDefaults,
    { companyName: 'Async Hydrated Co' },
    { hasServerSettings: false, dirtyFields: new Set(['companyWebsite']) }
  );
  assert.equal(hydratedFallback.workspaceName, 'Async Hydrated Co');

  const preservedServer = resolveWorkspaceSettingsForDisplay(
    { ...initialMountDefaults, workspaceName: 'Server Authority Co' },
    { companyName: 'Async Hydrated Co' },
    { hasServerSettings: true, dirtyFields: new Set() }
  );
  assert.equal(preservedServer.workspaceName, 'Server Authority Co');

  const preservedUserEdit = resolveWorkspaceSettingsForDisplay(
    { ...initialMountDefaults, workspaceName: 'User Custom Co' },
    { companyName: 'Async Hydrated Co' },
    { hasServerSettings: false, dirtyFields: new Set(['workspaceName']) }
  );
  assert.equal(preservedUserEdit.workspaceName, 'User Custom Co');

  const hrSettingsSrc = readSrc('pages/hr/HRSettings.jsx');
  assert.match(hrSettingsSrc, /role="tablist"/);
  assert.match(hrSettingsSrc, /role="tab"/);
  assert.match(hrSettingsSrc, /aria-selected=/);
  assert.match(hrSettingsSrc, /aria-controls=/);
  assert.match(hrSettingsSrc, /role="tabpanel"/);
  assert.match(hrSettingsSrc, /aria-labelledby=/);
  assert.match(hrSettingsSrc, /handleTabKeyDown/);
  assert.match(hrSettingsSrc, /normalizeWorkspaceSettings/);
  assert.match(hrSettingsSrc, /resolveWorkspaceSettingsForDisplay/);

  const hrDashSrc = readSrc('pages/hr/HRDashboard.jsx');
  const candDashSrc = readSrc('pages/candidate/CandidateDashboard.jsx');
  assert.doesNotMatch(hrDashSrc, /sentence-transformer/i);
  assert.doesNotMatch(hrDashSrc, /\b7 Phase\b/i);
  assert.doesNotMatch(candDashSrc, /\b6 Phase\b/i);
});
