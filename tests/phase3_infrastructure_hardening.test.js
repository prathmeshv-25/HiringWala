import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { getWsUrl } from '../src/utils/websocketUrl.js';
import { getApiUrl, normalizeApiBase } from '../src/config/api.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const rootDir = path.resolve(__dirname, '..');

test('Phase 3 Infrastructure Hardening — SEC-08 & SEC-F03: Hardened Content Security Policy', async (t) => {
  const nginxConf = fs.readFileSync(path.join(rootDir, 'nginx.conf'), 'utf-8');

  await t.test('1. Nginx defines connection upgrade map for RFC 6455 WebSockets', () => {
    assert.match(nginxConf, /map\s+\$http_upgrade\s+\$connection_upgrade\s*\{/);
    assert.match(nginxConf, /default\s+upgrade;/);
    assert.match(nginxConf, /''\s+close;/);
  });

  await t.test('2. CSP connect-src permits only exact necessary origins and forbids broad wildcards (SEC-F03)', () => {
    const cspMatch = nginxConf.match(/add_header\s+Content-Security-Policy\s+"([^"]+)"/);
    assert.ok(cspMatch, 'Content-Security-Policy header must be present in nginx.conf');
    const csp = cspMatch[1];

    // Allowed exact origins
    assert.ok(csp.includes("connect-src 'self'"), "connect-src must contain 'self'");
    assert.ok(csp.includes('https://*.ingest.sentry.io'), 'connect-src must contain Sentry ingest');

    // Forbidden overly broad wildcards and development endpoints in production
    assert.ok(!csp.includes('http://localhost:5000'), 'connect-src must NOT contain http://localhost:5000');
    assert.ok(!csp.includes('ws://localhost:5000'), 'connect-src must NOT contain ws://localhost:5000');
    assert.ok(!csp.includes('ws:'), 'connect-src must NOT contain wildcard ws:');
    assert.ok(!csp.includes('wss:'), 'connect-src must NOT contain wildcard wss:');
    assert.ok(!csp.match(/connect-src[^;]*\bhttps:\b/), 'connect-src must NOT contain wildcard https:');
    assert.ok(!csp.match(/connect-src[^;]*\bblob:\b/), 'connect-src must NOT contain blob: (object URLs used as <a> links do not require connect-src)');
  });

  await t.test('3. CSP script-src disables both unsafe-eval and unsafe-inline in production (SEC-F03)', () => {
    const cspMatch = nginxConf.match(/add_header\s+Content-Security-Policy\s+"([^"]+)"/);
    const csp = cspMatch[1];
    assert.ok(csp.includes("script-src 'self';"), "script-src must strictly be 'self'");
    assert.ok(!csp.includes("'unsafe-eval'"), "script-src must NOT contain 'unsafe-eval'");
    assert.ok(!csp.match(/script-src[^;]*'unsafe-inline'/), "script-src must NOT contain 'unsafe-inline'");
    assert.ok(csp.includes("object-src 'none'"), "object-src 'none' must be configured");
    assert.ok(csp.includes("frame-ancestors 'none'"), "frame-ancestors 'none' must be configured");
  });

  await t.test('4. Dedicated /healthz endpoint exists and serves liveness without redirects (SEC-F05)', () => {
    assert.match(nginxConf, /location\s+=\s+\/healthz\s*\{[^}]*return\s+200\s+"healthy\\n";/s);
  });

  await t.test('5. ACME challenge location exists for zero-downtime certificate renewal (SEC-F04)', () => {
    assert.match(nginxConf, /location\s+\/\.well-known\/acme-challenge\/\s*\{[^}]*root\s+\/var\/www\/certbot;/s);
  });
});

