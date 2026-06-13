import ast
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from sar_copilot import web_backend


REQUIRED_PAYLOAD_KEYS = {
    "milestone_id",
    "remote_root",
    "service_status",
    "ui_panels",
    "implemented_capabilities",
    "deferred_capabilities",
}

EXPECTED_ENDPOINTS = {
    "health": "/api/health",
    "state": "/api/state",
    "capabilities": "/api/capabilities",
    "world": "/api/world",
    "evaluation": "/api/evaluation/summary",
}

REQUIRED_PANEL_KEYS = {"id", "label", "status", "enabled", "note"}
EXPECTED_AVAILABLE_CAPABILITIES = {
    "approval_gate": "Operator approval gate",
    "gazebo_disaster_world": "Gazebo disaster world",
    "live_gazebo_camera": "Live Gazebo camera stream",
    "live_mavlink_position": "Live MAVLink position stream",
    "mission_preview": "Mission preview generation",
    "parser": "Codex OAuth natural-language parser",
    "px4_gazebo_mavlink_execution": "PX4/Gazebo/MAVLink execution job",
    "run_id_artifact_logging": "Run-id artifact logging",
    "ui_evidence_flow": "Browser-verified UI evidence flow",
}
EXPECTED_DEFERRED_CAPABILITIES: dict[str, str] = {}

REQUIRED_STATIC_UI_FILES = {
    "index.html": (
        "seed5-1-live-demo",
        "/styles.css",
        "/app.js",
        "live-camera-image",
        "Live drone camera",
        "2D map with live vehicle",
        "incident-map",
        "Selected building / ROI",
        "No building selected",
        "No ROI selected",
        "command-input",
        "Parser ready",
        "approve-execute",
        "execution-status-badge",
        "Preview gated; approval required",
    ),
    "app.js": (
        "/api/state",
        "/api/world",
        "/api/live/status",
        "/api/live/camera/stream.mjpg",
        "/api/seed5_4/execution/status",
        "renderCamera",
        "renderDrone",
        "selectedContext",
        "activeRunId",
        "seed53DemoState",
        "pre_approval_mission_upload_calls",
        "pre_approval_mission_start_calls",
        "succeeded_camera_roi_action",
    ),
    "styles.css": (
        ".console-shell",
        ".console-grid",
        ".panel",
        ".camera-panel",
        ".map-panel",
        ".context-panel",
        ".command-panel",
        ".status-panel",
        ".log-panel",
        ".camera-frame",
        ".map-road.blocked",
        ".map-marker.drone",
        ".contract-output",
    ),
}

FORBIDDEN_BACKEND_IMPORT_ROOTS = {
    "aiohttp",
    "bottle",
    "django",
    "fastapi",
    "flask",
    "gazebo",
    "mavsdk",
    "node",
    "px4",
    "quart",
    "requests",
    "sanic",
    "starlette",
    "tornado",
    "uvicorn",
}


class WebBackendTestCase(unittest.TestCase):
    """Shared in-process setup for standard-library backend tests."""

    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.web_root = Path(self.tempdir.name)
        (self.web_root / "index.html").write_text(
            "<main>operator console skeleton</main>",
            encoding="utf-8",
        )
        (self.web_root / "app.js").write_text(
            "const state = 'skeleton';",
            encoding="utf-8",
        )
        (self.web_root / "styles.css").write_text(
            "main { display: block; }",
            encoding="utf-8",
        )

    def assert_json_response(
        self,
        response: web_backend.JsonResponse,
        *,
        status_code: int,
        endpoint: str | None = None,
    ) -> dict[str, object]:
        self.assertEqual(response.status_code, status_code)
        self.assertEqual(
            response.headers["Content-Type"],
            "application/json; charset=utf-8",
        )
        payload = json.loads(response.body)
        self.assertIsInstance(payload, dict)
        if endpoint is not None:
            self.assertEqual(payload["endpoint"], endpoint)
        return payload


