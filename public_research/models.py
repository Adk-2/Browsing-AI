"""Bounded settings, safe failures and provenance for public research reads."""

import math
from dataclasses import dataclass
from datetime import datetime

from knowledge.models import KnowledgeModel


@dataclass(frozen=True)
class HTTPBudgets:
    concurrency: int = 2
    max_sources: int = 3
    connect_seconds: float = 5.0
    read_seconds: float = 10.0
    overall_seconds: float = 30.0
    min_origin_interval: float = 1.0
    max_wire_bytes: int = 1_000_000
    max_decoded_bytes: int = 1_000_000
    max_robots_bytes: int = 128_000
    max_text_bytes: int = 100_000

    def __post_init__(self):
        bounds = {"concurrency":(1,8), "max_sources":(1,8), "max_wire_bytes":(1,4_000_000),
                  "max_decoded_bytes":(1,4_000_000), "max_robots_bytes":(1,512_000),
                  "max_text_bytes":(1,1_000_000)}
        for name,(low,high) in bounds.items():
            value=getattr(self,name)
            if type(value) is not int or not low <= value <= high:
                raise ValueError("Invalid HTTP budget: "+name)
        for name in ("connect_seconds","read_seconds","overall_seconds","min_origin_interval"):
            value=getattr(self,name)
            if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or not 0 < value <= 120:
                raise ValueError("Invalid HTTP time budget: "+name)


class FetchError(KnowledgeModel):
    code: str
    message: str


class FetchResult(KnowledgeModel):
    source_id: str | None = None
    url: str | None = None  # Never echo an unapproved URL/credential/query in a failure.
    title: str = ""
    content: str = ""
    retrieved_at: datetime | None = None
    content_hash: str | None = None
    http_status: int | None = None
    duration_seconds: float = 0.0
    wire_bytes: int = 0
    decoded_bytes: int = 0
    robots_status: str = "not_checked"
    success: bool = False
    error: FetchError | None = None


class ResearchFailure(RuntimeError):
    def __init__(self,code):
        super().__init__(code)
        self.code=code


ERROR_CODES=frozenset({"unauthorized_url","destination_rejected","dns_failed","redirect_rejected",
    "timeout","deadline_exceeded","network_error","http_error","rate_limited","access_restricted",
    "response_too_large","unsupported_encoding","invalid_encoding","unsupported_content_type",
    "empty_document","document_size_limit","robots_denied","robots_unavailable","robots_invalid",
    "robots_content_type","reader_busy","extraction_error"})


def failure(code):
    code=code if code in ERROR_CODES else "network_error"
    return FetchError(code=code,message="Public research request rejected or failed: "+code)
