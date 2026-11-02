import json
from io import BytesIO
from urllib.error import HTTPError, URLError

import pytest

from app.analyzers.base import _schema_ref
from app.analyzers.transport_disruption.analyzer import TransportDisruptionAnalyzer
from app.llm import intake
from app.models.common import ScenarioType

SCHEMAS = (_schema_ref(TransportDisruptionAnalyzer()),)
DESCRIPTION = "The shipment is delayed by 2 days."


class Reply:
    def __init__(self, body: object) -> None:
        self.body = json.dumps(body).encode()

    def __enter__(self) -> "Reply":
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def read(self) -> bytes:
        return self.body


def mock_model(monkeypatch: pytest.MonkeyPatch, content: str) -> None:
    replies = [Reply({"data": [{"id": "local-model"}]}), Reply({"choices": [{"message": {"content": content}}]})]
    monkeypatch.setattr(intake, "urlopen", lambda *_args, **_kwargs: replies.pop(0))


def response(facts: list[dict[str, object]], *, scenario_type: str | None = "transport_disruption",
             subtype: str | None = "shipment_delay") -> str:
    return json.dumps({"suggested_type": scenario_type, "suggested_subtype": subtype, "facts": facts})


def test_valid_grounded_extraction(monkeypatch: pytest.MonkeyPatch) -> None:
    mock_model(monkeypatch, response([{"field_name": "delay_days", "value": 2, "unit": "day",
                                      "source_text": "delayed by 2 days"}]))
    result = intake.extract_intake(DESCRIPTION, SCHEMAS, enabled=True, timeout=2)
    assert result["facts"] == [{"field_name": "delay_days", "value": 2, "unit": "day",
                                "source_text": "delayed by 2 days"}]
    assert result["suggested_type"] == "transport_disruption"


def test_registered_transport_type_and_port_subtype_are_accepted() -> None:
    result = intake._validate_output(response([], subtype="port_disruption"), DESCRIPTION, SCHEMAS)
    assert result["suggested_type"] == "transport_disruption"
    assert result["suggested_subtype"] == "port_disruption"


def test_invalid_scenario_type_is_rejected_even_if_it_is_a_subtype() -> None:
    with pytest.raises(intake.IntakeInvalidOutput, match="invalid scenario type"):
        intake._validate_output(response([], scenario_type="route_disruption", subtype="port_disruption"),
                                DESCRIPTION, SCHEMAS)


def test_recognized_but_unsupported_scenario_type_is_not_remapped() -> None:
    result = intake._validate_output(response([], scenario_type="tariff_change", subtype=None), DESCRIPTION, SCHEMAS)
    assert result["suggested_type"] == "tariff_change"
    assert result["suggested_subtype"] is None


def test_subtype_must_be_supported_for_selected_scenario_type() -> None:
    with pytest.raises(intake.IntakeInvalidOutput, match="unsupported subtype"):
        intake._validate_output(response([], scenario_type="tariff_change", subtype="port_disruption"),
                                DESCRIPTION, SCHEMAS)


def test_output_schema_uses_registered_enum_and_native_field_types() -> None:
    schema = intake._output_schema(SCHEMAS)
    assert schema["properties"]["suggested_type"]["enum"] == [
        *(scenario_type.value for scenario_type in ScenarioType), None,
    ]
    supported_subtypes = intake._supported_subtypes(SCHEMAS)
    assert schema["properties"]["suggested_subtype"]["enum"] == [
        *(subtype for values in supported_subtypes.values() for subtype in values), None,
    ]
    items = schema["properties"]["facts"]["items"]["anyOf"]
    day_field = next(item for item in items if item["properties"]["field_name"]["const"] == "original_arrival_day")
    assert day_field["properties"]["value"] == {"type": "integer", "minimum": 1}
    assert day_field["properties"]["unit"]["const"] == "day"

    def keys(value: object) -> set[str]:
        if isinstance(value, dict):
            return set(value) | set().union(*(keys(child) for child in value.values()))
        if isinstance(value, list):
            return set().union(*(keys(child) for child in value))
        return set()

    assert not ({"if", "then", "oneOf"} & keys(schema))


def test_unknown_field_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    mock_model(monkeypatch, response([{"field_name": "invented_route", "value": "Suez", "unit": None,
                                      "source_text": "shipment"}]))
    with pytest.raises(intake.IntakeExtractionError, match="unknown analyzer field"):
        intake.extract_intake(DESCRIPTION, SCHEMAS, enabled=True, timeout=2)