class WebBackendPayloadTest(WebBackendTestCase):
    def assert_common_payload_structure(
        self,
        payload: dict[str, object],
        *,
        endpoint: str,
    ) -> None:
        self.assertTrue(REQUIRED_PAYLOAD_KEYS.issubset(payload))
        self.assertEqual(payload["endpoint"], endpoint)
        self.assertEqual(
            payload["milestone_id"],
            "milestone_5_px4_gazebo_mavlink_bridge",
        )
        self.assertEqual(payload["remote_root"], "/home/jimin/Codex/Project-2")
        self.assertIsInstance(payload["service_status"], str)
        self.assertIsInstance(payload["implemented_capabilities"], list)
        self.assertIsInstance(payload["deferred_capabilities"], list)
        self.assertGreaterEqual(len(payload["implemented_capabilities"]), 1)
        self.assertGreaterEqual(len(payload["deferred_capabilities"]), 0)

        panels = payload["ui_panels"]
        self.assertIsInstance(panels, list)
        self.assertGreaterEqual(len(panels), 1)
        for panel in panels:
            with self.subTest(endpoint=endpoint, panel=panel):
                self.assertIsInstance(panel, dict)
                self.assertTrue(REQUIRED_PANEL_KEYS.issubset(panel))
                self.assertIsInstance(panel["id"], str)
                self.assertIsInstance(panel["label"], str)
                self.assertIsInstance(panel["status"], str)
                self.assertIsInstance(panel["enabled"], bool)
                self.assertIsInstance(panel["note"], str)

    def test_health_payload_has_machine_readable_json_structure(self) -> None:
        bridge = {"running": True, "pid_count": 1, "pids": [123], "pattern": "[s]eed5_1_live_bridge.py"}
        camera = {"status": "live", "last_update_age_seconds": 0.2}
        telemetry = {"status": "live", "last_update_age_seconds": 0.05}
        with mock.patch.object(web_backend, "_live_status_components", return_value=(bridge, camera, telemetry)):
            payload = web_backend.health_payload(remote_root="/home/jimin/Codex/Project-2")

        self.assert_common_payload_structure(
            payload,
            endpoint=EXPECTED_ENDPOINTS["health"],
        )
        self.assertIn("healthy", payload)
        self.assertIsInstance(payload["healthy"], bool)
        self.assertTrue(payload["healthy"])
        self.assertEqual(payload["live_bridge_process"], bridge)
        self.assertTrue(payload["live_status_summary"]["ok"])

    def test_live_freshness_marks_old_artifacts_stale(self) -> None:
        payload = {"status": "live", "last_update_age_seconds": 2.1}
        bridge = {"running": True}

        result = web_backend._freshness_status(payload, max_age_seconds=2.0, bridge_process=bridge)

        self.assertEqual(result["status"], "stale")
        self.assertFalse(result["live"])
        self.assertFalse(result["freshness"]["fresh"])
        self.assertEqual(result["freshness"]["reason"], "age_exceeds_threshold")

    def test_live_freshness_requires_bridge_process(self) -> None:
        payload = {"status": "live", "last_update_age_seconds": 0.1}
        bridge = {"running": False}

        result = web_backend._freshness_status(payload, max_age_seconds=2.0, bridge_process=bridge)

        self.assertEqual(result["status"], "unavailable")
        self.assertFalse(result["live"])
        self.assertEqual(result["freshness"]["reason"], "live_bridge_process_not_running")

    def test_state_payload_has_machine_readable_json_structure(self) -> None:
        payload = web_backend.state_payload(remote_root="/home/jimin/Codex/Project-2")

        self.assert_common_payload_structure(
            payload,
            endpoint=EXPECTED_ENDPOINTS["state"],
        )
        self.assertIn("operator_console", payload)
        self.assertIsInstance(payload["operator_console"], dict)
        console = payload["operator_console"]
        self.assertEqual(console["mode"], "seed5_4_mavros2_offboard_disaster_actionplan_demo")
        self.assertTrue(console["parser_enabled"])
        self.assertTrue(console["safety_checker_enabled"])
        self.assertTrue(console["mission_preview_enabled"])
        self.assertTrue(console["approval_enabled"])
        self.assertEqual(console["approval_scope"], "approval_launches_run_id_mavros2_offboard_execution_job")
        self.assertTrue(console["px4_gazebo_mavlink_bridge_enabled"])
        self.assertTrue(console["execution_job_enabled"])
        self.assertEqual(console["execution_status_endpoint"], "/api/seed5_4/execution/status?run_id=<run_id>")
        self.assertTrue(console["execution_enabled_after_approval"])
        self.assertFalse(console["mission_upload_enabled_after_approval"])
        self.assertFalse(console["mission_start_enabled_after_approval"])
        self.assertTrue(console["mavros2_offboard_enabled_after_approval"])
        self.assertFalse(console["vehicle_command_emitted_before_approval"])
        self.assertEqual(console["mavlink_upload_calls_before_approval"], 0)
        self.assertEqual(console["mission_start_calls_before_approval"], 0)
        self.assertTrue(console["run_id_artifacts_enabled"])
        self.assertFalse(console["real_drone_validation_enabled"])
        self.assertFalse(console["participant_user_study_enabled"])
        self.assertEqual(console["simulation_environment"], "PX4 SITL + Gazebo")
        self.assertNotIn("execution_disabled", console)
        self.assertIn("world_summary", payload)
        self.assertEqual(payload["world_summary"]["scenario_id"], "urban_collapse_v1")
        self.assertGreaterEqual(payload["world_summary"]["building_count"], 5)

    def test_capabilities_payload_has_machine_readable_json_structure(self) -> None:
        payload = web_backend.capabilities_payload(
            remote_root="/home/jimin/Codex/Project-2",
        )

        self.assert_common_payload_structure(
            payload,
            endpoint=EXPECTED_ENDPOINTS["capabilities"],
        )
        self.assertNotIn("operator_console", payload)
        self.assertNotIn("healthy", payload)

    def test_health_state_and_capabilities_payloads_share_required_contract(self) -> None:
        payloads = (
            web_backend.health_payload(remote_root="/home/jimin/Codex/Project-2"),
            web_backend.state_payload(remote_root="/home/jimin/Codex/Project-2"),
            web_backend.capabilities_payload(remote_root="/home/jimin/Codex/Project-2"),
        )

        for payload in payloads:
            with self.subTest(endpoint=payload["endpoint"]):
                self.assertTrue(REQUIRED_PAYLOAD_KEYS.issubset(payload))
                self.assertEqual(
                    payload["milestone_id"],
                    "milestone_5_px4_gazebo_mavlink_bridge",
                )
                self.assertIsInstance(payload["remote_root"], str)
                self.assertIsInstance(payload["service_status"], str)
                self.assertIsInstance(payload["ui_panels"], list)
                self.assertGreaterEqual(len(payload["ui_panels"]), 1)
                self.assertIsInstance(payload["implemented_capabilities"], list)
                self.assertIsInstance(payload["deferred_capabilities"], list)

    def test_live_demo_payloads_do_not_expose_stale_deferred_copy(self) -> None:
        payloads = (
            web_backend.health_payload(),
            web_backend.state_payload(),
            web_backend.capabilities_payload(),
            web_backend.world_api_payload(),
        )
        combined = json.dumps(payloads, sort_keys=True).lower()

        self.assertNotIn("simulated_offline", combined)
        self.assertNotIn("mission upload deferred", combined)
        self.assertNotIn("real_execution_disabled", combined)
        self.assertNotIn("milestone 4 disabled", combined)
        self.assertNotIn("dry-run bridge", combined)
        self.assertNotIn("execution is disabled", combined)

    def test_capabilities_payload_marks_available_and_deferred_work(self) -> None:
        payload = web_backend.capabilities_payload()
        capabilities = payload["capabilities"]

        self.assertEqual(
            set(capabilities),
            set(EXPECTED_AVAILABLE_CAPABILITIES) | set(EXPECTED_DEFERRED_CAPABILITIES),
        )

        for capability_id, expected_label in EXPECTED_AVAILABLE_CAPABILITIES.items():
            with self.subTest(capability_id=capability_id):
                capability = capabilities[capability_id]
                self.assertEqual(capability["id"], capability_id)
                self.assertEqual(capability["label"], expected_label)
                self.assertTrue(capability["available"])
                self.assertIn(
                    capability["status"],
                    {
                        "available",
                        "approval_gated_preview",
                        "available_execution_job",
                        "launches_execution_job",
                        "live_stream_available",
                        "live_world_loaded",
                    },
                )

        for capability_id, expected_label in EXPECTED_DEFERRED_CAPABILITIES.items():
            with self.subTest(capability_id=capability_id):
                capability = capabilities[capability_id]
                self.assertEqual(capability["id"], capability_id)
                self.assertEqual(capability["label"], expected_label)
                self.assertFalse(capability["available"])
                self.assertEqual(capability["status"], "deferred")
                self.assertIn("deferred", capability["reason"].lower())

    def test_deferred_capability_summary_is_empty_for_live_seed5_3_demo(self) -> None:
        payload = web_backend.capabilities_payload()

        self.assertEqual(payload["deferred_capabilities"], [])
        self.assertFalse(any(not item["available"] for item in payload["capabilities"].values()))

    def test_state_payload_marks_execution_controls_approval_gated(self) -> None:
        payload = web_backend.state_payload()

        self.assertEqual(
            payload["milestone_id"],
            "milestone_5_px4_gazebo_mavlink_bridge",
        )
        self.assertIsInstance(payload["remote_root"], str)
        self.assertIsInstance(payload["service_status"], str)
        self.assertIsInstance(payload["ui_panels"], list)
        self.assertTrue(all(isinstance(panel, dict) for panel in payload["ui_panels"]))
        console = payload["operator_console"]
        self.assertTrue(console["approval_enabled"])
        self.assertTrue(console["execution_job_enabled"])
        self.assertTrue(console["execution_enabled_after_approval"])
        self.assertEqual(console["mavlink_upload_calls_before_approval"], 0)
        self.assertEqual(console["mission_start_calls_before_approval"], 0)
        approval_panels = [
            panel for panel in payload["ui_panels"] if panel["id"] == "approval_control"
        ]
        self.assertEqual(len(approval_panels), 1)
        self.assertTrue(approval_panels[0]["enabled"])
        self.assertEqual(approval_panels[0]["status"], "launches_execution_job")

    def test_world_api_payload_exposes_machine_readable_disaster_world(self) -> None:
        payload = web_backend.world_api_payload(remote_root="/home/jimin/Codex/Project-2")

        self.assert_common_payload_structure(
            payload,
            endpoint=EXPECTED_ENDPOINTS["world"],
        )
        world = payload["world"]
        self.assertEqual(world["scenario_id"], "urban_collapse_v1")
        self.assertGreaterEqual(len(world["buildings"]), 5)
        self.assertIn(
            "bldg_apartment_east",
            {building["id"] for building in world["buildings"]},
        )
        self.assertIn(
            "road_main_avenue",
            {road["id"] for road in world["roads"] if road["status"] == "blocked"},
        )

    def test_json_response_for_supported_and_unknown_api_paths(self) -> None:
        response = web_backend.json_response_for_path("/api/health?probe=1")

        self.assert_json_response(
            response,
            status_code=200,
            endpoint="/api/health",
        )

        state = web_backend.json_response_for_path("/api/state")
        state_payload = self.assert_json_response(
            state,
            status_code=200,
            endpoint="/api/state",
        )
        self.assertIsInstance(state_payload["ui_panels"], list)

        world = web_backend.json_response_for_path("/api/world")
        world_payload = self.assert_json_response(
            world,
            status_code=200,
            endpoint="/api/world",
        )
        self.assertEqual(world_payload["world"]["scenario_id"], "urban_collapse_v1")

        evaluation = web_backend.json_response_for_path("/api/evaluation/summary")
        evaluation_payload = self.assert_json_response(
            evaluation,
            status_code=200,
            endpoint="/api/evaluation/summary",
        )
        self.assertEqual(
            evaluation_payload["milestone_id"],
            "milestone_6_evaluation_paper_evidence",
        )
        self.assertTrue(evaluation_payload["no_vehicle_command"])
        self.assertFalse(evaluation_payload["real_drone_validation"])
        self.assertFalse(evaluation_payload["participant_user_study"])
        self.assertTrue(evaluation_payload["simulation_only"])

        parse = web_backend.json_response_for_path(
            "/api/parse?command_text=Check%20behind%20that%20building",
        )
        parse_payload = self.assert_json_response(
            parse,
            status_code=200,
            endpoint="/api/parse",
        )
        self.assertTrue(parse_payload["ok"])
        self.assertTrue(parse_payload["schema_valid"])
        self.assertEqual(
            parse_payload["observation_contract"]["target"]["entity_id"],
            "bldg_apartment_east",
        )

        unsupported = web_backend.json_response_for_path(
            "/api/parse?command_text=Inspect%20the%20bridge",
        )
        unsupported_payload = self.assert_json_response(
            unsupported,
            status_code=400,
            endpoint="/api/parse",
        )
        self.assertFalse(unsupported_payload["ok"])
        self.assertFalse(unsupported_payload["schema_valid"])
        self.assertIsNone(unsupported_payload["observation_contract"])
        self.assertEqual(unsupported_payload["error"]["code"], "unsupported_command")

        missing = web_backend.json_response_for_path("/api/unknown")
        missing_payload = self.assert_json_response(missing, status_code=404)
        self.assertEqual(missing_payload["service_status"], "not_found")


    def test_llm_parse_api_payload_exposes_parser_without_execution(self) -> None:
        fixture = {
            "ok": True,
            "status": "parsed",
            "command_text": "return home",
            "selected_context": {"building_id": None, "roi_id": None, "source_view": "none"},
            "structured_command": {"status": "parsed", "normalized_intent": "return_home"},
            "observation_contract": {"task_type": "return_to_launch"},
            "schema_valid": True,
            "execution_enabled": False,
            "vehicle_command_emitted": False,
            "no_vehicle_command": True,
        }
        with mock.patch("sar_copilot.web_backend.parse_operator_command", return_value=fixture) as parser:
            status, payload = web_backend.llm_parse_api_payload(
                "/api/llm/parse?command_text=return%20home&source_view=none",
            )
        self.assertEqual(status, 200)
        self.assertEqual(payload["endpoint"], "/api/llm/parse")
        self.assertEqual(payload["status"], "parsed")
        self.assertFalse(payload["execution_enabled"])
        self.assertFalse(payload["vehicle_command_emitted"])
        self.assertTrue(payload["no_vehicle_command"])
        parser.assert_called_once()

    def test_static_file_response_serves_files_and_blocks_traversal(self) -> None:
        index = web_backend.static_file_response("/", web_root=self.web_root)
        self.assertEqual(index.status_code, 200)
        self.assertEqual(index.content_type, "text/html")
        self.assertEqual(index.body, b"<main>operator console skeleton</main>")

        script = web_backend.static_file_response("/app.js?v=1", web_root=self.web_root)
        self.assertEqual(script.status_code, 200)
        self.assertIn(script.content_type, {"text/javascript", "application/javascript"})
        self.assertEqual(script.body, b"const state = 'skeleton';")

        missing = web_backend.static_file_response("/missing.js", web_root=self.web_root)
        self.assertEqual(missing.status_code, 404)

        traversal = web_backend.static_file_response(
            "/../config/safety.yaml",
            web_root=self.web_root,
        )
        self.assertEqual(traversal.status_code, 403)

        encoded_traversal = web_backend.static_file_response(
            "/%2e%2e/config/safety.yaml",
            web_root=self.web_root,
        )
        self.assertEqual(encoded_traversal.status_code, 403)

    def test_route_path_dispatches_static_and_json_with_query_strings(self) -> None:
        status_code, content_type, body = web_backend.route_path("/api/capabilities?probe=1")

        self.assertEqual(status_code, 200)
        self.assertEqual(content_type, "application/json")
        self.assertEqual(json.loads(body)["endpoint"], "/api/capabilities")

        world_status, world_content_type, world_body = web_backend.route_path(
            "/api/world?scenario=urban_collapse_v1",
        )
        self.assertEqual(world_status, 200)
        self.assertEqual(world_content_type, "application/json")
        self.assertEqual(json.loads(world_body)["world"]["scenario_id"], "urban_collapse_v1")

        parse_status, parse_content_type, parse_body = web_backend.route_path(
            "/api/parse?command_text=Return%20to%20launch",
        )
        self.assertEqual(parse_status, 200)
        self.assertEqual(parse_content_type, "application/json")
        parse_payload = json.loads(parse_body)
        self.assertEqual(parse_payload["endpoint"], "/api/parse")
        self.assertEqual(parse_payload["observation_contract"]["task_type"], "return_to_launch")

        preview_status, preview_content_type, preview_body = web_backend.route_path(
            "/api/mission/preview?command_text=Return%20to%20launch",
        )
        self.assertEqual(preview_status, 200)
        self.assertEqual(preview_content_type, "application/json")
        preview_payload = json.loads(preview_body)
        self.assertEqual(preview_payload["endpoint"], "/api/mission/preview")
        self.assertEqual(preview_payload["mission_preview"]["task_type"], "return_to_launch")
        self.assertFalse(preview_payload["vehicle_command_emitted"])

        with mock.patch.object(web_backend, "check_integration_readiness", return_value=_ready_readiness()):
            integration_status, integration_content_type, integration_body = web_backend.route_path(
                "/api/integration/mission_plan?command_text=Return%20to%20launch&operator_id=operator_seed5",
            )
        self.assertEqual(integration_status, 200)
        self.assertEqual(integration_content_type, "application/json")
        integration_payload = json.loads(integration_body)
        self.assertEqual(integration_payload["endpoint"], "/api/integration/mission_plan")
        self.assertEqual(integration_payload["integration_status"], "dry_run_plan_ready")
        self.assertFalse(integration_payload["vehicle_command_emitted"])

    def test_preview_api_returns_contract_preview_safety_and_gate(self) -> None:
        response = web_backend.json_response_for_path(
            "/api/mission/preview?command_text=Check%20behind%20that%20building",
        )
        payload = self.assert_json_response(
            response,
            status_code=200,
            endpoint="/api/mission/preview",
        )

        self.assertTrue(payload["ok"])
        self.assertTrue(payload["parse_result"]["schema_valid"])
        self.assertEqual(payload["observation_contract"]["task_type"], "inspect_side")
        self.assertEqual(payload["mission_preview"]["preview_id"], "preview-check-behind-that-building")
        self.assertEqual(payload["mission_preview"]["execution_status"], "preview_only")
        self.assertEqual(payload["mission_preview"]["target_entity_id"], "bldg_apartment_east")
        self.assertEqual(payload["safety_report"]["safety_status"], "passed")
        self.assertTrue(payload["approval_gate"]["can_approve"])
        self.assertTrue(payload["execution_disabled"])
        self.assertTrue(payload["no_vehicle_command"])
        self.assertFalse(payload["vehicle_command_emitted"])

    def test_preview_api_returns_structured_parse_error_without_preview(self) -> None:
        response = web_backend.json_response_for_path(
            "/api/mission/preview?command_text=Inspect%20the%20bridge",
        )
        payload = self.assert_json_response(
            response,
            status_code=400,
            endpoint="/api/mission/preview",
        )

        self.assertFalse(payload["ok"])
        self.assertEqual(payload["execution_status"], "blocked_parse_error")
        self.assertIsNone(payload["mission_preview"])
        self.assertIsNone(payload["observation_contract"])
        self.assertEqual(payload["error"]["code"], "unsupported_command")
        self.assertFalse(payload["approval_gate"]["can_approve"])

    def test_approval_api_approves_safe_preview_and_writes_temp_log(self) -> None:
        with tempfile.TemporaryDirectory() as dirname:
            status_code, payload = web_backend.mission_approval_api_payload(
                "/api/mission/approve?command_text=Return%20to%20launch&operator_id=operator_seed4",
                approval_log_path=Path(dirname) / "approvals.jsonl",
                timestamp="2026-06-07T00:00:00Z",
            )

            self.assertEqual(status_code, 200)
            self.assertEqual(payload["endpoint"], "/api/mission/approve")
            self.assertEqual(payload["approval_status"], "approved_preview_only")
            self.assertEqual(payload["approval_record"]["operator_id"], "operator_seed4")
            self.assertEqual(payload["artifact_log_record"]["record_type"], "approved_preview")
            self.assertFalse(payload["execution_enabled"])
            self.assertFalse(payload["vehicle_command_emitted"])
            log_path = Path(payload["approval_log_path"])
            first_lines = log_path.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(first_lines), 1)

            status_code, repeated = web_backend.mission_approval_api_payload(
                "/api/mission/approve?command_text=Return%20to%20launch&operator_id=operator_seed4",
                approval_log_path=log_path,
                timestamp="2026-06-07T00:00:00Z",
            )
            self.assertEqual(status_code, 200)
            self.assertEqual(repeated["artifact_log_record"], payload["artifact_log_record"])
            self.assertEqual(len(log_path.read_text(encoding="utf-8").splitlines()), 2)

    def test_approval_api_blocks_parse_error_and_unsafe_without_approved_record(self) -> None:
        status_code, parse_payload = web_backend.mission_approval_api_payload(
            "/api/mission/approve?command_text=Inspect%20the%20bridge&operator_id=operator_seed4",
            timestamp="2026-06-07T00:00:00Z",
        )
        self.assertEqual(status_code, 400)
        self.assertEqual(parse_payload["approval_status"], "blocked_parse_error")
        self.assertIsNone(parse_payload["mission_preview"])
        self.assertIsNone(parse_payload["artifact_log_record"])
        self.assertEqual(parse_payload["blocked_audit_record"]["record_type"], "blocked_parse_error")

        unsafe_report = {
            "safety_status": "failed",
            "passed": False,
            "checks": [{"check_id": "altitude_bounds", "passed": False, "reason": "fixture"}],
            "execution_disabled": True,
            "vehicle_command_emitted": False,
            "no_vehicle_command": True,
        }
        with mock.patch.object(web_backend, "evaluate_preview_safety", return_value=unsafe_report):
            status_code, unsafe_payload = web_backend.mission_approval_api_payload(
                "/api/mission/approve?command_text=Return%20to%20launch&operator_id=operator_seed4",
                timestamp="2026-06-07T00:00:00Z",
            )
        self.assertEqual(status_code, 409)
        self.assertEqual(unsafe_payload["approval_status"], "blocked_unsafe")
        self.assertIsNone(unsafe_payload["artifact_log_record"])
        self.assertEqual(unsafe_payload["blocked_audit_record"]["record_type"], "blocked_unsafe")

    def test_integration_readiness_api_returns_safe_status_metadata(self) -> None:
        with mock.patch.object(web_backend, "check_integration_readiness", return_value=_blocked_readiness()):
            status_code, payload = web_backend.integration_readiness_api_payload()

        self.assertEqual(status_code, 200)
        self.assertEqual(payload["endpoint"], "/api/integration/readiness")
        self.assertEqual(payload["integration_status"], "blocked_integration_unavailable")
        self.assertFalse(payload["readiness_report"]["overall_ready"])
        self.assertIn("px4_sitl_executable", payload["readiness_report"]["failed_probe_names"])
        self.assertFalse(payload["execution_enabled"])
        self.assertFalse(payload["vehicle_command_emitted"])
        self.assertTrue(payload["no_vehicle_command"])
        self.assertGreaterEqual(len(payload["observed_environment_limitations"]), 1)

    def test_evaluation_summary_api_returns_required_read_only_payload(self) -> None:
        status_code, payload = web_backend.evaluation_summary_api_payload()

        self.assertEqual(status_code, 200)
        self.assertEqual(payload["endpoint"], "/api/evaluation/summary")
        self.assertEqual(payload["milestone_id"], "milestone_6_evaluation_paper_evidence")
        self.assertIn("evaluation_summary", payload)
        self.assertIn("aggregate_metrics", payload)
        self.assertIn("px4_sitl_gazebo_mavlink_evidence", payload)
        self.assertIn("paper_evidence_claims", payload)
        self.assertIn("limitations", payload)
        self.assertTrue(payload["no_vehicle_command"])
        self.assertFalse(payload["real_drone_validation"])
        self.assertFalse(payload["participant_user_study"])
        self.assertTrue(payload["simulation_only"])
        self.assertEqual(payload["aggregate_metrics"]["command_count"], 4)
        ack = payload["px4_sitl_gazebo_mavlink_evidence"]["mission_upload_ack"]
        self.assertEqual(ack["requested_sequences"], [0, 1])
        self.assertEqual(ack["ack_type"], 0)
        self.assertEqual(ack["ack_name"], "MAV_MISSION_ACCEPTED")
        self.assertEqual(ack["coordinate_source"], "GLOBAL_POSITION_INT")

    def test_integration_mission_plan_api_returns_dry_run_plan_when_readiness_ready(self) -> None:
        status_code, payload = web_backend.integration_mission_plan_api_payload(
            "/api/integration/mission_plan?command_text=Show%20surroundings%20from%20above%20that%20building&operator_id=operator_seed5",
            readiness_report=_ready_readiness(),
            timestamp="2026-06-07T00:00:00Z",
        )

        self.assertEqual(status_code, 200)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["endpoint"], "/api/integration/mission_plan")
        self.assertEqual(payload["integration_status"], "dry_run_plan_ready")
        self.assertEqual(payload["artifact_log_record"]["record_type"], "integration_plan")
        self.assertEqual(payload["mavlink_mission_plan"]["mission_item_count"], 4)
        self.assertTrue(payload["mavlink_mission_plan"]["dry_run"])
        self.assertTrue(payload["mavlink_mission_plan"]["no_send"])
        self.assertFalse(payload["execution_enabled"])
        self.assertFalse(payload["vehicle_command_emitted"])
        self.assertTrue(payload["no_vehicle_command"])
        self.assertNotEqual(payload["artifact_log_record"]["record_type"], "executed_vehicle_command")

    def test_integration_mission_plan_api_blocks_parse_error_and_unavailable_stack(self) -> None:
        parse_status, parse_payload = web_backend.integration_mission_plan_api_payload(
            "/api/integration/mission_plan?command_text=Inspect%20the%20bridge&operator_id=operator_seed5",
            readiness_report=_ready_readiness(),
            timestamp="2026-06-07T00:00:00Z",
        )
        self.assertEqual(parse_status, 400)
        self.assertEqual(parse_payload["integration_status"], "blocked_parse_error")
        self.assertEqual(parse_payload["artifact_log_record"]["record_type"], "blocked_parse_error")
        self.assertIsNone(parse_payload["mavlink_mission_plan"])
        self.assertFalse(parse_payload["vehicle_command_emitted"])

        unavailable_status, unavailable_payload = web_backend.integration_mission_plan_api_payload(
            "/api/integration/mission_plan?command_text=Return%20to%20launch&operator_id=operator_seed5",
            readiness_report=_blocked_readiness(),
            timestamp="2026-06-07T00:00:00Z",
        )
        self.assertEqual(unavailable_status, 409)
        self.assertEqual(unavailable_payload["integration_status"], "blocked_integration_unavailable")
        self.assertEqual(
            unavailable_payload["artifact_log_record"]["record_type"],
            "blocked_integration_unavailable",
        )
        self.assertIsNone(unavailable_payload["mavlink_mission_plan"])
        self.assertFalse(unavailable_payload["execution_enabled"])
        self.assertFalse(unavailable_payload["vehicle_command_emitted"])
        self.assertTrue(unavailable_payload["no_vehicle_command"])

    def test_static_operator_console_files_are_present(self) -> None:
        project_root = Path(web_backend.__file__).resolve().parents[1]
        web_root = project_root / "web"

        for filename, required_markers in REQUIRED_STATIC_UI_FILES.items():
            with self.subTest(filename=filename):
                static_file = web_root / filename
                self.assertTrue(static_file.is_file(), f"missing static UI file: {static_file}")
                content = static_file.read_text(encoding="utf-8")
                self.assertGreater(len(content.strip()), 0)
                for marker in required_markers:
                    self.assertIn(marker, content)

    def test_backend_module_uses_no_external_web_framework_imports(self) -> None:
        source = Path(web_backend.__file__).read_text(encoding="utf-8")
        tree = ast.parse(source)
        imported_roots: set[str] = set()

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported_roots.update(
                    alias.name.partition(".")[0].lower()
                    for alias in node.names
                )
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported_roots.add(node.module.partition(".")[0].lower())

        for forbidden in FORBIDDEN_BACKEND_IMPORT_ROOTS:
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, imported_roots)

    def test_backend_module_contains_no_deferred_dependency_imports(self) -> None:
        source = Path(web_backend.__file__).read_text(encoding="utf-8").lower()

        forbidden_terms = ("fastapi", "flask", "mavsdk", "import px4", "import gazebo")
        for forbidden in forbidden_terms:
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, source)

    def test_seed5_3_approval_launches_execution_job_after_approval(self) -> None:
        preview_payload = {
            "run_id": "seed5_3_test_run",
            "execution_run_id": "seed5_3_test_run",
            "preview_present": True,
            "safety_report": {"passed": True, "safety_status": "passed"},
            "mission_preview": {"preview_id": "preview-test", "contract_id": "contract-test"},
            "command_text": "check behind that building",
            "selected_context": {"building_id": "bldg_apartment_east", "roi_id": None, "source_view": "map"},
            "execution_policy": {"actual_px4_execution": True, "execution_class": "actual_px4_selected_viewpoint_local_move"},
        }
        approval_record = {
            "run_id": "seed5_3_test_run",
            "approval_status": "approved_for_execution",
        }
        job_record = {
            "run_id": "seed5_3_test_run",
            "status": "running",
            "job_state": "running",
            "actual_px4_execution": True,
        }
        with mock.patch.object(web_backend, "build_seed5_3_preview", return_value=preview_payload) as build_mock, \
             mock.patch.object(web_backend, "approve_for_execution", return_value=approval_record) as approve_mock, \
             mock.patch.object(web_backend, "launch_seed5_3_execution_job", return_value=job_record) as launch_mock:
            status_code, payload = web_backend.seed5_3_approval_api_payload(
                "/api/seed5_3/approve?command_text=check%20behind%20that%20building&selected_building_id=bldg_apartment_east&operator_id=operator_test"
            )

        self.assertEqual(status_code, 200)
        self.assertEqual(payload["run_id"], "seed5_3_test_run")
        self.assertEqual(payload["approval_status"], "approved_for_execution")
        self.assertEqual(payload["execution_status"], "running")
        self.assertEqual(payload["execution_job"], job_record)
        self.assertEqual(payload["mavlink_upload_calls_before_approval"], 0)
        self.assertEqual(payload["mission_start_calls_before_approval"], 0)
        build_mock.assert_called_once()
        approve_mock.assert_called_once()
        launch_mock.assert_called_once()

    def test_seed5_3_approval_test_mode_does_not_launch_job(self) -> None:
        preview_payload = {
            "run_id": "seed5_3_test_no_launch",
            "execution_run_id": "seed5_3_test_no_launch",
            "preview_present": True,
            "safety_report": {"passed": True, "safety_status": "passed"},
            "mission_preview": {"preview_id": "preview-test", "contract_id": "contract-test"},
            "command_text": "zoom in on that area",
            "selected_context": {"building_id": None, "roi_id": "roi_target_rooftop_01_camera_view_alpha", "source_view": "map"},
        }
        approval_record = {"run_id": "seed5_3_test_no_launch", "approval_status": "approved_for_execution"}
        with mock.patch.object(web_backend, "build_seed5_3_preview", return_value=preview_payload), \
             mock.patch.object(web_backend, "approve_for_execution", return_value=approval_record), \
             mock.patch.object(web_backend, "launch_seed5_3_execution_job") as launch_mock:
            status_code, payload = web_backend.seed5_3_approval_api_payload(
                "/api/seed5_3/approve?command_text=zoom%20in%20on%20that%20area&selected_roi_id=roi_target_rooftop_01_camera_view_alpha",
                launch_job=False,
            )

        self.assertEqual(status_code, 200)
        self.assertEqual(payload["execution_job"]["status"], "not_launched_test_mode")
        launch_mock.assert_not_called()

    def test_operator_console_labels_seed5_3_approval_gate_before_execution(self) -> None:
        project_root = Path(web_backend.__file__).resolve().parents[1]
        ui_copy = " ".join(
            (
                (project_root / "web" / "index.html").read_text(encoding="utf-8"),
                (project_root / "web" / "app.js").read_text(encoding="utf-8"),
            )
        ).lower()

        self.assertIn("parser ready", ui_copy)
        self.assertIn("natural-language command", ui_copy)
        self.assertIn("preview gated; approval required", ui_copy)
        self.assertIn("approve / execute", ui_copy)
        self.assertIn("/api/seed5_4/preview", ui_copy)
        self.assertIn("/api/seed5_4/approve", ui_copy)
        self.assertIn("/api/seed5_4/execution/status", ui_copy)
        self.assertIn("pre_approval_mission_upload_calls", ui_copy)
        self.assertIn("pre_approval_mission_start_calls", ui_copy)
        self.assertIn("execution-status-badge", ui_copy)

    def test_operator_console_uses_live_camera_and_map_contract(self) -> None:
        project_root = Path(web_backend.__file__).resolve().parents[1]
        ui_copy = " ".join(
            (
                (project_root / "web" / "index.html").read_text(encoding="utf-8"),
                (project_root / "web" / "app.js").read_text(encoding="utf-8"),
            )
        ).lower()

        self.assertIn("live gazebo camera", ui_copy)
        self.assertIn("2d incident map with live drone marker", ui_copy)
        self.assertIn("selected_context", ui_copy)
        self.assertIn("/api/live/status", ui_copy)
        self.assertNotIn("simulated offline", ui_copy)
        self.assertNotIn("camera stream unavailable", ui_copy)
        self.assertNotIn("disaster map unavailable", ui_copy)


