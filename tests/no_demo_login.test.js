import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

function readSrc(relPath) {
  return fs.readFileSync(path.resolve(process.cwd(), relPath), 'utf8');
}

test('Frontend authentication and login pages contain zero demo-login flows or bypasses', () => {
  const authCtx = readSrc('src/context/AuthContext.jsx');
  const candidateLogin = readSrc('src/pages/CandidateLogin.jsx');
  const hrLogin = readSrc('src/pages/HRLogin.jsx');

  for (const [name, content] of [
    ['AuthContext.jsx', authCtx],
    ['CandidateLogin.jsx', candidateLogin],
    ['HRLogin.jsx', hrLogin],
  ]) {
    assert.doesNotMatch(content, /demo-login/i, `${name} must not call demo-login`);
    assert.doesNotMatch(content, /\bdemoLogin\b/, `${name} must not define or expose demoLogin`);
    assert.doesNotMatch(content, /1-Click Demo/i, `${name} must not contain 1-Click Demo UI`);
    assert.doesNotMatch(content, /handleDemoSignIn/i, `${name} must not contain handleDemoSignIn`);
    assert.doesNotMatch(content, /Candidate Demo|HR Recruiter Demo/i, `${name} must not render demo buttons`);
  }
  assert.doesNotMatch(authCtx, /Password@123/, 'AuthContext.jsx must not embed default fallback passwords');

  // Standard authentication flows remain intact
  assert.match(authCtx, /\/api\/auth\/login/);
  assert.match(authCtx, /\/api\/auth\/register/);
  assert.match(candidateLogin, /await login\(email\.trim\(\), password\)/);
  assert.match(hrLogin, /await login\(email\.trim\(\), password\)/);
});