@pytest.mark.parametrize(("field", "value", "unit"), [
    ("delay_days", 2, "hours"),
    ("delay_days", 2.5, "day"),
    ("delay_days", "two", "day"),
])
def test_existing_schema_checks_reject_invalid_unit_and_value(
    monkeypatch: pytest.MonkeyPatch, field: str, value: object, unit: str
) -> None:
    mock_model(monkeypatch, response([{"field_name": field, "value": value, "unit": unit,
                                      "source_text": "delayed by 2 days"}]))
    with pytest.raises(intake.IntakeExtractionError, match="unsupported (unit|value)"):
        intake.extract_intake(DESCRIPTION, SCHEMAS, enabled=True, timeout=2)


SHIPMENT_DESCRIPTION = (
    "A shipment identified as SHIP-TEST-301 was originally scheduled to arrive on Day 8 but is now "
    "expected to arrive on Day 11 because of a port strike. The port disruption is affecting the "
    "shipment's planned arrival."
)


def test_shortest_exact_identifier_source_span_is_accepted() -> None:
    fact = {"field_name": "affected_shipment_id", "value": "SHIP-TEST-301", "unit": None,
            "source_text": "SHIP-TEST-301"}
    result = intake._validate_output(response([fact], subtype="port_disruption"), SHIPMENT_DESCRIPTION, SCHEMAS)
    assert result["facts"][0]["source_text"] == "SHIP-TEST-301"


def test_capitalization_mismatch_in_source_span_is_rejected() -> None:
    fact = {"field_name": "affected_shipment_id", "value": "SHIP-TEST-301", "unit": None,
            "source_text": "a shipment identified as SHIP-TEST-301"}
    with pytest.raises(intake.IntakeInvalidOutput, match="does not occur"):
        intake._validate_output(response([fact], subtype="port_disruption"), SHIPMENT_DESCRIPTION, SCHEMAS)


def test_whitespace_mismatch_in_source_span_is_rejected() -> None:
    fact = {"field_name": "delay_days", "value": 2, "unit": "day", "source_text": "delayed  by 2 days"}
    with pytest.raises(intake.IntakeInvalidOutput, match="does not occur"):
        intake._validate_output(response([fact]), DESCRIPTION, SCHEMAS)


def test_valid_arrival_day_source_spans_are_accepted() -> None:
    facts = [
        {"field_name": "original_arrival_day", "value": 8, "unit": "day",
         "source_text": "originally scheduled to arrive on Day 8"},
        {"field_name": "new_arrival_day", "value": 11, "unit": "day",
         "source_text": "expected to arrive on Day 11"},
    ]
    result = intake._validate_output(response(facts, subtype="port_disruption"), SHIPMENT_DESCRIPTION, SCHEMAS)
    assert [fact["value"] for fact in result["facts"]] == [8, 11]


@pytest.mark.parametrize(("fact", "message"), [
    ({"field_name": "delay_days", "value": 2, "unit": "day"}, "malformed fact"),
    ({"field_name": "delay_days", "value": 2, "unit": "day", "source_text": ""}, "does not occur"),
    ({"field_name": "delay_days", "value": 2, "unit": "day", "source_text": "delayed for 2 days"}, "does not occur"),
])
def test_missing_or_invented_source_text_is_rejected(fact: dict[str, object], message: str) -> None:
    with pytest.raises(intake.IntakeInvalidOutput, match=message):
        intake._validate_output(response([fact]), DESCRIPTION, SCHEMAS)


def test_duplicate_fact_proposals_are_rejected() -> None:
    description = "Shipment delayed by 2 days, with another 3 days expected."
    facts = [
        {"field_name": "delay_days", "value": 2, "unit": "day", "source_text": "delayed by 2 days"},
        {"field_name": "delay_days", "value": 3, "unit": "day", "source_text": "3 days expected"},
    ]
    with pytest.raises(intake.IntakeInvalidOutput, match="same field more than once"):
        intake._validate_output(response(facts), description, SCHEMAS)


def test_explicit_empty_scheduled_receipts_is_a_grounded_native_array() -> None:
    description = "There are no scheduled receipts for this shipment."
    fact = {"field_name": "scheduled_receipts", "value": [], "unit": "inventory_units",
            "source_text": "no scheduled receipts"}
    result = intake._validate_output(response([fact]), description, SCHEMAS)
    assert result["facts"][0]["value"] == []


def test_disruptions_are_native_objects_with_registered_fields() -> None:
    description = "Disruption DIS-RED-SEA closes SEG-RED-SEA starting Day 1 for 14 days."
    disruption = {"disruption_id": "DIS-RED-SEA", "kind": "closure", "element_id": "SEG-RED-SEA",
                  "start_day": 1, "duration_days": 14}
    fact = {"field_name": "disruptions", "value": [disruption], "unit": None, "source_text": description[:-1]}
    result = intake._validate_output(response([fact]), description, SCHEMAS)
    assert result["facts"][0]["value"] == [disruption]
    assert isinstance(result["facts"][0]["value"], list)


