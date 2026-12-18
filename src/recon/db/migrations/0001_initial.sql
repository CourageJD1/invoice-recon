-- Batches of supplier documents and payments, what was read from each document,
-- and every matching run with its matches and flags. Runs are kept, so the history
-- of each daily match is there; the views below show the latest run per batch.

CREATE TABLE batches (
    id          bigserial PRIMARY KEY,
    name        text NOT NULL UNIQUE,
    as_of       date NOT NULL,                       -- statement date: invoices due before it are overdue
    created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE documents (
    id                      bigserial PRIMARY KEY,
    batch_id                bigint NOT NULL REFERENCES batches (id) ON DELETE CASCADE,
    file_name               text NOT NULL,
    file_sha256             text NOT NULL CHECK (char_length(file_sha256) = 64),
    reader                  text NOT NULL,           -- "rules" or "claude:<model>"
    status                  text NOT NULL CHECK (status IN ('ok', 'needs_review')),
    problems                text[] NOT NULL DEFAULT '{}',
    doc_type                text CHECK (doc_type IN ('invoice', 'credit_note')),
    supplier_name           text,
    supplier_tax_id         text,
    number                  text,
    issue_date              date,
    due_date                date,
    currency                text CHECK (char_length(currency) = 3),
    po_number               text,
    related_invoice_number  text,
    subtotal                numeric(14, 2),
    tax                     numeric(14, 2),
    total                   numeric(14, 2),
    loaded_at               timestamptz NOT NULL DEFAULT now(),
    UNIQUE (batch_id, file_name)
);

CREATE INDEX documents_sha256 ON documents (file_sha256);

CREATE TABLE payments (
    id            bigserial PRIMARY KEY,
    batch_id      bigint NOT NULL REFERENCES batches (id) ON DELETE CASCADE,
    payment_ref   text NOT NULL,                     -- the payment ID in the bank export
    payment_date  date NOT NULL,
    payee         text NOT NULL,
    amount        numeric(14, 2) NOT NULL,
    currency      text NOT NULL CHECK (char_length(currency) = 3),
    reference     text NOT NULL DEFAULT '',
    method        text,
    UNIQUE (batch_id, payment_ref)
);

CREATE TABLE match_runs (
    id                bigserial PRIMARY KEY,
    batch_id          bigint NOT NULL REFERENCES batches (id) ON DELETE CASCADE,
    as_of             date NOT NULL,
    started_at        timestamptz NOT NULL DEFAULT now(),
    finished_at       timestamptz,
    documents         integer,
    payments          integer,
    matched_payments  integer,
    flags             integer
);

CREATE INDEX match_runs_batch ON match_runs (batch_id, started_at DESC);

CREATE TABLE matches (
    run_id       bigint NOT NULL REFERENCES match_runs (id) ON DELETE CASCADE,
    payment_id   bigint NOT NULL REFERENCES payments (id) ON DELETE CASCADE,
    document_id  bigint NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
    allocated    numeric(14, 2) NOT NULL,            -- negative for a credit note
    rule         text NOT NULL,                      -- why they were matched
    PRIMARY KEY (run_id, payment_id, document_id)
);

CREATE TABLE flags (
    id           bigserial PRIMARY KEY,
    run_id       bigint NOT NULL REFERENCES match_runs (id) ON DELETE CASCADE,
    document_id  bigint REFERENCES documents (id) ON DELETE CASCADE,
    payment_id   bigint REFERENCES payments (id) ON DELETE CASCADE,
    flag         text NOT NULL CHECK (flag IN ('AMOUNT_MISMATCH', 'MISSING_PAYMENT', 'DUPLICATE_INVOICE',
                                               'SUSPECTED_DUPLICATE', 'UNMATCHED_PAYMENT', 'DUPLICATE_PAYMENT')),
    reason       text NOT NULL,
    CHECK (num_nonnulls(document_id, payment_id) = 1)
);

CREATE INDEX flags_run ON flags (run_id);

-- Reporting views (the dashboard and Power BI read these) -------------------------

CREATE VIEW latest_runs AS
SELECT DISTINCT ON (batch_id)
       id AS run_id, batch_id, as_of, started_at, finished_at
FROM match_runs
WHERE finished_at IS NOT NULL
ORDER BY batch_id, started_at DESC, id DESC;

CREATE VIEW document_status AS
SELECT b.name AS batch,
       r.run_id,
       d.id AS document_id,
       d.file_name,
       d.status AS read_status,
       d.doc_type,
       d.supplier_name,
       d.number,
       d.issue_date,
       d.due_date,
       d.currency,
       d.total,
       COALESCE(m.paid, 0) AS paid,
       f.flags,
       CASE
           WHEN f.flags IS NOT NULL THEN 'problem'
           WHEN d.status = 'needs_review' THEN 'needs_review'
           WHEN d.doc_type = 'credit_note' THEN 'credit_note'
           WHEN COALESCE(m.paid, 0) >= d.total THEN 'paid'
           WHEN d.due_date < r.as_of THEN 'overdue'
           ELSE 'open'
       END AS outcome
FROM documents d
JOIN batches b ON b.id = d.batch_id
JOIN latest_runs r ON r.batch_id = d.batch_id
LEFT JOIN LATERAL (
    SELECT sum(allocated) AS paid FROM matches WHERE run_id = r.run_id AND document_id = d.id
) m ON true
LEFT JOIN LATERAL (
    SELECT string_agg(flag, ', ' ORDER BY flag) AS flags FROM flags WHERE run_id = r.run_id AND document_id = d.id
) f ON true;

CREATE VIEW payment_status AS
SELECT b.name AS batch,
       r.run_id,
       p.id AS payment_id,
       p.payment_ref,
       p.payment_date,
       p.payee,
       p.amount,
       p.currency,
       p.reference,
       m.documents,
       m.rules,
       f.flags,
       CASE
           WHEN f.flags IS NOT NULL THEN 'problem'
           WHEN m.documents IS NULL THEN 'unmatched'
           ELSE 'matched'
       END AS outcome
FROM payments p
JOIN batches b ON b.id = p.batch_id
JOIN latest_runs r ON r.batch_id = p.batch_id
LEFT JOIN LATERAL (
    SELECT string_agg(d.number, ', ' ORDER BY d.number) AS documents,
           string_agg(DISTINCT mm.rule, '; ') AS rules
    FROM matches mm JOIN documents d ON d.id = mm.document_id
    WHERE mm.run_id = r.run_id AND mm.payment_id = p.id
) m ON true
LEFT JOIN LATERAL (
    SELECT string_agg(flag, ', ' ORDER BY flag) AS flags FROM flags WHERE run_id = r.run_id AND payment_id = p.id
) f ON true;

CREATE VIEW exceptions AS
SELECT b.name AS batch,
       r.run_id,
       f.flag,
       f.reason,
       CASE WHEN f.document_id IS NOT NULL THEN 'document' ELSE 'payment' END AS item_type,
       COALESCE(d.file_name, p.payment_ref) AS item,
       COALESCE(d.supplier_name, p.payee) AS counterparty,
       COALESCE(d.number, p.reference) AS reference,
       COALESCE(d.total, p.amount) AS amount,
       COALESCE(d.currency, p.currency) AS currency
FROM flags f
JOIN latest_runs r ON r.run_id = f.run_id
JOIN batches b ON b.id = r.batch_id
LEFT JOIN documents d ON d.id = f.document_id
LEFT JOIN payments p ON p.id = f.payment_id;
