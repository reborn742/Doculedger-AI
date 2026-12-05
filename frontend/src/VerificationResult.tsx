import "./VerificationResult.css";

type FieldComparison = {
  first: unknown;
  second: unknown;
  status: string;
};

type IdentityEntry = {
  first: unknown;
  second: unknown;
  match: boolean | null;
};

type DocumentInfo = {
  document_id: number;
  filename: string;
  document_type: string;
};

type Verification = {
  status?: string;
  message?: string;
  requires_review?: boolean;
  first_document?: DocumentInfo;
  second_document?: DocumentInfo;
  identity?: Record<string, IdentityEntry>;
  summary?: {
    matched_fields?: number;
    mismatched_fields?: number;
    not_comparable_fields?: number;
  };
  comparisons?: Record<string, FieldComparison>;
};

const FIELD_LABELS: Record<string, string> = {
  invoice_number: "Invoice number",
  invoice_date: "Invoice date",
  supplier_name: "Supplier",
  customer_name: "Customer",
  subtotal: "Subtotal",
  tax: "Tax",
  total: "Total",
  currency: "Currency",
};

const MONEY_FIELDS = new Set(["subtotal", "tax", "total"]);

const BANNERS: Record<string, { tone: string; icon: string; title: string }> = {
  match: { tone: "success", icon: "✓", title: "Documents match" },
  mismatch: { tone: "warning", icon: "!", title: "Differences found" },
  unmatched: { tone: "danger", icon: "✕", title: "Not the same invoice" },
  incomplete: { tone: "warning", icon: "?", title: "Comparison incomplete" },
};

function formatValue(field: string, value: unknown): string {
  if (value === null || value === undefined || value === "") {
    return "—";
  }

  if (MONEY_FIELDS.has(field)) {
    const amount = Number(value);

    if (Number.isFinite(amount)) {
      return amount.toFixed(2);
    }
  }

  return String(value);
}

function documentLabel(info?: DocumentInfo): string {
  if (!info) {
    return "—";
  }

  return `DOC-${String(info.document_id).padStart(5, "0")}`;
}

function StatusPill({ status }: { status: string }) {
  const label =
    status === "match"
      ? "Match"
      : status === "mismatch"
        ? "Mismatch"
        : "Not comparable";

  return <span className={`vr-pill vr-pill-${status}`}>{label}</span>;
}

function VerificationResult({ result }: { result: Record<string, unknown> }) {
  const data = result as Verification;
  const status = data.status ?? "unknown";
  const banner = BANNERS[status] ?? {
    tone: "neutral",
    icon: "i",
    title: "Verification result",
  };
  const comparisons = Object.entries(data.comparisons ?? {});
  const identity = Object.entries(data.identity ?? {});
  const summary = data.summary ?? {};

  return (
    <div className="vr">
      <div className={`vr-banner vr-banner-${banner.tone}`}>
        <span className="vr-banner-icon">{banner.icon}</span>
        <div>
          <strong>{banner.title}</strong>
          {data.message && <p>{data.message}</p>}
        </div>
        {data.requires_review && <span className="vr-review">Review needed</span>}
      </div>

      <div className="vr-docs">
        {[data.first_document, data.second_document].map((info, index) => (
          <div className="vr-doc" key={index}>
            <span className="vr-doc-id">{documentLabel(info)}</span>
            <span className="vr-doc-name">{info?.filename ?? "—"}</span>
            {info && <span className="vr-doc-type">{info.document_type}</span>}
          </div>
        ))}
      </div>

      {comparisons.length > 0 && (
        <div className="vr-stats">
          <div className="vr-stat vr-stat-success">
            <strong>{summary.matched_fields ?? 0}</strong>
            <span>Matched</span>
          </div>
          <div className="vr-stat vr-stat-danger">
            <strong>{summary.mismatched_fields ?? 0}</strong>
            <span>Mismatched</span>
          </div>
          <div className="vr-stat">
            <strong>{summary.not_comparable_fields ?? 0}</strong>
            <span>Not comparable</span>
          </div>
        </div>
      )}

      {comparisons.length > 0 ? (
        <div className="vr-table-wrap">
          <table className="vr-table">
            <thead>
              <tr>
                <th>Field</th>
                <th>{documentLabel(data.first_document)}</th>
                <th>{documentLabel(data.second_document)}</th>
                <th>Result</th>
              </tr>
            </thead>
            <tbody>
              {comparisons.map(([field, item]) => (
                <tr key={field} className={item.status === "mismatch" ? "vr-row-bad" : ""}>
                  <td>{FIELD_LABELS[field] ?? field}</td>
                  <td>{formatValue(field, item.first)}</td>
                  <td>{formatValue(field, item.second)}</td>
                  <td>
                    <StatusPill status={item.status} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        identity.length > 0 && (
          <div className="vr-table-wrap">
            <table className="vr-table">
              <thead>
                <tr>
                  <th>Identity check</th>
                  <th>{documentLabel(data.first_document)}</th>
                  <th>{documentLabel(data.second_document)}</th>
                  <th>Result</th>
                </tr>
              </thead>
              <tbody>
                {identity.map(([field, item]) => (
                  <tr key={field} className={item.match === false ? "vr-row-bad" : ""}>
                    <td>{FIELD_LABELS[field] ?? field}</td>
                    <td>{formatValue(field, item.first)}</td>
                    <td>{formatValue(field, item.second)}</td>
                    <td>
                      <StatusPill
                        status={
                          item.match === true
                            ? "match"
                            : item.match === false
                              ? "mismatch"
                              : "not_comparable"
                        }
                      />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )
      )}

      <details className="vr-raw">
        <summary>View raw response</summary>
        <pre>{JSON.stringify(result, null, 2)}</pre>
      </details>
    </div>
  );
}

export default VerificationResult;