def test_extraction_prompt_requires_character_exact_source_spans(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}
    monkeypatch.setattr(intake, "_active_model", lambda _timeout: "local-model")

    def capture_prompt(_path: str, body: dict[str, object], _timeout: int) -> dict[str, object]:
        captured["prompt"] = body["messages"][0]["content"]  # type: ignore[index]
        return {"choices": [{"message": {"content": response([])}}]}

    monkeypatch.setattr(intake, "_post", capture_prompt)
    intake.extract_intake(SHIPMENT_DESCRIPTION, SCHEMAS, enabled=True, timeout=2)
    prompt = str(captured["prompt"])
    for instruction in (
        "exact contiguous substring copied from the original description",
        "including capitalization, whitespace, and punctuation",
        "Never paraphrase, lowercase, normalize, reconstruct, or add words",
        "use the shortest exact span containing the identifier itself",
        "use the shortest exact phrase that establishes the value",
        "omit that fact",
        "Never emit the same field_name more than once",
        "Leave absent facts out rather than guessing",
        "Map an explicitly stated shipment identifier to affected_shipment_id",
        '"ready to depart on Day N" maps to ready_day, never original_arrival_day',
        "original_arrival_day is the originally scheduled arrival",
        "new_arrival_day is the revised expected arrival",
        "delay_days is only a delay duration explicitly stated",
        "Never calculate delay_days from two arrival dates",
        "native empty JSON array []",
        "Do not treat silence about receipts as an empty list",
        "native JSON array of native JSON objects, never a JSON-encoded string",
        "disruption_id, kind, element_id, start_day, and duration_days",
        "Never stringify nested arrays or objects",
        "Never infer shipment_quantity from inventory",
        "If any required disruption value is absent, omit that disruption object",
    ):
        assert instruction in prompt


def test_string_day_is_rejected_and_integer_day_is_accepted() -> None:
    fact = {"field_name": "original_arrival_day", "value": "10", "unit": "day", "source_text": "Day 10"}
    with pytest.raises(intake.IntakeInvalidOutput, match="unsupported value"):
        intake._validate_output(response([fact], subtype="port_disruption"), "Originally due Day 10", SCHEMAS)
    fact["value"] = 10
    result = intake._validate_output(response([fact], subtype="port_disruption"), "Originally due Day 10", SCHEMAS)
    assert result["facts"][0]["value"] == 10


def test_empty_extraction_is_valid(monkeypatch: pytest.MonkeyPatch) -> None:
    mock_model(monkeypatch, response([]))
    assert intake.extract_intake(DESCRIPTION, SCHEMAS, enabled=True, timeout=2)["facts"] == []


def test_lm_studio_timeout_is_reported_as_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    def timeout(*_args: object, **_kwargs: object) -> None:
        raise TimeoutError

    monkeypatch.setattr(intake, "urlopen", timeout)
    with pytest.raises(intake.IntakeProviderUnavailable, match="unavailable"):
        intake.extract_intake(DESCRIPTION, SCHEMAS, enabled=True, timeout=1)


def test_lm_studio_http_error_is_distinct_and_does_not_expose_body(monkeypatch: pytest.MonkeyPatch) -> None:
    def rejected(*_args: object, **_kwargs: object) -> None:
        raise HTTPError("http://127.0.0.1:1234/v1/chat/completions", 400, "Bad Request", None,
                        BytesIO(b"sensitive provider response"))

    monkeypatch.setattr(intake, "urlopen", rejected)
    with pytest.raises(intake.IntakeProviderError, match="HTTP 400") as raised:
        intake._post("/chat/completions", {"model": "local"}, timeout=1)
    assert "sensitive provider response" not in str(raised.value)


def test_connection_error_is_distinct_from_http_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def disconnected(*_args: object, **_kwargs: object) -> None:
        raise URLError("connection refused")

    monkeypatch.setattr(intake, "urlopen", disconnected)
    with pytest.raises(intake.IntakeProviderUnavailable, match="unavailable"):
        intake._post("/chat/completions", {"model": "local"}, timeout=1)


def test_disabled_extraction_is_reported_without_network_access() -> None:
    with pytest.raises(intake.IntakeExtractionError, match="disabled"):
        intake.extract_intake(DESCRIPTION, SCHEMAS, enabled=False, timeout=1)
