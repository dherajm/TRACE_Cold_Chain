"""Shared enumerations, units, and primitive types (AGENT_CONTRACTS.md §1.1, §1.2).

No floating-point types are used for quantities, money, time, or temperature
(CLAUDE.md §4.2). Integer unit types are strict: booleans, floats, and numeric
strings are rejected rather than coerced.
"""

import re
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Annotated, Any, NewType, TypeAlias, TypeVar

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, Strict


class ContractModel(BaseModel):
    """Base for every contract model (Technical Design §5.1)."""

    model_config = ConfigDict(extra="forbid", frozen=True)


# --- 1.1 Enumerations -------------------------------------------------------


class Basis(StrEnum):
    USER_PROVIDED = "user_provided"
    VERIFIED_EVIDENCE = "verified_evidence"
    UNVERIFIED_EVIDENCE = "unverified_evidence"
    ASSUMPTION = "assumption"
    SIMULATED = "simulated"
    DERIVED = "derived"
    UNKNOWN = "unknown"


class Source(StrEnum):
    """Originating system (spec §7.1; C-10 resolved 2026-10-31).

    Data keeps its direct source; computed records carry a propagated source
    (`provenance.propagate_source`). `TRACE_WORKFLOW` is only for workflow-only
    records with no data lineage, never for values, claims, or trace entries.
    """

    SIMULATED = "simulated"
    USER_INPUT = "user_input"
    SAP_HANA_CLOUD = "sap_hana_cloud"
    SAP_GENAI_HUB = "sap_genai_hub"
    TRACE_WORKFLOW = "trace_workflow"


class AssumptionKind(StrEnum):
    USER = "user"
    MODEL_CONVENTION = "model_convention"


class DecisionState(StrEnum):
    RECEIVED = "RECEIVED"
    NEEDS_CLARIFICATION = "NEEDS_CLARIFICATION"
    COVERAGE_UNAVAILABLE = "COVERAGE_UNAVAILABLE"
    DETECTED = "DETECTED"
    ASSESSED = "ASSESSED"
    OPTIONS_GENERATED = "OPTIONS_GENERATED"
    COMPLIANCE_CHECKED = "COMPLIANCE_CHECKED"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    EXECUTED_SIMULATED = "EXECUTED_SIMULATED"
    WITHDRAWN = "WITHDRAWN"


class ScenarioType(StrEnum):
    TRANSPORT_DISRUPTION = "transport_disruption"
    TARIFF_CHANGE = "tariff_change"
    SUPPLIER_OUTAGE = "supplier_outage"
    DEMAND_SHOCK = "demand_shock"
    OTHER = "other"


class ScenarioSubtype(StrEnum):
    ROUTE_DISRUPTION = "route_disruption"
    PORT_DISRUPTION = "port_disruption"
    SHIPMENT_DELAY = "shipment_delay"


class TypeStatus(StrEnum):
    DECLARED = "declared"
    SUGGESTED = "suggested"
    CONFIRMED = "confirmed"
    UNKNOWN = "unknown"


class ExtractionMethod(StrEnum):
    STRUCTURED_INPUT = "structured_input"
    CLARIFICATION_ANSWER = "clarification_answer"
    WORKSPACE_EDIT = "workspace_edit"
    KEY_VALUE_PARSE = "key_value_parse"
    LLM_PROPOSED = "llm_proposed"
    ADAPTER = "adapter"
    DERIVED = "derived"


class Confirmation(StrEnum):
    CONFIRMED = "confirmed"
    PROPOSED = "proposed"


class CoverageResult(StrEnum):
    SUPPORTED = "supported"
    NEEDS_INPUT = "needs_input"
    NOT_APPLICABLE = "not_applicable"


class EvidenceSourceType(StrEnum):
    OFFICIAL_NOTICE = "official_notice"
    CARRIER_ADVISORY = "carrier_advisory"
    CARRIER_QUOTE = "carrier_quote"
    NEWS_ARTICLE = "news_article"
    INTERNAL_DOCUMENT = "internal_document"
    USER_UPLOAD = "user_upload"
    SIMULATED_FIXTURE = "simulated_fixture"
    SAP_SYSTEM = "sap_system"  # future (spec §7.4)


class VerificationStatus(StrEnum):
    UNVERIFIED = "unverified"
    HUMAN_VERIFIED = "human_verified"
    SIMULATED = "simulated"


class RegulatoryProfile(StrEnum):
    GDP_COLD_CHAIN = "gdp_cold_chain"  # Must
    NONE_DECLARED = "none_declared"  # Should (FR-CMP-04)


class ModeClass(StrEnum):
    AIR = "air"
    OCEAN = "ocean"
    ROAD = "road"
    RAIL = "rail"
    MULTIMODAL = "multimodal"


class LegMode(StrEnum):
    """Single-mode legs. Whether a leg may be multimodal is P-01."""

    AIR = "air"
    OCEAN = "ocean"
    ROAD = "road"
    RAIL = "rail"


class NodeType(StrEnum):
    SITE = "site"
    PORT = "port"
    AIRPORT = "airport"
    RAIL_TERMINAL = "rail_terminal"
    HUB = "hub"


class TcuType(StrEnum):
    ACTIVE = "active"
    PASSIVE = "passive"


class DisruptionKind(StrEnum):
    CLOSURE = "closure"
    CAPACITY_RESTRICTION = "capacity_restriction"


class ChargeBasis(StrEnum):
    PER_KG = "per_kg"
    PER_PALLET = "per_pallet"
    PER_CONTAINER = "per_container"
    PER_SHIPMENT = "per_shipment"
    PCT_OF = "pct_of"


