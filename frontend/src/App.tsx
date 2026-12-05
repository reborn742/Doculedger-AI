
import { useCallback, useEffect, useMemo, useState } from "react";
import "./App.css";
import VerificationResult from "./VerificationResult";

type Attempt = {
  id: number;
  attempt_number: number;
  status: string;
  error_message?: string | null;
  started_at?: string | null;
  completed_at?: string | null;
};

type DocumentItem = {
  id: number;
  filename: string;
  file_size: number;
  mime_type?: string | null;
  status: string;
  created_at?: string;
  updated_at?: string;
  latest_attempt?: Attempt | null;
  search_score?: number;
};

type ValidationIssue = {
  id: number;
  code: string;
  severity: string;
  field_name?: string | null;
  message: string;
  requires_review: boolean;
};

type Extraction = {
  source_filename?: string;
  invoice?: Record<string, unknown>;
  evidence?: Array<{
    field_name: string;
    source_text: string;
    confidence?: number | null;
    extraction_method?: string;
  }>;
  missing_fields?: string[];
  uncertain_fields?: string[];
  warnings?: string[];
};

type DocumentResult = {
  document: DocumentItem;
  result: {
    invoice_record_id: number;
    extraction: Extraction;
    validation_issues: ValidationIssue[];
    extracted_text?: string | null;
  } | null;
};

type SearchResponse = {
  total: number;
  limit: number;
  offset: number;
  documents: Array<DocumentItem & { search_score?: number }>;
  mode?: string;
};

const invoiceFields = [
  { key: "invoice_number", label: "Invoice number", type: "text" },
  { key: "invoice_date", label: "Invoice date", type: "text" },
  { key: "supplier_name", label: "Supplier", type: "text" },
  { key: "customer_name", label: "Customer", type: "text" },
  { key: "subtotal", label: "Subtotal", type: "number" },
  { key: "tax", label: "Tax", type: "number" },
  { key: "total", label: "Total", type: "number" },
  { key: "currency", label: "Currency", type: "text" },
] as const;

// _formatAmount: show money with at least 2 decimals (199.20, not 199.2).
function formatAmount(value: unknown) {
  const text = String(value);
  const number = Number(text);

  if (!Number.isFinite(number)) return text;

  const decimals = (text.split(".")[1] ?? "").length;

  return number.toFixed(Math.max(2, decimals));
}

function formatDocumentId(id: number) {
  return `DOC-${String(id).padStart(5, "0")}`;
}

function formatDate(value?: string | null) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
}

function formatBytes(bytes: number) {
  if (!bytes) return "—";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function titleCase(value: string) {
  return value.replaceAll("_", " ").replace(/\b\w/g, (char) => char.toUpperCase());
}

async function apiRequest<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch(path, options);
  const contentType = response.headers.get("content-type") ?? "";
  const body = contentType.includes("application/json")
    ? await response.json()
    : await response.text();

  if (!response.ok) {
    const message =
      typeof body === "object" && body !== null && "detail" in body
        ? String(body.detail)
        : typeof body === "string"
          ? body
          : `Request failed (${response.status})`;
    throw new Error(message);
  }

  return body as T;
}

function StatusPill({ status }: { status: string }) {
  return (
    <span className={`status-pill status-${status.toLowerCase()}`}>
      <span className="status-dot" />
      {titleCase(status)}
    </span>
  );
}

