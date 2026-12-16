import test from 'node:test';
import assert from 'node:assert/strict';
import { formatSalary, formatSalaryRange, parseSalaryRange, toLakhs } from '../src/utils/helpers.js';

test('Salary Formatting — LPA and L Conversion for Improved UX', async (t) => {
  await t.test('1. toLakhs correctly converts numbers >= 100000 into lakhs', () => {
    assert.equal(toLakhs(1000000), 10);
    assert.equal(toLakhs(100000), 1);
    assert.equal(toLakhs(1800000), 18);
    assert.equal(toLakhs(1250000), 12.5);
  });

  await t.test('2. toLakhs preserves numbers that are already in LPA (< 1000)', () => {
    assert.equal(toLakhs(12), 12);
    assert.equal(toLakhs(18.5), 18.5);
  });

  await t.test('3. toLakhs converts raw numeric strings and comma-formatted strings', () => {
    assert.equal(toLakhs('1000000'), 10);
    assert.equal(toLakhs('12,00,000'), 12);
    assert.equal(toLakhs('₹16,00,000 PA'), 16);
    assert.equal(toLakhs('14 LPA'), 14);
    assert.equal(toLakhs('₹18.5 LPA'), 18.5);
  });

  await t.test('4. formatSalary formats raw numbers and strings into clean LPA format', () => {
    assert.equal(formatSalary(1000000), '₹10 LPA');
    assert.equal(formatSalary(100000), '₹1 LPA');
    assert.equal(formatSalary('12,00,000'), '₹12 LPA');
    assert.equal(formatSalary('₹16,00,000 PA'), '₹16 LPA');
    assert.equal(formatSalary(18), '₹18 LPA');
    assert.equal(formatSalary('12 LPA'), '₹12 LPA');
    assert.equal(formatSalary('₹12 LPA'), '₹12 LPA');
    assert.equal(formatSalary(null), '—');
    assert.equal(formatSalary(''), '—');
  });

  await t.test('5. formatSalaryRange formats salary ranges using LPA format instead of raw digits', () => {
    assert.equal(formatSalaryRange(800000, 1500000), '₹8 - ₹15 LPA');
    assert.equal(formatSalaryRange(1000000, 2000000), '₹10 - ₹20 LPA');
    assert.equal(formatSalaryRange(1800000, 2400000), '₹18 - ₹24 LPA');
    assert.equal(formatSalaryRange(8, 15), '₹8 - ₹15 LPA');
    assert.equal(formatSalaryRange('800000', '1500000'), '₹8 - ₹15 LPA');
    assert.equal(formatSalaryRange(1800000, null), '₹18 LPA');
    assert.equal(formatSalaryRange(null, 1800000), 'Up to ₹18 LPA');
    assert.equal(formatSalaryRange(null, null), 'Competitive');
  });

  await t.test('6. parseSalaryRange parses various HR inputs correctly into salaryMin and salaryMax', () => {
    assert.deepEqual(parseSalaryRange('₹18 - ₹25 LPA'), { salaryMin: 1800000, salaryMax: 2500000 });
    assert.deepEqual(parseSalaryRange('18 - 25 LPA'), { salaryMin: 1800000, salaryMax: 2500000 });
    assert.deepEqual(parseSalaryRange('18-25'), { salaryMin: 1800000, salaryMax: 2500000 });
    assert.deepEqual(parseSalaryRange('18 to 25'), { salaryMin: 1800000, salaryMax: 2500000 });
    assert.deepEqual(parseSalaryRange('12 LPA'), { salaryMin: 1200000, salaryMax: 1200000 });
    assert.deepEqual(parseSalaryRange('₹12 LPA'), { salaryMin: 1200000, salaryMax: 1200000 });
    assert.deepEqual(parseSalaryRange('3.5 - 5.5 LPA'), { salaryMin: 350000, salaryMax: 550000 });
    assert.deepEqual(parseSalaryRange('1800000 - 2500000'), { salaryMin: 1800000, salaryMax: 2500000 });
    assert.deepEqual(parseSalaryRange('Up to 20 LPA'), { salaryMin: null, salaryMax: 2000000 });
    assert.deepEqual(parseSalaryRange('Competitive'), { salaryMin: null, salaryMax: null });
    assert.deepEqual(parseSalaryRange(''), { salaryMin: null, salaryMax: null });
    assert.deepEqual(parseSalaryRange(null), { salaryMin: null, salaryMax: null });
    assert.deepEqual(parseSalaryRange(18, 25), { salaryMin: 1800000, salaryMax: 2500000 });
  });
});
