const pdfParse = require('pdf-parse');

/**
 * Extract raw text and metadata from a PDF buffer.
 *
 * @param {Buffer} dataBuffer - The PDF file buffer
 * @returns {Promise<{ text: string, numPages: number, info: object }>}
 */
async function extractTextFromPDF(dataBuffer) {
  if (!dataBuffer || !Buffer.isBuffer(dataBuffer)) {
    throw new Error('Invalid input: Expected a Buffer containing PDF data.');
  }

  try {
    const parsed = await pdfParse(dataBuffer);
    const cleanText = (parsed.text || '')
      .replace(/\r\n/g, '\n')
      .replace(/\r/g, '\n')
      .replace(/\n{3,}/g, '\n\n')
      .trim();

    return {
      text: cleanText,
      numPages: parsed.numpages || 1,
      info: parsed.info || {},
    };
  } catch (err) {
    throw new Error(`PDF text extraction failed: ${err.message}`);
  }
}

module.exports = { extractTextFromPDF };