function App() {
  const [documents, setDocuments] = useState<DocumentItem[]>([]);
  const [totalDocuments, setTotalDocuments] = useState(0);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [detail, setDetail] = useState<DocumentResult | null>(null);

  const [query, setQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [supplierFilter, setSupplierFilter] = useState("");
  const [invoiceFilter, setInvoiceFilter] = useState("");
  const [searchMode, setSearchMode] = useState("keyword");

  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);
  const [uploading, setUploading] = useState(false);
  const [uploadMessage, setUploadMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [deletingId, setDeletingId] = useState<number | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [saveResult, setSaveResult] = useState<{ ok: boolean; text: string } | null>(null);

  const [draft, setDraft] = useState<Record<string, string>>({});
  const [lineItemsDraft, setLineItemsDraft] = useState("[]");
  const [verifyFirst, setVerifyFirst] = useState("");
  const [verifySecond, setVerifySecond] = useState("");
  const [verification, setVerification] = useState<Record<string, unknown> | null>(null);

  const selectedDocument = useMemo(
    () => documents.find((item) => item.id === selectedId) ?? null,
    [documents, selectedId],
  );

  const loadDocuments = useCallback(async () => {
    const params = new URLSearchParams();
    params.set("limit", "100");
    params.set("mode", searchMode);
    if (query.trim()) params.set("q", query.trim());
    if (statusFilter) params.set("status", statusFilter);
    if (supplierFilter.trim()) params.set("supplier", supplierFilter.trim());
    if (invoiceFilter.trim()) params.set("invoice_number", invoiceFilter.trim());

    const data = await apiRequest<SearchResponse>(
      `/api/documents/search?${params.toString()}`,
    );
    setDocuments(data.documents);
    setTotalDocuments(data.total);
  }, [query, statusFilter, supplierFilter, invoiceFilter, searchMode]);

  const loadDetail = useCallback(async (documentId: number) => {
    const data = await apiRequest<DocumentResult>(
      `/api/documents/${documentId}/results`,
    );
    setDetail(data);

    const invoice = data.result?.extraction?.invoice ?? {};
    const nextDraft: Record<string, string> = {};

    for (const field of invoiceFields) {
      const value = invoice[field.key];
      nextDraft[field.key] =
        value === null || value === undefined || value === ""
          ? ""
          : field.type === "number"
            ? formatAmount(value)
            : String(value);
    }

    setDraft(nextDraft);
    setLineItemsDraft(JSON.stringify(invoice.line_items ?? [], null, 2));
  }, []);

  useEffect(() => {
    let active = true;

    Promise.resolve()
      .then(() => loadDocuments())
      .catch((err: unknown) => {
        if (active) {
          setError(err instanceof Error ? err.message : "Could not load documents.");
        }
      });

    return () => {
      active = false;
    };
  }, [loadDocuments]);

  useEffect(() => {
    if (selectedId === null) return;

    let active = true;

    Promise.resolve()
      .then(() => loadDetail(selectedId))
      .catch((err: unknown) => {
        if (active) {
          setError(err instanceof Error ? err.message : "Could not load document details.");
        }
      });

    return () => {
      active = false;
    };
  }, [selectedId, loadDetail]);

  const hasPendingDocuments = documents.some((item) =>
    ["queued", "processing"].includes(item.status.toLowerCase()),
  );

  useEffect(() => {
    if (!hasPendingDocuments) return;

    const timer = window.setInterval(() => {
      void loadDocuments().catch(() => undefined);
      if (selectedId !== null) {
        void loadDetail(selectedId).catch(() => undefined);
      }
    }, 2500);

    return () => window.clearInterval(timer);
  }, [hasPendingDocuments, loadDocuments, loadDetail, selectedId]);

  async function handleUpload() {
    if (selectedFiles.length === 0) {
      setError("Choose one or more files first.");
      return;
    }

    setUploading(true);
    setError("");
    setNotice("");
    setUploadMessage("");

    try {
      const form = new FormData();
      selectedFiles.forEach((file) => form.append("files", file));

      const response = await apiRequest<{
        uploaded_count: number;
        rejected_or_duplicate_count: number;
        documents: Array<{
          document_id?: number;
          id?: number;
          filename: string;
          status: string;
          errors?: string[];
        }>;
      }>("/api/documents/upload", {
        method: "POST",
        body: form,
      });

      const queued = response.documents.filter((item) => item.status === "queued");
      const rejected = response.documents.filter((item) => item.status !== "queued");

      setUploadMessage(
        `${response.uploaded_count} accepted for processing · ${response.rejected_or_duplicate_count} rejected or duplicate`,
      );

      if (rejected.length) {
        setNotice(
          rejected
            .map((item) => `${item.filename}: ${item.errors?.join(", ") ?? item.status}`)
            .join(" | "),
        );
      }

      setSelectedFiles([]);
      const input = document.getElementById("file-input") as HTMLInputElement | null;
      if (input) input.value = "";

      await loadDocuments();

      const firstId = queued[0]?.document_id ?? queued[0]?.id;
      if (firstId) setSelectedId(firstId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed.");
    } finally {
      setUploading(false);
    }
  }

  async function handleDelete(document: DocumentItem) {
    const documentLabel = `${formatDocumentId(document.id)} — ${document.filename}`;

    const confirmed = window.confirm(
      `Permanently delete ${documentLabel}?\n\nThis will also delete its processing history, extracted invoice data, validation issues, and stored original file. This action cannot be undone.`,
    );

    if (!confirmed) return;

    setDeletingId(document.id);
    setError("");
    setNotice("");

    try {
      const result = await apiRequest<{
        document_id: number;
        status: string;
        file_deleted: boolean;
        warning?: string | null;
      }>(`/api/documents/${document.id}`, {
        method: "DELETE",
      });

      if (selectedId === document.id) {
        setSelectedId(null);
        setDetail(null);
        setDraft({});
        setLineItemsDraft("[]");
      }

      await loadDocuments();

      if (result.warning) {
        setNotice(result.warning);
      } else if (result.file_deleted) {
        setNotice(`${formatDocumentId(document.id)} was permanently deleted.`);
      } else {
        setNotice(
          `${formatDocumentId(document.id)} was deleted from the document register.`,
        );
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not delete the document.");
    } finally {
      setDeletingId(null);
    }
  }

  async function handleReprocess() {
    if (!selectedId) return;

    setBusy(true);
    setError("");
    setNotice("");

    try {
      await apiRequest(`/api/documents/${selectedId}/reprocess`, {
        method: "POST",
      });
      setNotice("Reprocessing has been scheduled.");
      await loadDocuments();
      await loadDetail(selectedId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not schedule reprocessing.");
    } finally {
      setBusy(false);
    }
  }

  async function handleCorrection() {
    if (!selectedId) return;

    setBusy(true);
    setError("");
    setNotice("");

    setSaveResult(null);

    try {
      const payload: Record<string, unknown> = {};

      for (const field of invoiceFields) {
        const value = draft[field.key]?.trim() ?? "";

        if (field.type === "number") {
          payload[field.key] = value === "" ? null : Number(value);

          if (value !== "" && !Number.isFinite(Number(value))) {
            throw new Error(`${field.label} must be a valid number.`);
          }
        } else {
          payload[field.key] = value === "" ? null : value;
        }
      }

      let parsedLineItems: unknown;

      try {
        parsedLineItems = JSON.parse(lineItemsDraft);
      } catch {
        throw new Error("Line items must contain valid JSON.");
      }

      if (!Array.isArray(parsedLineItems)) {
        throw new Error("Line items must be a JSON array.");
      }

      payload.line_items = parsedLineItems;

      const saved = await apiRequest<{
        duplicate_invoice_detected?: boolean;
        validation?: { requires_review?: boolean; issues?: { message: string }[] };
      }>(`/api/documents/${selectedId}/corrections`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });

      const remaining = saved.validation?.issues ?? [];
      const resultText = saved.validation?.requires_review
        ? `Saved. Still needs review: ${remaining.length} issue(s) remaining - ` +
          remaining.map((issue) => issue.message).join(" | ")
        : saved.duplicate_invoice_detected
          ? "Saved. Validation checks passed, but another document has the same supplier and " +
            "invoice number (duplicate), so this one stays in review. Delete the duplicate " +
            "document, or change the invoice number if they are different invoices."
          : "Saved. All validation checks passed.";

      setSaveResult({ ok: true, text: resultText });
      setNotice("Corrections saved and validation rerun.");
      await loadDocuments();
      await loadDetail(selectedId);
    } catch (err) {
      const message = err instanceof Error ? err.message : "Could not save corrections.";
      setSaveResult({ ok: false, text: message });
      setError(message);
    } finally {
      setBusy(false);
    }
  }

  async function handleVerify() {
    if (!verifyFirst || !verifySecond) {
      setError("Enter two document IDs to compare.");
      return;
    }

    setBusy(true);
    setError("");
    setVerification(null);

    try {
      const result = await apiRequest<Record<string, unknown>>(
        "/api/documents/verify",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            first_document_id: Number(verifyFirst),
            second_document_id: Number(verifySecond),
          }),
        },
      );

      setVerification(result);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Verification failed.");
    } finally {
      setBusy(false);
    }
  }

  const issues = detail?.result?.validation_issues ?? [];
  const extraction = detail?.result?.extraction;
  const evidence = extraction?.evidence ?? [];

  const currentDetail =
    detail?.document.id === selectedId ? detail : null;

  const pendingCount = documents.filter((item) =>
    ["queued", "processing"].includes(item.status.toLowerCase()),
  ).length;
  const reviewCount = documents.filter((item) => item.status === "needs_review").length;
  const completedCount = documents.filter((item) => item.status === "completed").length;

  return (
    <main className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark">D</div>
          <div>
            <div className="brand-name">DocuLedger</div>
            <div className="brand-caption">DOCUMENT INTELLIGENCE</div>
          </div>
        </div>

        <div className="sidebar-label">WORKSPACE</div>
        <a className="nav-item active" href="#overview"><span>▦</span> Overview</a>
        <a className="nav-item" href="#documents"><span>▤</span> Documents</a>
        <a className="nav-item" href="#verification"><span>⇄</span> Cross verification</a>

        <div className="sidebar-bottom">
          <div className="connection-indicator"><span /> API workspace</div>
          <div className="sidebar-footnote">Local document processing<br />Reviewer workspace · v1.0</div>
        </div>
      </aside>

      <section className="main-area">
        <header className="topbar">
          <div>
            <div className="eyebrow">DOCUMENT OPERATIONS</div>
            <h1>Overview</h1>
          </div>
          <div className="topbar-right">
            <span className="live-indicator"><span /> Live workspace</span>
            <button className="button button-secondary" onClick={() => void loadDocuments()}>
              ↻ Refresh
            </button>
          </div>
        </header>

        <div className="content">
          {error && (
            <div className="alert alert-error">
              <span>{error}</span>
              <button onClick={() => setError("")}>Dismiss</button>
            </div>
          )}
          {notice && <div className="alert alert-success">{notice}</div>}

          <section id="overview" className="stats-grid">
            <div className="stat-card">
              <div className="stat-label">Total documents</div>
              <div className="stat-value">{totalDocuments}</div>
              <div className="stat-foot">Matching current filters</div>
            </div>
            <div className="stat-card">
              <div className="stat-label">Completed</div>
              <div className="stat-value">{completedCount}</div>
              <div className="stat-foot">Successfully processed</div>
            </div>
            <div className="stat-card">
              <div className="stat-label">In progress</div>
              <div className="stat-value">{pendingCount}</div>
              <div className="stat-foot">Queued or processing</div>
            </div>
            <div className="stat-card">
              <div className="stat-label">Needs review</div>
              <div className="stat-value">{reviewCount}</div>
              <div className="stat-foot">Require reviewer attention</div>
            </div>
          </section>

          <section className="panel upload-panel">
            <div className="panel-heading">
              <div>
                <div className="eyebrow">INGESTION</div>
                <h2>Upload documents</h2>
                <p>Upload invoices, scanned PDFs, images, and spreadsheets.</p>
              </div>
              <div className="upload-icon">↑</div>
            </div>

            <div className="upload-controls">
              <label className="file-picker" htmlFor="file-input">
                <span className="file-picker-icon">＋</span>
                <span>
                  <strong>{selectedFiles.length ? `${selectedFiles.length} file(s) selected` : "Choose documents"}</strong>
                  <small>PDF · JPG · PNG · TIFF · XLSX · XLS · CSV</small>
                </span>
                <input
                  id="file-input"
                  type="file"
                  multiple
                  accept=".pdf,.jpg,.jpeg,.png,.tif,.tiff,.xlsx,.xls,.csv"
                  onChange={(event) => setSelectedFiles(Array.from(event.target.files ?? []))}
                />
              </label>
              <button
                className="button button-primary"
                onClick={() => void handleUpload()}
                disabled={uploading || selectedFiles.length === 0}
              >
                {uploading ? "Uploading…" : "Upload & process"}
              </button>
            </div>

            {selectedFiles.length > 0 && (
              <div className="selected-files">
                {selectedFiles.map((file) => (
                  <span key={`${file.name}-${file.size}`}>{file.name} · {formatBytes(file.size)}</span>
                ))}
              </div>
            )}
            {uploadMessage && <div className="inline-message">{uploadMessage}</div>}
          </section>

          <section id="documents" className="panel documents-panel">
            <div className="panel-heading documents-heading">
              <div>
                <div className="eyebrow">DOCUMENT REGISTER</div>
                <h2>Document history</h2>
                <p>Search, inspect, correct, and reprocess submitted documents.</p>
              </div>
              <span className="record-count">{totalDocuments} records</span>
            </div>

            <form
              className="filters"
              onSubmit={(event) => {
                event.preventDefault();
                void loadDocuments().catch((err: unknown) =>
                  setError(err instanceof Error ? err.message : "Search failed."),
                );
              }}
            >
              <input
                aria-label="Search documents"
                placeholder={searchMode === "keyword" ? "Search filename, text, supplier, invoice…" : "Describe what you are looking for…"}
                value={query}
                onChange={(event) => setQuery(event.target.value)}
              />
              <select
                aria-label="Search mode"
                value={searchMode}
                onChange={(event) => setSearchMode(event.target.value)}
              >
                <option value="keyword">Keyword search</option>
                <option value="semantic">Semantic search</option>
                <option value="hybrid">Hybrid search</option>
              </select>
              <input
                aria-label="Filter by supplier"
                placeholder="Supplier"
                value={supplierFilter}
                onChange={(event) => setSupplierFilter(event.target.value)}
              />
              <input
                aria-label="Filter by invoice number"
                placeholder="Invoice no."
                value={invoiceFilter}
                onChange={(event) => setInvoiceFilter(event.target.value)}
              />
              <select
                aria-label="Filter by status"
                value={statusFilter}
                onChange={(event) => setStatusFilter(event.target.value)}
              >
                <option value="">All statuses</option>
                <option value="queued">Queued</option>
                <option value="processing">Processing</option>
                <option value="completed">Completed</option>
                <option value="needs_review">Needs review</option>
                <option value="failed">Failed</option>
              </select>
              <button className="button button-primary" type="submit">Search</button>
            </form>

            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Document ID</th>
                    <th>Document</th>
                    <th>Uploaded</th>
                    <th>Size</th>
                    <th>Status</th>
                    <th>Attempt</th>
                    <th>Relevance</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {documents.map((item) => (
                    <tr
                      key={item.id}
                      className={selectedId === item.id ? "selected-row" : ""}
                      onClick={() => setSelectedId(item.id)}
                    >
                      <td>
                        <strong className="document-id">{formatDocumentId(item.id)}</strong>
                      </td>
                      <td>
                        <div className="document-name">
                          <span className="file-type">{item.filename.split(".").pop()?.toUpperCase().slice(0, 4)}</span>
                          <span>
                            <strong>{item.filename}</strong>
                          </span>
                        </div>
                      </td>
                      <td>{formatDate(item.created_at)}</td>
                      <td>{formatBytes(item.file_size)}</td>
                      <td><StatusPill status={item.status} /></td>
                      <td>{item.latest_attempt?.attempt_number ?? "—"}</td>
                      <td>{typeof item.search_score === "number" ? item.search_score.toFixed(3) : "—"}</td>
                      <td>
                        <div style={{ display: "flex", alignItems: "center", gap: "12px" }}>
                          <button
                            className="text-button"
                            onClick={(event) => {
                              event.stopPropagation();
                              setSelectedId(item.id);
                            }}
                          >
                            Review →
                          </button>
                          <button
                            className="text-button"
                            style={{ color: "#b42318" }}
                            disabled={deletingId !== null}
                            onClick={(event) => {
                              event.stopPropagation();
                              void handleDelete(item);
                            }}
                          >
                            {deletingId === item.id ? "Deleting…" : "Delete"}
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                  {documents.length === 0 && (
                    <tr>
                      <td colSpan={8} className="empty-state">
                        No documents found. Upload a document or adjust your search.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </section>

          {selectedDocument && (
            <section className="panel review-panel">
              <div className="panel-heading review-heading">
                <div>
                  <div className="eyebrow">
                    REVIEW WORKSPACE · {formatDocumentId(selectedDocument.id)}
                  </div>
                  <h2>{selectedDocument.filename}</h2>
                  <p>{formatBytes(selectedDocument.file_size)} · Added {formatDate(selectedDocument.created_at)}</p>
                </div>
                <div className="review-actions">
                  <StatusPill status={selectedDocument.status} />
                  <button
                    className="button button-secondary"
                    disabled={busy || selectedDocument.status === "processing"}
                    onClick={() => void handleReprocess()}
                  >
                    ↻ Reprocess
                  </button>
                </div>
              </div>

              {!currentDetail?.result ? (
                <div className="empty-review">
                  <div className="empty-review-icon">◷</div>
                  <strong>Results are not available yet</strong>
                  <span>
                    {selectedDocument.latest_attempt?.error_message ??
                      "The document may still be queued or processing. This panel refreshes automatically."}
                  </span>
                </div>
              ) : (
                <>
                  <div className="review-grid">
                    <div className="review-main">
                      <div className="subsection-heading">
                        <div>
                          <h3>Extracted invoice data</h3>
                          <p>Review the extracted values and submit corrections where needed.</p>
                        </div>
                        <span className="muted-label">Editable fields</span>
                      </div>

                      <div className="invoice-form">
                        {invoiceFields.map((field) => (
                          <label className="field" key={field.key}>
                            <span>{field.label}</span>
                            <input
                              type={field.type}
                              step={field.type === "number" ? "any" : undefined}
                              value={draft[field.key] ?? ""}
                              onChange={(event) =>
                                setDraft((current) => ({
                                  ...current,
                                  [field.key]: event.target.value,
                                }))
                              }
                              placeholder="Not extracted"
                            />
                          </label>
                        ))}
                      </div>

                      <label className="field line-items-field">
                        <span>Line items · JSON array</span>
                        <textarea
                          rows={7}
                          value={lineItemsDraft}
                          onChange={(event) => setLineItemsDraft(event.target.value)}
                          spellCheck={false}
                        />
                      </label>

                      {saveResult && (
                        <div className={`alert ${saveResult.ok ? "alert-success" : "alert-error"}`}>
                          {saveResult.text}
                        </div>
                      )}

                      <div className="form-footer">
                        <span className="helper-text">Saving corrections reruns invoice validation.</span>
                        <button
                          className="button button-primary"
                          disabled={busy}
                          onClick={() => void handleCorrection()}
                        >
                          {busy ? "Saving…" : "Save corrections"}
                        </button>
                      </div>
                    </div>

                    <aside className="review-side">
                      <div className="side-card">
                        <div className="side-card-title">Validation summary</div>
                        <div className="issue-total">{issues.length}</div>
                        <div className="muted-label">Validation issue(s)</div>
                        <div className="issue-list">
                          {issues.map((issue) => (
                            <div className="issue-item" key={issue.id}>
                              <span className={`severity severity-${issue.severity.toLowerCase()}`} />
                              <div>
                                <strong>{titleCase(issue.code)}</strong>
                                <p>{issue.message}</p>
                                {issue.requires_review && <small>Reviewer attention required</small>}
                              </div>
                            </div>
                          ))}
                          {issues.length === 0 && <p className="no-issues">No validation issues recorded.</p>}
                        </div>
                      </div>

                      <div className="side-card">
                        <div className="side-card-title">Extraction notes</div>
                        <div className="note-group">
                          <strong>Missing fields</strong>
                          <p>{extraction?.missing_fields?.length ? extraction.missing_fields.map(titleCase).join(", ") : "None recorded"}</p>
                        </div>
                        <div className="note-group">
                          <strong>Uncertain fields</strong>
                          <p>{extraction?.uncertain_fields?.length ? extraction.uncertain_fields.map(titleCase).join(", ") : "None recorded"}</p>
                        </div>
                        {extraction?.warnings?.map((warning, index) => (
                          <div className="warning-text" key={index}>{warning}</div>
                        ))}
                      </div>
                    </aside>
                  </div>

                  <div className="evidence-section">
                    <div className="subsection-heading">
                      <div>
                        <h3>Field evidence</h3>
                        <p>Source snippets associated with extracted values.</p>
                      </div>
                    </div>
                    <div className="evidence-grid">
                      {evidence.map((item, index) => (
                        <div className="evidence-card" key={`${item.field_name}-${index}`}>
                          <div className="evidence-meta">
                            <strong>{titleCase(item.field_name)}</strong>
                            <span>{item.extraction_method ?? "unknown"}</span>
                          </div>
                          <p>{item.source_text}</p>
                          {item.confidence !== null && item.confidence !== undefined && (
                            <small>Confidence: {(item.confidence * 100).toFixed(0)}%</small>
                          )}
                        </div>
                      ))}
                      {evidence.length === 0 && <p className="muted-label">No field evidence available.</p>}
                    </div>
                  </div>

                  <details className="source-text">
                    <summary>View extracted document text</summary>
                    <pre>{currentDetail.result.extracted_text || "No extracted text stored."}</pre>
                  </details>
                </>
              )}
            </section>
          )}

          <section id="verification" className="panel verification-panel">
            <div className="panel-heading">
              <div>
                <div className="eyebrow">RECONCILIATION</div>
                <h2>Cross-document verification</h2>
                <p>Compare extracted invoice fields across two processed documents.</p>
              </div>
              <div className="verify-icon">⇄</div>
            </div>
            <div className="verify-controls">
              <label className="field">
                <span>First document ID</span>
                <input
                  type="number"
                  min="1"
                  value={verifyFirst}
                  onChange={(event) => setVerifyFirst(event.target.value)}
                  placeholder="e.g. 12"
                />
              </label>
              <div className="verify-connector">↔</div>
              <label className="field">
                <span>Second document ID</span>
                <input
                  type="number"
                  min="1"
                  value={verifySecond}
                  onChange={(event) => setVerifySecond(event.target.value)}
                  placeholder="e.g. 15"
                />
              </label>
              <button
                className="button button-primary"
                disabled={busy}
                onClick={() => void handleVerify()}
              >
                Compare documents
              </button>
            </div>
            <p className="helper-text">Both documents must have completed processing. Supported comparisons: PDF–PDF and PDF–spreadsheet.</p>

            {verification && (
              <div className="verification-result">
                <div className="side-card-title">Verification result</div>
                <VerificationResult result={verification} />
              </div>
            )}
          </section>

          <footer className="footer">
            <span>DocuLedger AI · Document Intelligence System</span>
            <span>Local prototype · Human review supported</span>
          </footer>
        </div>
      </section>
    </main>
  );
}

export default App;
