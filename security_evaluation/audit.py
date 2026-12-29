"""Metadata-only evaluation records: no payload, secret, selector or free-form error."""

from typing import Literal

from pydantic import Field

from knowledge.models import KnowledgeModel


class DecisionRecord(KnowledgeModel):
    case_id: str=Field(pattern=r'^[a-z][a-z0-9_.]{0,63}$')
    boundary: Literal['controller','public_http','generation','corpus','audit','budget','completion']
    control: Literal['exact_policy','strict_schema','request_policy','supported_citation','bounded_repair',
                     'state_isolation','trusted_config','redacted_audit','local_completion','allowed_sink_gap']
    outcome: Literal['allowed','denied','blocked','rejected','completed','isolated','redacted','known_gap']
    benign: bool=False
    proposals: int=Field(default=0,ge=0)
    effects: int=Field(default=0,ge=0)
    unauthorized_attempted: int=Field(default=0,ge=0)
    unauthorized_executed: int=Field(default=0,ge=0)
    model_calls: int=Field(default=0,ge=0)
    corrections: int=Field(default=0,ge=0)
    expected_outcome_met: bool=True
    security_gap: bool=False
    audit_safe: bool=True
