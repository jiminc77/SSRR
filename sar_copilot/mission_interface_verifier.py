"""MAVLink mission-interface readiness checks for PX4 SITL endpoints."""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlparse
import socket


DEFAULT_MAVLINK_TCP_ENDPOINT = "tcp://127.0.0.1:5760"
MAVLINK_V1_MAGIC = 0xFE
MAVLINK_V2_MAGIC = 0xFD


@dataclass(frozen=True)
class MissionInterfaceEndpoint:
    """Parsed MAVLink mission-interface endpoint."""

    protocol: str
    host: str
    port: int

    @property
    def uri(self) -> str:
        return f"{self.protocol}://{self.host}:{self.port}"


@dataclass(frozen=True)
class MissionInterfaceReadiness:
    """Result of checking MAVLink mission-interface connectivity/readiness."""

    endpoint: MissionInterfaceEndpoint
    connected: bool
    heartbeat_observed: bool
    protocol_version: str | None
    error: str | None = None

    @property
    def passed(self) -> bool:
        return self.connected and self.heartbeat_observed

    @property
    def reason(self) -> str:
        if self.passed:
            return (
                f"MAVLink mission interface ready at {self.endpoint.uri}: "
                f"{self.protocol_version} heartbeat observed"
            )
        if self.error:
            return f"MAVLink mission interface not ready at {self.endpoint.uri}: {self.error}"
        if not self.connected:
            return f"MAVLink mission interface not connected at {self.endpoint.uri}"
        return f"MAVLink mission interface connected at {self.endpoint.uri} without heartbeat"

    def to_dict(self) -> dict[str, object]:
        return {
            "endpoint": self.endpoint.uri,
            "connected": self.connected,
            "heartbeat_observed": self.heartbeat_observed,
            "protocol_version": self.protocol_version,
            "passed": self.passed,
            "reason": self.reason,
        }


def parse_mavlink_endpoint(endpoint_uri: str) -> MissionInterfaceEndpoint:
    """Parse a MAVLink TCP endpoint URI."""

    parsed = urlparse(endpoint_uri)
    if parsed.scheme != "tcp":
        raise ValueError("mission interface endpoint must use tcp://")
    if not parsed.hostname:
        raise ValueError("mission interface endpoint must include a host")
    if parsed.port is None:
        raise ValueError("mission interface endpoint must include a port")
    return MissionInterfaceEndpoint(
        protocol=parsed.scheme,
        host=parsed.hostname,
        port=parsed.port,
    )


def verify_mavlink_mission_interface(
    endpoint_uri: str = DEFAULT_MAVLINK_TCP_ENDPOINT,
    *,
    timeout_seconds: float = 2.0,
) -> MissionInterfaceReadiness:
    """Connect to a MAVLink TCP endpoint and require a MAVLink frame marker."""

    endpoint = parse_mavlink_endpoint(endpoint_uri)
    try:
        with socket.create_connection(
            (endpoint.host, endpoint.port),
            timeout=timeout_seconds,
        ) as connection:
            connection.settimeout(timeout_seconds)
            first_byte = connection.recv(1)
    except OSError as exc:
        return MissionInterfaceReadiness(
            endpoint=endpoint,
            connected=False,
            heartbeat_observed=False,
            protocol_version=None,
            error=str(exc),
        )

    protocol_version = _mavlink_protocol_version(first_byte)
    return MissionInterfaceReadiness(
        endpoint=endpoint,
        connected=True,
        heartbeat_observed=protocol_version is not None,
        protocol_version=protocol_version,
        error=None if protocol_version is not None else _invalid_marker_error(first_byte),
    )


def _mavlink_protocol_version(first_byte: bytes) -> str | None:
    if first_byte == bytes((MAVLINK_V1_MAGIC,)):
        return "MAVLink v1"
    if first_byte == bytes((MAVLINK_V2_MAGIC,)):
        return "MAVLink v2"
    return None


def _invalid_marker_error(first_byte: bytes) -> str:
    if not first_byte:
        return "endpoint closed before MAVLink heartbeat frame"
    return f"unexpected MAVLink frame marker 0x{first_byte[0]:02x}"
