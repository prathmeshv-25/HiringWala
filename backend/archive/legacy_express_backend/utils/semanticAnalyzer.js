/**
 * HiringWala — Phase 7: AI Semantic Matching System
 *
 * Pretrained Model: all-MiniLM-L6-v2 (Sentence Transformer)
 * Workflow:
 *   Job Description/Requirements ──> Sentence Transformer ──> Job Embedding Vector (384d)
 *                                                                    │
 *                                                              Cosine Similarity
 *                                                                    │
 *   Resume Extracted Text       ──> Sentence Transformer ──> Resume Embedding Vector (384d)
 */

let pipelineFn = null;
let extractorPromise = null;

// Initialize ONNX Transformers pipeline lazily
async function getExtractor() {
  if (!extractorPromise) {
    extractorPromise = (async () => {
      try {
        const { pipeline } = await import('@xenova/transformers');
        pipelineFn = await pipeline('feature-extraction', 'Xenova/all-MiniLM-L6-v2', {
          quantized: true,
        });
        console.log('🤖 [Semantic AI] Pretrained Model Loaded: Xenova/all-MiniLM-L6-v2 (ONNX)');
        return pipelineFn;
      } catch (err) {
        console.warn('⚠️ [Semantic AI] Model auto-loader notice:', err.message);
        return null;
      }
    })();
  }
  return extractorPromise;
}

/**
 * Compute Cosine Similarity between two 1D numerical vectors
 */
function cosineSimilarity(vecA, vecB) {
  if (!vecA || !vecB || vecA.length !== vecB.length || vecA.length === 0) {
    return 0;
  }
  let dotProduct = 0;
  let normA = 0;
  let normB = 0;

  for (let i = 0; i < vecA.length; i++) {
    const a = vecA[i];
    const b = vecB[i];
    dotProduct += a * b;
    normA += a * a;
    normB += b * b;
  }

  if (normA === 0 || normB === 0) return 0;
  const sim = dotProduct / (Math.sqrt(normA) * Math.sqrt(normB));
  // Bound strictly between 0 and 1
  return Math.max(0, Math.min(1, sim));
}

/**
 * Mean pooling to convert token-level embeddings into a 1D sentence embedding vector
 */
function meanPooling(output) {
  const tensor = output.data;
  const dims = output.dims; // e.g. [1, numTokens, 384]
  if (!dims || dims.length !== 3) {
    return Array.from(tensor.slice(0, 384));
  }

  const numTokens = dims[1];
  const vectorDim = dims[2];
  const vector = new Float32Array(vectorDim);

  for (let t = 0; t < numTokens; t++) {
    const offset = t * vectorDim;
    for (let d = 0; d < vectorDim; d++) {
      vector[d] += tensor[offset + d];
    }
  }

  for (let d = 0; d < vectorDim; d++) {
    vector[d] /= numTokens;
  }

  return Array.from(vector);
}

/**
 * Fast Lightweight N-Gram Cosine Vector Fallback
 * Used if ONNX transformer model is still loading or unavailable
 */
function fallbackVectorSimilarity(textA, textB) {
  const tokenize = (txt) => {
    return (txt || '')
      .toLowerCase()
      .replace(/[^a-z0-9\s]/g, ' ')
      .split(/\s+/)
      .filter((w) => w.length > 2);
  };

  const tokensA = tokenize(textA);
  const tokensB = tokenize(textB);

  if (!tokensA.length || !tokensB.length) return 0.5;

  const vocabulary = Array.from(new Set([...tokensA, ...tokensB]));
  const freqA = {};
  const freqB = {};

  tokensA.forEach((w) => { freqA[w] = (freqA[w] || 0) + 1; });
  tokensB.forEach((w) => { freqB[w] = (freqB[w] || 0) + 1; });

  const vecA = vocabulary.map((w) => freqA[w] || 0);
  const vecB = vocabulary.map((w) => freqB[w] || 0);

  return cosineSimilarity(vecA, vecB);
}

/**
 * Extract vector embedding for a given text snippet using Sentence Transformer
 */
async function generateEmbedding(text) {
  const cleanText = (text || '').trim().slice(0, 2000); // truncate for speed
  if (!cleanText) return null;

  try {
    const extractor = await getExtractor();
    if (extractor) {
      const output = await extractor(cleanText, { pooling: 'mean', normalize: true });
      return meanPooling(output);
    }
  } catch (err) {
    console.warn('⚠️ [Semantic AI] Transformer inference warning:', err.message);
  }
  return null;
}

/**
 * Compute AI Semantic Match score between Resume Text and Job Description
 *
 * @param {string} resumeText - Extracted text from candidate PDF resume
 * @param {string} jobText - Full job description & skills required
 * @returns {Promise<Object>} Semantic match result with cosine similarity percentage
 */
async function computeSemanticMatch(resumeText, jobText) {
  const cleanResume = (resumeText || '').trim();
  const cleanJob = (jobText || '').trim();

  if (!cleanResume || !cleanJob) {
    return {
      semanticScore: 50,
      cosineSimilarity: 0.5,
      model: 'all-MiniLM-L6-v2',
      vectorDim: 384,
      status: 'insufficient_text',
    };
  }

  // Generate embeddings for both
  const [resumeVec, jobVec] = await Promise.all([
    generateEmbedding(cleanResume),
    generateEmbedding(cleanJob),
  ]);

  let sim = 0;
  let isTransformer = false;

  if (resumeVec && jobVec) {
    sim = cosineSimilarity(resumeVec, jobVec);
    isTransformer = true;
  } else {
    // Fallback vector similarity
    sim = fallbackVectorSimilarity(cleanResume, cleanJob);
  }

  // Convert raw cosine similarity (0 to 1) into percentage score (0% to 100%)
  // For all-MiniLM-L6-v2, typical semantic overlap ranges from 0.25 to 0.85
  // Rescale range [0.20, 0.85] -> [30%, 98%] for realistic UI presentation
  let scaledScore = Math.round(sim * 100);
  if (isTransformer) {
    const minRange = 0.20;
    const maxRange = 0.85;
    const normalized = Math.max(0, Math.min(1, (sim - minRange) / (maxRange - minRange)));
    scaledScore = Math.round(30 + normalized * 68);
  }

  return {
    semanticScore: scaledScore,
    rawCosineSimilarity: Number(sim.toFixed(4)),
    model: 'all-MiniLM-L6-v2',
    vectorDim: isTransformer ? 384 : 'fallback_ngram',
    isTransformerModel: isTransformer,
  };
}

module.exports = {
  generateEmbedding,
  cosineSimilarity,
  computeSemanticMatch,
};
