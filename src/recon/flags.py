"""Problem flags shared by the data generator's answer keys and the matching engine."""

AMOUNT_MISMATCH = "AMOUNT_MISMATCH"          # payment found, but for the wrong amount
MISSING_PAYMENT = "MISSING_PAYMENT"          # invoice is overdue and nothing was paid
DUPLICATE_INVOICE = "DUPLICATE_INVOICE"      # same supplier and invoice number received twice
SUSPECTED_DUPLICATE = "SUSPECTED_DUPLICATE"  # same supplier and amount, close dates, new number
UNMATCHED_PAYMENT = "UNMATCHED_PAYMENT"      # payment that belongs to no invoice
DUPLICATE_PAYMENT = "DUPLICATE_PAYMENT"      # the same invoice was paid twice

ALL_FLAGS = (
    AMOUNT_MISMATCH,
    MISSING_PAYMENT,
    DUPLICATE_INVOICE,
    SUSPECTED_DUPLICATE,
    UNMATCHED_PAYMENT,
    DUPLICATE_PAYMENT,
)
