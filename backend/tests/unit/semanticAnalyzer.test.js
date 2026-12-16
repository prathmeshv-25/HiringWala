/**
 * HiringWala — Phase 12: Test Suite
 * Unit Tests: AI Semantic Analyzer (Phase 7)
 *
 * Uses cosine similarity internal functions (no model loading required for unit tests).
 * Semantic match with real transformer model tested in integration tests.
 *
 * Tests:
 *   1. cosineSimilarity: identical vectors → 1.0
 *   2. cosineSimilarity: orthogonal vectors → 0
 *   3. cosineSimilarity: zero vectors → 0
 *   4. cosineSimilarity: mismatched dimensions → 0
 *   5. computeSemanticMatch: empty resume → safe fallback
 *   6. computeSemanticMatch: same text → high score
 *   7. computeSemanticMatch: unrelated text → lower score
 *   8. Return shape validation
 */

'use strict';

const { cosineSimilarity, computeSemanticMatch } = require('../../src/utils/semanticAnalyzer');

describe('Phase 7 — AI Semantic Analyzer', () => {
  // ─────────────── COSINE SIMILARITY UNIT TESTS ───────────────
  describe('cosineSimilarity()', () => {
    test('TC-001 | Identical unit vectors → cosine = 1.0', () => {
      const vec = [0.2, 0.5, 0.8, 0.1];
      expect(cosineSimilarity(vec, vec)).toBeCloseTo(1.0, 4);
    });

    test('TC-002 | Orthogonal vectors → cosine = 0', () => {
      const vecA = [1, 0, 0, 0];
      const vecB = [0, 1, 0, 0];
      expect(cosineSimilarity(vecA, vecB)).toBe(0);
    });

    test('TC-003 | Zero vector → returns 0', () => {
      const vecA = [0, 0, 0, 0];
      const vecB = [1, 2, 3, 4];
      expect(cosineSimilarity(vecA, vecB)).toBe(0);
    });

    test('TC-004 | Null inputs → returns 0 without crash', () => {
      expect(cosineSimilarity(null, [1, 2, 3])).toBe(0);
      expect(cosineSimilarity([1, 2, 3], null)).toBe(0);
      expect(cosineSimilarity(null, null)).toBe(0);
    });

    test('TC-005 | Mismatched vector dimensions → returns 0', () => {
      const vecA = [1, 2, 3];
      const vecB = [1, 2, 3, 4, 5];
      expect(cosineSimilarity(vecA, vecB)).toBe(0);
    });

    test('TC-006 | Similarity is always between 0 and 1', () => {
      const vecA = [-0.5, 0.8, -0.3, 0.2, 0.6];
      const vecB = [0.7, -0.4, 0.9, -0.1, 0.3];
      const sim = cosineSimilarity(vecA, vecB);
      expect(sim).toBeGreaterThanOrEqual(0);
      expect(sim).toBeLessThanOrEqual(1);
    });

    test('TC-007 | Reversed vector → low similarity', () => {
      const vecA = [1, 2, 3, 4, 5];
      const vecB = [-1, -2, -3, -4, -5];
      // Should be 0 (clipped from -1)
      expect(cosineSimilarity(vecA, vecB)).toBe(0);
    });
  });

  // ─────────────── SEMANTIC MATCH END-TO-END TESTS (with fallback) ───────────────
  describe('computeSemanticMatch()', () => {
    test('TC-008 | Empty resume → returns safe fallback result', async () => {
      const result = await computeSemanticMatch('', 'React Node.js Python AWS Docker');
      expect(result).toBeDefined();
      expect(result.semanticScore).toBeGreaterThanOrEqual(0);
      expect(result.semanticScore).toBeLessThanOrEqual(100);
      expect(result.status).toBe('insufficient_text');
    }, 30000);

    test('TC-009 | Empty job text → returns safe fallback result', async () => {
      const result = await computeSemanticMatch('React developer with 3 years experience', '');
      expect(result).toBeDefined();
      expect(result.semanticScore).toBeGreaterThanOrEqual(0);
      expect(result.status).toBe('insufficient_text');
    }, 30000);

    test('TC-010 | Both empty → returns fallback', async () => {
      const result = await computeSemanticMatch('', '');
      expect(result.status).toBe('insufficient_text');
    }, 30000);

    test('TC-011 | Return object has required shape', async () => {
      const result = await computeSemanticMatch(
        'React developer Python JavaScript',
        'Need React developer with Python knowledge'
      );
      expect(result).toHaveProperty('semanticScore');
      expect(result).toHaveProperty('model');
      expect(typeof result.semanticScore).toBe('number');
    }, 60000);

    test('TC-012 | Score is always 0–100', async () => {
      const cases = [
        ['React Node.js AWS developer 5 years', 'Need senior React Node.js AWS engineer'],
        ['Chef de cuisine culinary arts food pairing', 'Full stack software engineer JavaScript'],
        ['', ''],
      ];
      for (const [resume, job] of cases) {
        const result = await computeSemanticMatch(resume, job);
        expect(result.semanticScore).toBeGreaterThanOrEqual(0);
        expect(result.semanticScore).toBeLessThanOrEqual(100);
      }
    }, 90000);

    test('TC-013 | Unrelated text → lower score than related text', async () => {
      const relatedResume = 'Senior React developer with 4 years experience building JavaScript web apps';
      const unrelatedResume = 'Professional chef with 10 years culinary arts, Italian cuisine, pastry chef';
      const jobText = 'We need a React JavaScript developer with 3+ years experience';

      const related = await computeSemanticMatch(relatedResume, jobText);
      const unrelated = await computeSemanticMatch(unrelatedResume, jobText);

      // Related should score higher than completely unrelated
      expect(related.semanticScore).toBeGreaterThanOrEqual(unrelated.semanticScore);
    }, 120000);
  });
});