function extractComposeServiceBlock(composeText, serviceName) {
  const lines = composeText.replace(/\r\n/g, '\n').split('\n');
  const servicesIdx = lines.findIndex((line) => /^services:\s*(?:#.*)?$/.test(line));
  assert.ok(servicesIdx !== -1, 'services: root section must exist');

  let startIdx = -1;
  for (let i = servicesIdx + 1; i < lines.length; i += 1) {
    const line = lines[i];
    if (/^[A-Za-z0-9_-]+:/.test(line)) break;
    if (new RegExp(`^  ${serviceName}:\\s*(?:#.*)?$`).test(line)) {
      startIdx = i + 1;
      break;
    }
  }
  assert.ok(startIdx !== -1, `Service '${serviceName}' must exist under services:`);

  const collected = [];
  for (let i = startIdx; i < lines.length; i += 1) {
    const line = lines[i];
    if (/^[A-Za-z0-9_-]+:/.test(line)) break;
    if (/^  [A-Za-z0-9_-]+:\s*(?:#.*)?$/.test(line)) break;
    collected.push(line);
  }
  return collected.join('\n');
}

function extractServiceNetworks(serviceBlock) {
  const lines = serviceBlock.split('\n');
  const netIdx = lines.findIndex((line) => /^    networks:\s*(?:#.*)?$/.test(line));
  if (netIdx === -1) return [];
  const networks = [];
  for (let i = netIdx + 1; i < lines.length; i += 1) {
    const line = lines[i];
    if (/^    [A-Za-z0-9_-]+:/.test(line)) break;
    const m = /^      ([A-Za-z0-9_-]+):/.exec(line);
    if (m) networks.push(m[1]);
  }
  return networks;
}

test('Phase 3 Infrastructure Hardening — SEC-09 & SEC-F01/F04: Separated Trust Boundaries & Reliable Certbot Mount', async (t) => {
  const nginxConf = fs.readFileSync(path.join(rootDir, 'nginx.conf'), 'utf-8');
  const templateConf = fs.readFileSync(path.join(rootDir, 'nginx.ssl.conf.template'), 'utf-8');
  const dockerComposeProd = fs.readFileSync(path.join(rootDir, 'docker-compose.prod.yml'), 'utf-8');

  await t.test('1. SEC-F01: Nginx as public edge unconditionally overwrites X-Forwarded-Proto with $scheme', () => {
    // Edge Nginx does NOT trust client-supplied X-Forwarded-Proto
    assert.match(nginxConf, /map\s+\$scheme\s+\$hsts_header\s*\{/);
    assert.match(nginxConf, /location\s+\/api\/\s*\{[^}]*proxy_set_header\s+X-Forwarded-Proto\s+\$scheme;/s);
    assert.match(nginxConf, /location\s+\/api\/ws\s*\{[^}]*proxy_set_header\s+X-Forwarded-Proto\s+\$scheme;/s);
  });

  await t.test('2. SEC-F02: HSTS policy uses max-age=31536000 and omits includeSubDomains until verified', () => {
    assert.match(nginxConf, /https\s+"max-age=31536000";/);
    assert.ok(!nginxConf.includes('max-age=31536000; includeSubDomains'), 'includeSubDomains must not be enabled without confirmation');
    assert.match(nginxConf, /add_header\s+Strict-Transport-Security\s+\$hsts_header\s+always;/);

    // Nginx suppresses upstream backend HSTS to prevent duplicate headers
    assert.match(nginxConf, /location\s+\/api\/\s*\{[^}]*proxy_hide_header\s+Strict-Transport-Security;/s);
  });

  await t.test('3. SEC-F04: Certbot mounting preserves live symlinks and archive targets under /etc/letsencrypt', () => {
    assert.match(nginxConf, /ssl_certificate\s+\/etc\/letsencrypt\/live\/example\.com\/fullchain\.pem;/);
    assert.match(nginxConf, /ssl_certificate_key\s+\/etc\/letsencrypt\/live\/example\.com\/privkey\.pem;/);

    // Standalone template verification
    assert.match(templateConf, /ssl_certificate\s+\/etc\/letsencrypt\/live\/example\.com\/fullchain\.pem;/);
    assert.match(templateConf, /ssl_certificate_key\s+\/etc\/letsencrypt\/live\/example\.com\/privkey\.pem;/);
    assert.match(templateConf, /location\s+=\s+\/healthz/);
    assert.match(templateConf, /location\s+\/\s*\{[^}]*return\s+301\s+https:\/\/\$host\$request_uri;/s);
  });

  await t.test('4. SEC-F04 & SEC-F05: docker-compose.prod.yml has /etc/letsencrypt mount active and reload hook documented', () => {
    // Healthcheck probes /healthz
    assert.match(dockerComposeProd, /wget\s+-q\s+--spider\s+http:\/\/localhost:80\/healthz/);
    // The /etc/letsencrypt mount must be an active (uncommented) volume line
    assert.match(dockerComposeProd, /^\s+- \/etc\/letsencrypt:\/etc\/letsencrypt:ro\s*$/m);
    // The ACME webroot challenge directory must be mounted read-only for zero-downtime renewal
    assert.match(dockerComposeProd, /^\s+- \/var\/www\/certbot:\/var\/www\/certbot:ro\s*$/m);
    // The reload hook must be documented (in a comment or in the deploy-hook script reference)
    assert.match(dockerComposeProd, /docker\s+exec\s+hiringwala_web\s+nginx\s+-s\s+reload/);
  });

  await t.test('5. SEC-F01 Network Isolation: deletion_worker joins worker_net and is isolated from FastAPI and Redis', () => {
    // Networks defined
    assert.match(dockerComposeProd, /proxy_net:\s*\n\s*driver:\s*bridge/);
    assert.match(dockerComposeProd, /internal_net:\s*\n\s*driver:\s*bridge\s*\n\s*internal:\s*true/);
    assert.match(dockerComposeProd, /worker_net:\s*\n\s*driver:\s*bridge/);

    // deletion_worker is on worker_net ONLY (boundary-safe extraction ignores adjacent services)
    const deletionWorkerBlock = extractComposeServiceBlock(dockerComposeProd, 'deletion_worker');
    const deletionWorkerNetworks = extractServiceNetworks(deletionWorkerBlock);
    assert.deepEqual(deletionWorkerNetworks, ['worker_net'], 'deletion_worker must attach exclusively to worker_net');
    assert.ok(!deletionWorkerNetworks.includes('proxy_net'), 'deletion_worker must NOT join proxy_net');
    assert.ok(!deletionWorkerNetworks.includes('internal_net'), 'deletion_worker must NOT join internal_net');
    assert.match(deletionWorkerBlock, /DATABASE_URL:\s*\$\{DATABASE_URL:\?DATABASE_URL must be configured\}/, 'deletion_worker must require DATABASE_URL');

    // embedding_worker preserves its intended worker_net + internal_net attachments without proxy_net
    const embeddingWorkerBlock = extractComposeServiceBlock(dockerComposeProd, 'embedding_worker');
    const embeddingWorkerNetworks = extractServiceNetworks(embeddingWorkerBlock);
    assert.ok(embeddingWorkerNetworks.includes('worker_net'), 'embedding_worker must join worker_net');
    assert.ok(embeddingWorkerNetworks.includes('internal_net'), 'embedding_worker must join internal_net');
    assert.ok(!embeddingWorkerNetworks.includes('proxy_net'), 'embedding_worker must NOT join proxy_net');
  });

  await t.test('6. SEC-01 & SEC-03: deletion_worker drops ALL Linux capabilities and forbids privilege escalation', () => {
    const workerSection = dockerComposeProd.slice(dockerComposeProd.indexOf('deletion_worker:'));
    assert.match(workerSection, /cap_drop:\s*\n\s*-\s*ALL/, 'deletion_worker must define cap_drop: [ALL]');
    assert.match(workerSection, /security_opt:\s*\n\s*-\s*no-new-privileges:true/, 'deletion_worker must define security_opt: [no-new-privileges:true]');
  });

  await t.test('7. Stage 1 Redis Authentication: Both Compose configurations enforce mandatory password and avoid CLI argument exposure', () => {
    const devCompose = fs.readFileSync(path.resolve(__dirname, '../docker-compose.yml'), 'utf8');

    // Production Compose checks
    assert.match(dockerComposeProd, /REDIS_PASSWORD:\s*\$\{REDIS_PASSWORD:\?REDIS_PASSWORD must be configured\}/, 'Prod backend must require REDIS_PASSWORD');
    assert.match(dockerComposeProd, /umask 077/, 'Prod Redis must generate config with umask 077');
    assert.match(dockerComposeProd, /requirepass \$\$REDIS_PASSWORD/, 'Prod Redis must write requirepass to config file');
    assert.match(dockerComposeProd, /exec redis-server/, 'Prod Redis must start using config file instead of CLI argument');

    // 1. Both health checks use REDISCLI_AUTH
    assert.match(dockerComposeProd, /REDISCLI_AUTH=\\?"\$\$REDIS_PASSWORD\\?"\s+redis-cli\s+ping\s+2>\/dev\/null/, 'Prod health check must use REDISCLI_AUTH');
    assert.match(devCompose, /REDISCLI_AUTH=\\?"\$\$REDIS_PASSWORD\\?"\s+redis-cli\s+ping\s+2>\/dev\/null/, 'Dev health check must use REDISCLI_AUTH');

    // 2. Neither health check uses redis-cli -a
    assert.doesNotMatch(dockerComposeProd, /redis-cli\s+-a/, 'Prod health check must not use redis-cli -a');
    assert.doesNotMatch(devCompose, /redis-cli\s+-a/, 'Dev health check must not use redis-cli -a');

    // 3. Neither Redis startup command passes the password through command-line arguments
    assert.doesNotMatch(dockerComposeProd, /redis-server[^\n]*--requirepass/, 'Prod Redis startup must not pass password through CLI arguments');
    assert.doesNotMatch(devCompose, /redis-server[^\n]*--requirepass/, 'Dev Redis startup must not pass password through CLI arguments');

    // Development Compose checks
    assert.match(devCompose, /REDIS_PASSWORD:\s*\$\{REDIS_PASSWORD:\?REDIS_PASSWORD must be configured\}/, 'Dev backend must require REDIS_PASSWORD');
    assert.match(devCompose, /umask 077/, 'Dev Redis must generate config with umask 077');
    assert.match(devCompose, /requirepass \$\$REDIS_PASSWORD/, 'Dev Redis must write requirepass to config file');
    assert.match(devCompose, /exec redis-server/, 'Dev Redis must start using config file instead of CLI argument');

    // Frontend build args separation (Native dev vs. Production Compose)
    assert.match(dockerComposeProd, /VITE_API_URL:\s*\$\{PROD_VITE_API_URL:-http:\/\/localhost\}/, 'Prod Compose must use PROD_VITE_API_URL with default http://localhost');
    assert.match(devCompose, /VITE_API_URL:\s*\$\{VITE_API_URL:-http:\/\/localhost:5000\}/, 'Dev Compose must use VITE_API_URL with default http://localhost:5000');
  });
});

test('Phase 3 Dynamic Protocol & Mixed Content Prevention — getWsUrl()', async (t) => {
  await t.test('1. Localhost HTTP development returns ws:// on port 5000', () => {
    const mockWindow = {
      location: {
        protocol: 'http:',
        host: 'localhost:5173',
        hostname: 'localhost',
      },
    };
    const url = getWsUrl('http://localhost:5000', mockWindow);
    assert.equal(url, 'ws://localhost:5000/api/ws');
  });

  await t.test('2. HTTPS production environment dynamically enforces wss: preventing Mixed Content blocks', () => {
    const mockWindow = {
      location: {
        protocol: 'https:',
        host: 'hiringwala.example.com',
        hostname: 'hiringwala.example.com',
      },
    };
    const url = getWsUrl('http://localhost:5000', mockWindow);
    assert.equal(url, 'wss://hiringwala.example.com/api/ws');
  });

  await t.test('3. Relative same-origin API configuration on HTTPS selects wss:// on current host', () => {
    const mockWindow = {
      location: {
        protocol: 'https:',
        host: 'app.hiringwala.com',
        hostname: 'app.hiringwala.com',
      },
    };
    const url = getWsUrl('', mockWindow);
    assert.equal(url, 'wss://app.hiringwala.com/api/ws');
  });

  await t.test('4. Relative same-origin API configuration on HTTP staging selects ws:// on current host', () => {
    const mockWindow = {
      location: {
        protocol: 'http:',
        host: 'staging.internal:8080',
        hostname: 'staging.internal',
      },
    };
    const url = getWsUrl('/', mockWindow);
    assert.equal(url, 'ws://staging.internal:8080/api/ws');
  });

  await t.test('5. Explicit external HTTPS API base uses wss: with specified host', () => {
    const mockWindow = {
      location: {
        protocol: 'https:',
        host: 'app.hiringwala.com',
        hostname: 'app.hiringwala.com',
      },
    };
    const url = getWsUrl('https://api.hiringwala.com', mockWindow);
    assert.equal(url, 'wss://api.hiringwala.com/api/ws');
  });

  await t.test('6. WebSocket URL never exposes credentials or tokens in query parameters', () => {
    const mockWindow = {
      location: {
        protocol: 'https:',
        host: 'hiringwala.example.com',
        hostname: 'hiringwala.example.com',
      },
    };
    const url = getWsUrl('https://api.hiringwala.com', mockWindow);
    assert.doesNotMatch(url, /[?&]token=/i);
    assert.doesNotMatch(url, /[?&]jwt=/i);
    assert.doesNotMatch(url, /[?&]auth=/i);
  });
});

test('Phase 3 Production API Routing & URL Construction — getApiUrl()', async (t) => {
  await t.test('1. API URL construction with standard server origin', () => {
    assert.equal(getApiUrl('/api/auth/register', 'http://192.168.1.100'), 'http://192.168.1.100/api/auth/register');
    assert.equal(getApiUrl('/api/candidate/profile', 'http://localhost'), 'http://localhost/api/candidate/profile');
    assert.equal(getApiUrl('/api/jobs/my', 'https://hiringwala.com'), 'https://hiringwala.com/api/jobs/my');
  });

  await t.test('2. No duplicated /api/api/ even if base URL or endpoint includes redundant /api', () => {
    // Redundant /api on base URL
    assert.equal(getApiUrl('/api/auth/login', 'http://192.168.1.100/api'), 'http://192.168.1.100/api/auth/login');
    assert.equal(getApiUrl('/api/auth/login', 'http://192.168.1.100/api/'), 'http://192.168.1.100/api/auth/login');
    assert.equal(getApiUrl('/api/auth/login', 'http://192.168.1.100/'), 'http://192.168.1.100/api/auth/login');
    // Accidental /api/api/ in endpoint
    assert.equal(getApiUrl('/api/api/candidate/profile', 'http://localhost'), 'http://localhost/api/candidate/profile');
    // Leading slash normalization
    assert.equal(getApiUrl('api/candidate/profile', 'http://localhost'), 'http://localhost/api/candidate/profile');
  });

  await t.test('3. Resume download URL construction uses exact same base URL convention', () => {
    const resumePath = '/api/resumes/res_12345/download';
    assert.equal(getApiUrl(resumePath, 'http://192.168.1.100'), 'http://192.168.1.100/api/resumes/res_12345/download');
    assert.equal(getApiUrl(resumePath, 'http://localhost'), 'http://localhost/api/resumes/res_12345/download');

    // External pre-signed URLs (e.g. Supabase Storage S3/REST) preserved intact
    const externalUrl = 'https://abcdef.supabase.co/storage/v1/object/authenticated/resumes/doc.pdf?token=exp';
    assert.equal(getApiUrl(externalUrl, 'http://192.168.1.100'), externalUrl);
  });

  await t.test('4. WebSocket URL construction handles server origins and prevents duplicated /api/api/ws', () => {
    assert.equal(getWsUrl('http://192.168.1.100'), 'ws://192.168.1.100/api/ws');
    assert.equal(getWsUrl('http://192.168.1.100/'), 'ws://192.168.1.100/api/ws');
    assert.equal(getWsUrl('http://192.168.1.100/api'), 'ws://192.168.1.100/api/ws');
    assert.equal(getWsUrl('http://192.168.1.100/api/'), 'ws://192.168.1.100/api/ws');
    assert.equal(getWsUrl('https://hiringwala.com'), 'wss://hiringwala.com/api/ws');
  });

  await t.test('5. Native development URL construction with http://localhost:5000', () => {
    assert.equal(getApiUrl('/api/auth/login', 'http://localhost:5000'), 'http://localhost:5000/api/auth/login');
    assert.equal(getApiUrl('/api/candidate/profile', 'http://localhost:5000'), 'http://localhost:5000/api/candidate/profile');
    assert.equal(getApiUrl('/api/jobs/my', 'http://localhost:5000'), 'http://localhost:5000/api/jobs/my');
    assert.equal(getWsUrl('http://localhost:5000'), 'ws://localhost:5000/api/ws');
  });
});
