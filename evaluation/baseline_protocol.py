from dataclasses import dataclass
from pathlib import Path
import json


DEFAULT_BASELINE_PROTOCOL_PATH = Path(__file__).with_name("baseline_protocol.yaml")
REQUIRED_KEYS = {
    "schema_version",
    "timing_rules",
    "interaction_count_rules",
    "baseline_tool_assumptions",
    "per_task_measurements",
    "per_task_recording_format",
    "aggregate_reduction",
}
REQUIRED_KEY_TYPES = {
    "schema_version": str,
    "timing_rules": dict,
    "interaction_count_rules": dict,
    "baseline_tool_assumptions": dict,
    "per_task_measurements": list,
    "per_task_recording_format": dict,
    "aggregate_reduction": dict,
}
REQUIRED_TIMING_EVENT_KEYS = {"id", "actor", "occurs_when"}
REQUIRED_INTERACTION_COUNT_RULE_KEYS = {
    "counting_unit",
    "counted_events",
    "excluded_events",
}
REQUIRED_COUNTED_EVENT_KEYS = {
    "id",
    "actor",
    "count_increment",
    "counted_when",
}
REQUIRED_EXCLUDED_EVENT_KEYS = {"id", "excluded_when"}
REQUIRED_RECORDING_FORMAT_KEYS = {"record_type", "required_fields"}
REQUIRED_TASK_RECORD_FIELDS = {
    "task_id": "string",
    "workflow": "string",
    "setup_time_seconds": "number",
    "interaction_count": "integer",
}
REQUIRED_RECORD_FIELD_KEYS = {"type", "description"}
REQUIRED_AGGREGATE_REDUCTION_KEYS = {
    "metric",
    "calculation",
    "minimum_required_fraction",
    "total_across_five_tasks",
}
REQUIRED_TOTAL_REDUCTION_KEYS = {
    "scripted_task_count",
    "group_by",
    "manual_total",
    "copilot_total",
    "reduction_fraction",
    "pass_condition",
}
REQUIRED_TOTAL_WORKFLOW_KEYS = {"workflow", "sum_field"}
REQUIRED_REDUCTION_FRACTION_KEYS = {
    "formula",
    "requires_manual_total_greater_than",
}
REQUIRED_PASS_CONDITION_KEYS = {"operator", "threshold_fraction"}


@dataclass(frozen=True)
class BaselineProtocol:
    schema_version: str
    timing_rules: dict
    interaction_count_rules: dict
    baseline_tool_assumptions: dict
    per_task_measurements: list
    per_task_recording_format: dict
    aggregate_reduction: dict


