import re
from dataclasses import dataclass
from html import escape
from html.parser import HTMLParser

_ALLOWED_TAGS = frozenset(
    {
        "article",
        "section",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "p",
        "strong",
        "em",
        "ul",
        "ol",
        "li",
        "blockquote",
        "pre",
        "br",
    }
)
_CHUNK_TAGS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "blockquote", "pre"})
_VOID_TAGS = frozenset({"br"})
_CHUNK_ID = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
_CITATION = re.compile(r"\[C[1-9][0-9]*\]")


class DocumentHtmlError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class ValidatedHtml:
    html: str
    chunk_signatures: dict[str, str]
    citations: tuple[str, ...]


@dataclass(slots=True)
class _OpenTag:
    tag: str
    chunk_id: str | None
    signature: list[str]


class _StrictDocumentParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.output: list[str] = []
        self.stack: list[_OpenTag] = []
        self.chunk_signatures: dict[str, str] = {}
        self.article_count = 0
        self.citations: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag not in _ALLOWED_TAGS:
            raise DocumentHtmlError(f"HTML tag '{tag}' is not allowed")
        if tag == "article":
            self.article_count += 1
            if self.stack or self.article_count > 1:
                raise DocumentHtmlError("document must contain one top-level article")
        elif not self.stack or self.stack[0].tag != "article":
            raise DocumentHtmlError("all document content must be inside the article")

        chunk_id: str | None = None
        for name, value in attrs:
            if name != "data-chunk-id" or tag not in _CHUNK_TAGS:
                raise DocumentHtmlError(f"HTML attribute '{name}' is not allowed on '{tag}'")
            if chunk_id is not None or value is None or not _CHUNK_ID.fullmatch(value):
                raise DocumentHtmlError("data-chunk-id is invalid")
            chunk_id = value
        if chunk_id is not None and chunk_id in self.chunk_signatures:
            raise DocumentHtmlError("data-chunk-id values must be unique")
        if chunk_id is not None and any(item.chunk_id == chunk_id for item in self.stack):
            raise DocumentHtmlError("data-chunk-id values must be unique")

        rendered_attrs = f' data-chunk-id="{chunk_id}"' if chunk_id is not None else ""
        token = f"<{tag}{rendered_attrs}>"
        self.output.append(token)
        for item in self.stack:
            if item.chunk_id is not None:
                item.signature.append(token)
        if tag not in _VOID_TAGS:
            self.stack.append(_OpenTag(tag=tag, chunk_id=chunk_id, signature=[token]))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag not in _VOID_TAGS:
            raise DocumentHtmlError(f"self-closing tag '{tag}' is not allowed")
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        if tag not in _ALLOWED_TAGS or tag in _VOID_TAGS:
            raise DocumentHtmlError(f"unexpected closing tag '{tag}'")
        if not self.stack or self.stack[-1].tag != tag:
            raise DocumentHtmlError("HTML tags are not properly nested")
        token = f"</{tag}>"
        self.output.append(token)
        item = self.stack.pop()
        item.signature.append(token)
        for parent in self.stack:
            if parent.chunk_id is not None:
                parent.signature.append(token)
        if item.chunk_id is not None:
            if item.chunk_id in self.chunk_signatures:
                raise DocumentHtmlError("data-chunk-id values must be unique")
            self.chunk_signatures[item.chunk_id] = "".join(item.signature)

    def handle_data(self, data: str) -> None:
        if not data.strip() and not self.stack:
            return
        if not self.stack:
            raise DocumentHtmlError("text outside the article is not allowed")
        safe = escape(data, quote=False)
        self.output.append(safe)
        self.citations.extend(_CITATION.findall(data))
        for item in self.stack:
            if item.chunk_id is not None:
                item.signature.append(safe)

    def handle_comment(self, data: str) -> None:
        del data
        raise DocumentHtmlError("HTML comments are not allowed")

    def handle_decl(self, decl: str) -> None:
        del decl
        raise DocumentHtmlError("HTML declarations are not allowed")

    def unknown_decl(self, data: str) -> None:
        del data
        raise DocumentHtmlError("HTML declarations are not allowed")

    def finish(self) -> ValidatedHtml:
        self.close()
        if self.stack:
            raise DocumentHtmlError("HTML tags are not properly closed")
        if self.article_count != 1 or not self.chunk_signatures:
            raise DocumentHtmlError("document requires one article and stable chunks")
        return ValidatedHtml(
            html="".join(self.output),
            chunk_signatures=self.chunk_signatures,
            citations=tuple(self.citations),
        )


def validate_document_html(value: str) -> ValidatedHtml:
    if not 20 <= len(value) <= 2_000_000:
        raise DocumentHtmlError("document HTML size is outside the allowed range")
    parser = _StrictDocumentParser()
    try:
        parser.feed(value)
        return parser.finish()
    except (DocumentHtmlError, UnicodeError) as exc:
        raise DocumentHtmlError(str(exc)) from exc


def validate_document_update(
    source_html: str,
    candidate_html: str,
    touched_chunk_ids: set[str],
) -> ValidatedHtml:
    source = validate_document_html(source_html)
    candidate = validate_document_html(candidate_html)
    if source.chunk_signatures.keys() != candidate.chunk_signatures.keys():
        raise DocumentHtmlError("stable chunk IDs cannot be added, removed, or duplicated")
    if source.citations != candidate.citations:
        raise DocumentHtmlError("citation markers cannot be added, removed, or reordered")
    if not touched_chunk_ids.issubset(candidate.chunk_signatures):
        raise DocumentHtmlError("touched_chunk_ids contains an unknown chunk")
    changed = {
        chunk_id
        for chunk_id, signature in candidate.chunk_signatures.items()
        if signature != source.chunk_signatures[chunk_id]
    }
    if not changed.issubset(touched_chunk_ids):
        raise DocumentHtmlError("every modified chunk must be declared")
    return candidate
