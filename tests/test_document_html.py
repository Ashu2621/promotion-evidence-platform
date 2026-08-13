import pytest
from promotion_gateway.document_html import DocumentHtmlError, validate_document_update

SOURCE = (
    '<article><h1 data-chunk-id="title">Promotion brief</h1>'
    '<section><p data-chunk-id="claim">Measured outcome [C1]</p></section></article>'
)


def test_declared_chunk_edit_preserves_identity_and_citation() -> None:
    result = validate_document_update(
        SOURCE,
        SOURCE.replace("Measured outcome", "Measured customer outcome"),
        {"claim"},
    )
    assert set(result.chunk_signatures) == {"title", "claim"}
    assert result.citations == ("[C1]",)


@pytest.mark.parametrize(
    "candidate,touched",
    [
        (SOURCE.replace("<p ", '<p onclick="steal()" '), {"claim"}),
        (SOURCE.replace("</article>", "<script>alert(1)</script></article>"), {"claim"}),
        (SOURCE.replace('data-chunk-id="claim"', 'data-chunk-id="title"'), {"title"}),
        (SOURCE.replace("[C1]", ""), {"claim"}),
        (SOURCE.replace("Measured outcome", "Changed"), {"title"}),
    ],
)
def test_unsafe_or_undeclared_document_update_fails_closed(
    candidate: str, touched: set[str]
) -> None:
    with pytest.raises(DocumentHtmlError):
        validate_document_update(SOURCE, candidate, touched)