def _ready_readiness():
    return {
        "endpoint": "tcp://127.0.0.1:5760",
        "host": "AILAB-jimin",
        "px4": {
            "name": "px4",
            "passed": True,
            "failed_probe_names": [],
            "reasons": [],
            "probes": [],
        },
        "gazebo": {
            "name": "gazebo",
            "passed": True,
            "failed_probe_names": [],
            "reasons": [],
            "probes": [],
        },
        "mavlink": {
            "name": "mavlink",
            "endpoint": "tcp://127.0.0.1:5760",
            "connected": True,
            "heartbeat_observed": True,
            "protocol_version": "MAVLink v2",
            "passed": True,
            "reason": "MAVLink heartbeat fixture ready",
        },
        "overall_ready": True,
        "failed_probe_names": [],
        "reasons": [],
        "integration_status": "ready_for_dry_run_bridge",
        "execution_enabled": False,
        "vehicle_command_emitted": False,
        "no_vehicle_command": True,
    }


def _blocked_readiness():
    payload = _ready_readiness()
    payload["px4"] = {
        "name": "px4",
        "passed": False,
        "failed_probe_names": ["px4_sitl_executable"],
        "reasons": ["PX4 SITL executable unavailable in fixture"],
        "probes": [],
    }
    payload["overall_ready"] = False
    payload["failed_probe_names"] = ["px4_sitl_executable"]
    payload["reasons"] = ["PX4 SITL executable unavailable in fixture"]
    payload["integration_status"] = "blocked_integration_unavailable"
    return payload


if __name__ == "__main__":
    unittest.main()
