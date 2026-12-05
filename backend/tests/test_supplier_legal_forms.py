from app.services.cross_document_verifier import CrossDocumentVerifier

normalize = CrossDocumentVerifier._normalize_supplier


def test_legal_form_differences_do_not_break_supplier_match() -> None:
    assert normalize("Acme Corp") == normalize("Acme Corporation")
    assert normalize("ACME Corporation Ltd.") == normalize("acme corporation")
    assert normalize("Zenith Supplies Ltd") == normalize("Zenith Supplies Limited")


def test_different_companies_still_differ() -> None:
    assert normalize("Test Co") != normalize("Acme Corporation")
    assert normalize("Acme Traders") != normalize("Acme Foods")


def test_name_made_only_of_legal_words_is_kept() -> None:
    assert normalize("Co") is not None
