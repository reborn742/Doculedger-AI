# AI Prompts and AI Use Disclosure

## Current implementation disclosure

The current verified invoice extraction implementation in `backend/app/extraction/invoice_extractor.py` uses deterministic rules and regular expressions. The current processing pipeline does **not** call Ollama or another LLM provider for invoice extraction.

Consequently:

- There is no active invoice-extraction LLM prompt to publish as part of the current implementation.
- The project must not be described as having verified LLM-based invoice extraction.
- No LLM extraction accuracy or performance result should be reported.
- The structured extraction models support evidence and extraction-method metadata, but that alone does not mean an LLM is integrated.

## AI-related components

The current prototype uses OCR for scanned document and image text recognition through Tesseract. OCR is a recognition engine, not a generative LLM.

Invoice field extraction currently uses deterministic parsing rules. Extracted values should be checked against the source document, especially where OCR text is unclear or invoice layouts differ.

## Prompt disclosure

**Active LLM prompt:** None in the current verified pipeline.

If an LLM integration is added in a future version, this document should be updated with:
1. Provider and model name/version.
2. Exact system and user prompts or prompt templates.
3. Input text preparation and truncation rules.
4. Structured output schema and parsing rules.
5. Evidence requirements and safeguards against unsupported values.
6. Timeout, retry, and failure handling.
7. Whether data is sent to an external provider or processed locally.
8. Evaluation results comparing the LLM path with the rule-based baseline.

## Human oversight

The prototype is intended to assist document review. Extracted information is not independently verified financial data. Users must compare uncertain or flagged values against the original document before relying on them.
