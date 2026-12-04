# AI Prompts and AI-Assistance Disclosure

## 1. AI inside the product

| Component | Type | Notes |
|---|---|---|
| Tesseract OCR | Recognition engine (not generative) | Scanned PDFs and images |
| Rule-based extractor | Deterministic regex/heuristics | Always runs; baseline and fallback |
| Gemini (optional) | LLM, `gemini-2.5-flash` by default | Used only when `GEMINI_API_KEY` is set |
| FastEmbed `paraphrase-multilingual-MiniLM-L12-v2` | Local embedding model | Semantic search; runs on the machine |

### LLM extraction: safeguards

- Temperature 0, JSON-only response, input truncated to `LLM_MAX_INPUT_CHARS` (default 60,000 characters).
- Each returned value is checked against the source text. Values that cannot be found there are discarded, so a missing field stays `null` instead of being invented.
- If the LLM and the rules disagree, the field is added to `uncertain_fields` for manual review.
- Timeout, HTTP 429 or invalid JSON: the rule-based result is used and a warning is recorded.
- Data privacy: with a key set, document text is sent to Google's API. Without a key nothing leaves the machine.
- Evaluation: the reported metrics are for rules-only mode. LLM-path metrics are produced only if the evaluation is run with a key set.

### System prompt (exact)

```text
You extract structured data from business invoices. Use ONLY information that is explicitly present in the document text. If a field is missing or unclear, return null. Never guess, infer, calculate or invent values. Copy numbers exactly as printed (digits only, use '.' as the decimal separator, no currency symbols or thousands separators). Dates must be ISO format YYYY-MM-DD. Currency must be an ISO 4217 code only if the code or symbol is printed in the document. Respond with a single JSON object and nothing else.
```

### User prompt template (exact)

```text
Extract these fields from the invoice text below.
JSON schema:
{
  "invoice_number": string|null,
  "invoice_date": string|null,
  "supplier_name": string|null,
  "customer_name": string|null,
  "subtotal": number|null,
  "tax": number|null,
  "total": number|null,
  "currency": string|null,
  "line_items": [{"description": string|null, "quantity": number|null, "unit_price": number|null, "amount": number|null}]
}

INVOICE TEXT:
<<<
{text}
>>>
```

## 2. AI-assisted development disclosure

This project was developed with the assistance of AI chat assistants (Claude by Anthropic, and Google AI Studio for earlier iterations). The assistants helped with:

- Code generation and refactoring (extraction, validation, API, job worker, security middleware, frontend).
- Test writing, including regression tests for bugs found by the evaluation.
- Evaluation design and the synthetic dataset generator.
- Documentation drafting.

All generated code was run locally by the author, and the test suite and evaluation results in this repository come from those runs. The author is responsible for the submission.

## 3. Human oversight

Extracted data is not independently verified financial data. Records with missing, uncertain or inconsistent values are flagged for manual review, and users can correct values in the interface. Compare flagged values with the original document before relying on them.