def load_baseline_protocol(path: str | Path = DEFAULT_BASELINE_PROTOCOL_PATH) -> BaselineProtocol:
    raw_protocol = json.loads(Path(path).read_text(encoding="utf-8"))
    missing = REQUIRED_KEYS - raw_protocol.keys()
    if missing:
        raise ValueError(f"Missing baseline protocol keys: {', '.join(sorted(missing))}")
    invalid_types = [
        key
        for key, expected_type in REQUIRED_KEY_TYPES.items()
        if not isinstance(raw_protocol[key], expected_type)
    ]
    if invalid_types:
        raise TypeError(
            "Invalid baseline protocol value types: "
            + ", ".join(sorted(invalid_types))
        )
    measurement_window = raw_protocol["timing_rules"].get("measurement_window")
    if not isinstance(measurement_window, dict):
        raise ValueError("Missing timing_rules measurement_window")
    for event_name in ("start_event", "stop_event"):
        event = measurement_window.get(event_name)
        if not isinstance(event, dict):
            raise ValueError(f"Missing timing_rules measurement_window {event_name}")
        missing_event_keys = REQUIRED_TIMING_EVENT_KEYS - event.keys()
        if missing_event_keys:
            raise ValueError(
                f"Missing timing event keys for {event_name}: "
                + ", ".join(sorted(missing_event_keys))
            )
        invalid_event_keys = [
            key
            for key in REQUIRED_TIMING_EVENT_KEYS
            if not isinstance(event[key], str) or not event[key].strip()
        ]
        if invalid_event_keys:
            raise TypeError(
                f"Invalid timing event values for {event_name}: "
                + ", ".join(sorted(invalid_event_keys))
            )

    interaction_rules = raw_protocol["interaction_count_rules"]
    missing_interaction_rule_keys = (
        REQUIRED_INTERACTION_COUNT_RULE_KEYS - interaction_rules.keys()
    )
    if missing_interaction_rule_keys:
        raise ValueError(
            "Missing interaction_count_rules keys: "
            + ", ".join(sorted(missing_interaction_rule_keys))
        )
    if (
        not isinstance(interaction_rules["counting_unit"], str)
        or not interaction_rules["counting_unit"].strip()
    ):
        raise TypeError("Invalid interaction_count_rules counting_unit")
    for event_list_name in ("counted_events", "excluded_events"):
        if not isinstance(interaction_rules[event_list_name], list):
            raise TypeError(f"Invalid interaction_count_rules {event_list_name}")
        if not interaction_rules[event_list_name]:
            raise ValueError(f"Empty interaction_count_rules {event_list_name}")

    for event in interaction_rules["counted_events"]:
        if not isinstance(event, dict):
            raise TypeError("Invalid interaction_count_rules counted_events entry")
        missing_counted_event_keys = REQUIRED_COUNTED_EVENT_KEYS - event.keys()
        if missing_counted_event_keys:
            raise ValueError(
                "Missing counted interaction event keys: "
                + ", ".join(sorted(missing_counted_event_keys))
            )
        invalid_string_keys = [
            key
            for key in ("id", "actor", "counted_when")
            if not isinstance(event[key], str) or not event[key].strip()
        ]
        if invalid_string_keys:
            raise TypeError(
                "Invalid counted interaction event values: "
                + ", ".join(sorted(invalid_string_keys))
            )
        if not isinstance(event["count_increment"], int) or event["count_increment"] <= 0:
            raise TypeError("Invalid counted interaction event count_increment")

    for event in interaction_rules["excluded_events"]:
        if not isinstance(event, dict):
            raise TypeError("Invalid interaction_count_rules excluded_events entry")
        missing_excluded_event_keys = REQUIRED_EXCLUDED_EVENT_KEYS - event.keys()
        if missing_excluded_event_keys:
            raise ValueError(
                "Missing excluded interaction event keys: "
                + ", ".join(sorted(missing_excluded_event_keys))
            )
        invalid_excluded_keys = [
            key
            for key in REQUIRED_EXCLUDED_EVENT_KEYS
            if not isinstance(event[key], str) or not event[key].strip()
        ]
        if invalid_excluded_keys:
            raise TypeError(
                "Invalid excluded interaction event values: "
                + ", ".join(sorted(invalid_excluded_keys))
            )

    recording_format = raw_protocol["per_task_recording_format"]
    missing_recording_format_keys = REQUIRED_RECORDING_FORMAT_KEYS - recording_format.keys()
    if missing_recording_format_keys:
        raise ValueError(
            "Missing per_task_recording_format keys: "
            + ", ".join(sorted(missing_recording_format_keys))
        )
    if (
        not isinstance(recording_format["record_type"], str)
        or not recording_format["record_type"].strip()
    ):
        raise TypeError("Invalid per_task_recording_format record_type")
    required_fields = recording_format["required_fields"]
    if not isinstance(required_fields, dict):
        raise TypeError("Invalid per_task_recording_format required_fields")
    missing_record_fields = REQUIRED_TASK_RECORD_FIELDS.keys() - required_fields.keys()
    if missing_record_fields:
        raise ValueError(
            "Missing per-task record fields: "
            + ", ".join(sorted(missing_record_fields))
        )
    for field_name, expected_type in REQUIRED_TASK_RECORD_FIELDS.items():
        field_schema = required_fields[field_name]
        if not isinstance(field_schema, dict):
            raise TypeError(f"Invalid per-task record field schema: {field_name}")
        missing_field_schema_keys = REQUIRED_RECORD_FIELD_KEYS - field_schema.keys()
        if missing_field_schema_keys:
            raise ValueError(
                f"Missing per-task record field schema keys for {field_name}: "
                + ", ".join(sorted(missing_field_schema_keys))
            )
        if field_schema["type"] != expected_type:
            raise TypeError(f"Invalid per-task record field type: {field_name}")
        if (
            not isinstance(field_schema["description"], str)
            or not field_schema["description"].strip()
        ):
            raise TypeError(f"Invalid per-task record field description: {field_name}")
    workflow_schema = required_fields["workflow"]
    if not isinstance(workflow_schema.get("allowed_values"), list) or not workflow_schema[
        "allowed_values"
    ]:
        raise ValueError("Missing per-task workflow allowed_values")
    if any(
        not isinstance(workflow, str) or not workflow.strip()
        for workflow in workflow_schema["allowed_values"]
    ):
        raise TypeError("Invalid per-task workflow allowed_values")
    for numeric_field_name in ("setup_time_seconds", "interaction_count"):
        minimum = required_fields[numeric_field_name].get("minimum")
        if not isinstance(minimum, int | float) or minimum < 0:
            raise TypeError(f"Invalid per-task record minimum: {numeric_field_name}")

    aggregate_reduction = raw_protocol["aggregate_reduction"]
    missing_aggregate_keys = REQUIRED_AGGREGATE_REDUCTION_KEYS - aggregate_reduction.keys()
    if missing_aggregate_keys:
        raise ValueError(
            "Missing aggregate_reduction keys: "
            + ", ".join(sorted(missing_aggregate_keys))
        )
    if aggregate_reduction["metric"] not in REQUIRED_TASK_RECORD_FIELDS:
        raise ValueError("Invalid aggregate_reduction metric")
    if aggregate_reduction["metric"] != "interaction_count":
        raise ValueError("aggregate_reduction metric must be interaction_count")
    if (
        not isinstance(aggregate_reduction["calculation"], str)
        or not aggregate_reduction["calculation"].strip()
    ):
        raise TypeError("Invalid aggregate_reduction calculation")
    if (
        not isinstance(aggregate_reduction["minimum_required_fraction"], int | float)
        or not 0 <= aggregate_reduction["minimum_required_fraction"] <= 1
    ):
        raise TypeError("Invalid aggregate_reduction minimum_required_fraction")

    total_reduction = aggregate_reduction["total_across_five_tasks"]
    if not isinstance(total_reduction, dict):
        raise TypeError("Invalid aggregate_reduction total_across_five_tasks")
    missing_total_keys = REQUIRED_TOTAL_REDUCTION_KEYS - total_reduction.keys()
    if missing_total_keys:
        raise ValueError(
            "Missing total_across_five_tasks keys: "
            + ", ".join(sorted(missing_total_keys))
        )
    if total_reduction["scripted_task_count"] != 5:
        raise ValueError("total_across_five_tasks scripted_task_count must be 5")
    if total_reduction["group_by"] != "workflow":
        raise ValueError("total_across_five_tasks group_by must be workflow")

    allowed_workflows = set(workflow_schema["allowed_values"])
    for total_name, expected_workflow in (
        ("manual_total", "manual_qgroundcontrol_style_setup"),
        ("copilot_total", "operator_copilot"),
    ):
        total_definition = total_reduction[total_name]
        if not isinstance(total_definition, dict):
            raise TypeError(f"Invalid total_across_five_tasks {total_name}")
        missing_total_definition_keys = REQUIRED_TOTAL_WORKFLOW_KEYS - total_definition.keys()
        if missing_total_definition_keys:
            raise ValueError(
                f"Missing total_across_five_tasks {total_name} keys: "
                + ", ".join(sorted(missing_total_definition_keys))
            )
        if total_definition["workflow"] != expected_workflow:
            raise ValueError(f"Invalid total_across_five_tasks {total_name} workflow")
        if total_definition["workflow"] not in allowed_workflows:
            raise ValueError(f"Unknown total_across_five_tasks {total_name} workflow")
        if total_definition["sum_field"] != aggregate_reduction["metric"]:
            raise ValueError(f"Invalid total_across_five_tasks {total_name} sum_field")

    reduction_fraction = total_reduction["reduction_fraction"]
    if not isinstance(reduction_fraction, dict):
        raise TypeError("Invalid total_across_five_tasks reduction_fraction")
    missing_reduction_fraction_keys = (
        REQUIRED_REDUCTION_FRACTION_KEYS - reduction_fraction.keys()
    )
    if missing_reduction_fraction_keys:
        raise ValueError(
            "Missing total_across_five_tasks reduction_fraction keys: "
            + ", ".join(sorted(missing_reduction_fraction_keys))
        )
    if reduction_fraction["formula"] != aggregate_reduction["calculation"]:
        raise ValueError("total_across_five_tasks reduction_fraction formula mismatch")
    if (
        not isinstance(reduction_fraction["requires_manual_total_greater_than"], int | float)
        or reduction_fraction["requires_manual_total_greater_than"] < 0
    ):
        raise TypeError(
            "Invalid total_across_five_tasks requires_manual_total_greater_than"
        )

    pass_condition = total_reduction["pass_condition"]
    if not isinstance(pass_condition, dict):
        raise TypeError("Invalid total_across_five_tasks pass_condition")
    missing_pass_condition_keys = REQUIRED_PASS_CONDITION_KEYS - pass_condition.keys()
    if missing_pass_condition_keys:
        raise ValueError(
            "Missing total_across_five_tasks pass_condition keys: "
            + ", ".join(sorted(missing_pass_condition_keys))
        )
    if pass_condition["operator"] != ">=":
        raise ValueError("Invalid total_across_five_tasks pass_condition operator")
    if pass_condition["threshold_fraction"] != aggregate_reduction["minimum_required_fraction"]:
        raise ValueError("total_across_five_tasks threshold_fraction mismatch")

    return BaselineProtocol(
        schema_version=raw_protocol["schema_version"],
        timing_rules=raw_protocol["timing_rules"],
        interaction_count_rules=raw_protocol["interaction_count_rules"],
        baseline_tool_assumptions=raw_protocol["baseline_tool_assumptions"],
        per_task_measurements=raw_protocol["per_task_measurements"],
        per_task_recording_format=raw_protocol["per_task_recording_format"],
        aggregate_reduction=raw_protocol["aggregate_reduction"],
    )
