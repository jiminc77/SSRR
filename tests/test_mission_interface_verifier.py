import unittest
from unittest.mock import patch

from sar_copilot.mission_interface_verifier import (
    MAVLINK_V2_MAGIC,
    parse_mavlink_endpoint,
    verify_mavlink_mission_interface,
)


class MissionInterfaceVerifierTest(unittest.TestCase):
    def test_parse_mavlink_endpoint_requires_tcp_host_and_port(self) -> None:
        endpoint = parse_mavlink_endpoint("tcp://127.0.0.1:5760")

        self.assertEqual(endpoint.protocol, "tcp")
        self.assertEqual(endpoint.host, "127.0.0.1")
        self.assertEqual(endpoint.port, 5760)
        self.assertEqual(endpoint.uri, "tcp://127.0.0.1:5760")

        with self.assertRaises(ValueError):
            parse_mavlink_endpoint("udp://127.0.0.1:14540")
        with self.assertRaises(ValueError):
            parse_mavlink_endpoint("tcp://127.0.0.1")

    def test_mavlink_mission_interface_passes_with_mocked_sitl_heartbeat(
        self,
    ) -> None:
        endpoint_uri = "tcp://127.0.0.1:5760"
        mocked_endpoint = _MockMavlinkEndpoint(bytes((MAVLINK_V2_MAGIC, 0, 0, 0)))

        with patch(
            "sar_copilot.mission_interface_verifier.socket.create_connection",
            return_value=mocked_endpoint,
        ) as create_connection:
            result = verify_mavlink_mission_interface(
                endpoint_uri,
                timeout_seconds=1.0,
            )

        self.assertTrue(result.passed)
        self.assertTrue(result.connected)
        self.assertTrue(result.heartbeat_observed)
        self.assertEqual(result.protocol_version, "MAVLink v2")
        self.assertIn("MAVLink mission interface ready", result.reason)
        self.assertEqual(result.to_dict()["endpoint"], endpoint_uri)
        create_connection.assert_called_once_with(("127.0.0.1", 5760), timeout=1.0)
        self.assertEqual(mocked_endpoint.timeout_seconds, 1.0)

    def test_mavlink_mission_interface_rejects_non_mavlink_endpoint(self) -> None:
        with patch(
            "sar_copilot.mission_interface_verifier.socket.create_connection",
            return_value=_MockMavlinkEndpoint(b"not mavlink"),
        ):
            result = verify_mavlink_mission_interface(
                "tcp://127.0.0.1:5760",
                timeout_seconds=1.0,
            )

        self.assertFalse(result.passed)
        self.assertTrue(result.connected)
        self.assertFalse(result.heartbeat_observed)
        self.assertIsNone(result.protocol_version)
        self.assertIn("unexpected MAVLink frame marker", result.reason)


class _MockMavlinkEndpoint:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload
        self.timeout_seconds: float | None = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        return None

    def settimeout(self, timeout_seconds: float) -> None:
        self.timeout_seconds = timeout_seconds

    def recv(self, byte_count: int) -> bytes:
        return self._payload[:byte_count]


if __name__ == "__main__":
    unittest.main()