class CostCategory(StrEnum):
    FREIGHT = "freight"
    SURCHARGE = "surcharge"
    HANDLING_AND_TRANSSHIPMENT = "handling_and_transshipment"
    TEMPERATURE_CONTROL = "temperature_control"
    PRE_AND_ON_CARRIAGE = "pre_and_on_carriage"
    CHANGE_FEE = "change_fee"


class EstimateStatus(StrEnum):
    ESTIMATED = "estimated"
    COST_UNKNOWN = "cost_unknown"
    TRANSIT_UNKNOWN = "transit_unknown"
    UNAVAILABLE = "unavailable"
    EXCLUDED = "excluded"


class OptionType(StrEnum):
    EXPEDITE = "expedite"
    ALTERNATE_SUPPLIER = "alternate_supplier"
    STOCK_TRANSFER = "stock_transfer"


class CandidateKind(StrEnum):
    TRANSPORT_ALTERNATIVE = "transport_alternative"
    SUPPLY_OPTION = "supply_option"


class ClaimKind(StrEnum):
    """Material-claim kinds: exactly the list in spec §7.7 (P-40, resolved 2026-10-31)."""

    NUMBER = "number"
    DATE = "date"
    TIME = "time"
    QUANTITY = "quantity"
    COST = "cost"
    DURATION = "duration"
    COMPLIANCE_RESULT = "compliance_result"
    EXTERNAL_EVENT_STATEMENT = "external_event_statement"  # spec: "statement about an external event"


class Role(StrEnum):
    PLANNER = "planner"
    APPROVER = "approver"


# Value sets come from the dataset (P-02); validated against dataset values, not here.
Season: TypeAlias = str
WeatherConditionCode: TypeAlias = str


# --- 1.2 Units and primitive types -------------------------------------------

Day = Annotated[int, Strict(), Field(ge=1)]
Hours = Annotated[int, Strict(), Field(ge=0)]
InventoryUnits = Annotated[int, Strict(), Field(ge=0)]
Kg = Annotated[int, Strict(), Field(ge=0)]
TemperatureC = Annotated[int, Strict()]
BasisPoints = Annotated[int, Strict(), Field(ge=0)]
# Range is P-03; 0–100 inclusive is the Technical Design default (§18.2).
CapacityPct = Annotated[int, Strict(), Field(ge=0, le=100)]
# ISO 4217 validation is P-04; a three-letter uppercase pattern is the Technical Design default (§18.2).
CurrencyCode = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]


class Money(ContractModel):
    amount_minor: Annotated[int, Strict()]
    currency: CurrencyCode


# Opaque, server-generated record ID (architecture ADR-25). Used for every record
# ID except scenario_id, decision_id, and trace IDs.
Id = NewType("Id", str)

# Trace entry ID (T-1, TID-1; owner decision 2026-10-31): "rt-" plus the first 32 hex digits of
# SHA-256 of the entry's UTF-8 output_ref (`app.models.traces.trace_id_for`). Deliberately derived
# from content, unlike `Id` (an ADR-25 exception): identical runs give identical IDs, so dossier
# claims that reference them hash identically (ADR-09B, AC-39). Unique only within one run's trace;
# outside it, a trace entry is addressed by (run_id, trace_id).
TRACE_ID_PATTERN = r"^rt-[0-9a-f]{32}$"
TraceId = Annotated[str, Field(pattern=TRACE_ID_PATTERN)]

# Key of a keyed RunOutputs collection; it equals the member's own ID (L-1, owner decision 2026-10-31).
Key = Annotated[str, Field(min_length=1)]

# Client-supplied scenario_id idempotency key, also the decision_id (spec §7.2, §7.8).
# Not an Id: the client chooses it. Format constraints are P-46 (open).
ClientScenarioKey = NewType("ClientScenarioKey", str)


def json_pointer(*tokens: str) -> str:
    """Build an RFC 6901 JSON Pointer from reference tokens (P-07): `~` -> `~0`, then `/` -> `~1`."""
    if not tokens:
        raise ValueError("an output reference needs at least one token; the root pointer is not used")
    return "".join("/" + token.replace("~", "~0").replace("/", "~1") for token in tokens)


def parse_json_pointer(pointer: str) -> tuple[str, ...]:
    """Split an RFC 6901 JSON Pointer into unescaped reference tokens: `~1` -> `/`, then `~0` -> `~`."""
    _check_json_pointer(pointer)
    return tuple(token.replace("~1", "/").replace("~0", "~") for token in pointer[1:].split("/"))


def _check_json_pointer(pointer: str) -> str:
    if not pointer.startswith("/"):
        raise ValueError("must be an RFC 6901 JSON Pointer starting with '/'; the root pointer '' is not used")
    if re.search(r"~(?![01])", pointer):
        raise ValueError("'~' must be escaped as '~0' (and '/' inside a token as '~1')")
    return pointer


# P-07 (owner decision, 2026-10-31): output references and record paths are RFC 6901 JSON
# Pointers into the JSON form of the referenced document. Array positions are 0-based, as
# RFC 6901 defines; a leg's 1-based `leg_index` (P-19) is a field value, never an array position.
JsonPointer = Annotated[str, AfterValidator(_check_json_pointer)]


def _check_utc_timestamp(value: str) -> str:
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("must be an ISO 8601 timestamp") from exc
    if parsed.utcoffset() != timedelta(0):
        raise ValueError("must be an ISO 8601 timestamp with an explicit UTC offset")
    return value


# ISO 8601 UTC string, injected by the orchestrator; never read by pure components.
UtcTimestamp = Annotated[str, AfterValidator(_check_utc_timestamp)]


M = TypeVar("M", bound=ContractModel)


def changed(model: M, **changes: Any) -> M:
    """A validated copy of a contract model with some fields changed (never an unvalidated `model_copy`)."""
    return type(model)(**{**{name: getattr(model, name) for name in type(model).model_fields}, **changes})
