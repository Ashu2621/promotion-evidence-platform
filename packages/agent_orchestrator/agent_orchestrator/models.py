import hashlib
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class SourceSegment(BaseModel):
    """A canonical ingestion chunk and the location it came from."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    chunk_id: str = Field(pattern=r"^chk_[A-Za-z0-9_-]{3,100}$")
    content: str = Field(min_length=1, max_length=200_000)
    source_locator: dict[str, Any]


class DocumentInput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=r"^doc_[A-Za-z0-9_-]{3,80}$")
    filename: str = Field(min_length=1, max_length=255)
    content: str = Field(min_length=1, max_length=2_000_000)
    sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    source_segments: tuple[SourceSegment, ...] = ()

    @model_validator(mode="after")
    def verify_hash(self) -> "DocumentInput":
        if self.source_segments:
            canonical = "\n".join(segment.content for segment in self.source_segments)
            if canonical != self.content:
                raise ValueError("Document content must equal its ordered source segments")
        digest = hashlib.sha256(self.content.encode("utf-8")).hexdigest()
        if self.sha256 is not None and self.sha256 != digest:
            raise ValueError("Document SHA-256 does not match content")
        object.__setattr__(self, "sha256", digest)
        return self


class RuleSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=r"^rule_[A-Za-z0-9_-]{3,80}$")
    title: str = Field(min_length=3, max_length=160)
    kind: Literal["required_term", "forbidden_term", "agreement_regex", "style_regex"]
    pattern: str = Field(min_length=1, max_length=256)
    severity: Literal["info", "warning", "blocking"] = "warning"

    @field_validator("pattern")
    @classmethod
    def safe_regular_expression(cls, value: str) -> str:
        try:
            re.compile(value)
        except re.error as error:
            raise ValueError("Rule pattern must be a valid regular expression") from error
        # Python's stdlib regex engine has no execution timeout. Reject the
        # highest-risk constructs up front and additionally bound searched
        # source text in the executor.
        nested_quantifier = re.search(
            r"\((?:[^()\\]|\\.)*[+*](?:[^()\\]|\\.)*\)\s*(?:[+*]|\{\d*,?\d*\})",
            value,
        )
        if nested_quantifier or re.search(r"\\[1-9]|(?:\.\*){2,}|(?:\.\+){2,}", value):
            raise ValueError("Rule pattern contains an unsafe backtracking construct")
        return value


class RulePack(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=r"^rules_[A-Za-z0-9_-]{3,80}$")
    version: int = Field(ge=1)
    title: str = Field(min_length=3, max_length=160)
    rules: tuple[RuleSpec, ...]
    style_guide: str = Field(default="", max_length=20_000)

    @field_validator("rules")
    @classmethod
    def unique_rule_ids(cls, value: tuple[RuleSpec, ...]) -> tuple[RuleSpec, ...]:
        ids = [rule.id for rule in value]
        if len(ids) != len(set(ids)):
            raise ValueError("Rule IDs must be unique")
        return value


class ReviewDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    proposal_id: str
    approved: bool
    feedback: str | None = Field(default=None, max_length=2_000)


class FindingDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    finding_id: str
    approved: bool
    feedback: str | None = Field(default=None, max_length=2_000)


class ReviewSubmission(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    acknowledged_findings: bool
    decisions: tuple[ReviewDecision, ...]
    finding_decisions: tuple[FindingDecision, ...] = ()
