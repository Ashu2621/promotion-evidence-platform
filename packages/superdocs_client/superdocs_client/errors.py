from dataclasses import dataclass


@dataclass(slots=True)
class SuperDocsError(Exception):
    code: str
    message: str
    status_code: int | None = None
    retryable: bool = False
    retry_after_seconds: float | None = None

    def __str__(self) -> str:
        return f"{self.code}: {self.message}"

