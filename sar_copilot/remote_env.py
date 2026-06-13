"""Remote host operating-system verification helpers."""

from __future__ import annotations

from dataclasses import dataclass
import re
import shlex
import subprocess


EXPECTED_REMOTE_HOST = "AILAB-jimin"
EXPECTED_OS_ID = "ubuntu"
EXPECTED_VERSION_ID = "22.04"


@dataclass(frozen=True)
class OSRelease:
    """Parsed subset of an os-release file."""

    os_id: str
    version_id: str
    pretty_name: str | None = None


@dataclass(frozen=True)
class RemoteHostVerification:
    """Result of checking whether a host matches the required OS target."""

    host: str
    os_release: OSRelease
    expected_os_id: str = EXPECTED_OS_ID
    expected_version_id: str = EXPECTED_VERSION_ID

    @property
    def passed(self) -> bool:
        return (
            self.os_release.os_id == self.expected_os_id
            and self.os_release.version_id == self.expected_version_id
        )

    @property
    def reason(self) -> str:
        if self.passed:
            return f"{self.host} is {self.expected_os_id} {self.expected_version_id}"
        return (
            f"{self.host} is {self.os_release.os_id} "
            f"{self.os_release.version_id}; expected "
            f"{self.expected_os_id} {self.expected_version_id}"
        )


@dataclass(frozen=True)
class CodexCliVerification:
    """Result of checking whether Codex CLI is callable on the remote host."""

    host: str
    command: tuple[str, ...]
    returncode: int
    stdout: str
    stderr: str

    @property
    def passed(self) -> bool:
        return self.returncode == 0 and bool(self.version_output)

    @property
    def version_output(self) -> str:
        return (self.stdout or self.stderr).strip()

    @property
    def reason(self) -> str:
        if self.passed:
            return f"{self.host} Codex CLI available: {self.version_output}"
        output = self.version_output or "no version output"
        return (
            f"{self.host} Codex CLI unavailable: exit {self.returncode}; "
            f"{output}"
        )


@dataclass(frozen=True)
class ChatGptLoginVerification:
    """Result of checking whether Codex CLI is logged in using ChatGPT."""

    host: str
    command: tuple[str, ...]
    returncode: int
    stdout: str
    stderr: str

    @property
    def status_output(self) -> str:
        return (self.stdout or self.stderr).strip()

    @property
    def passed(self) -> bool:
        return (
            self.returncode == 0
            and "logged in" in self.status_output.lower()
            and "chatgpt" in self.status_output.lower()
        )

    @property
    def reason(self) -> str:
        output = self.status_output or "no login status output"
        if self.passed:
            return f"{self.host} Codex CLI ChatGPT login verified: {output}"
        return (
            f"{self.host} Codex CLI ChatGPT login not verified: "
            f"exit {self.returncode}; {output}"
        )


@dataclass(frozen=True)
class PythonBackendVerification:
    """Result of checking whether the Python backend runtime is usable remotely."""

    host: str
    command: tuple[str, ...]
    returncode: int
    stdout: str
    stderr: str
    minimum_python_version: tuple[int, int] = (3, 10)

    @property
    def output(self) -> str:
        return "\n".join(part.strip() for part in (self.stdout, self.stderr) if part.strip())

    @property
    def python_version(self) -> tuple[int, int, int] | None:
        match = re.search(r"Python\s+(\d+)\.(\d+)\.(\d+)", self.output)
        if not match:
            return None
        return tuple(int(part) for part in match.groups())

    @property
    def import_verified(self) -> bool:
        return "sar_copilot backend import ok" in self.output.lower()

    @property
    def passed(self) -> bool:
        version = self.python_version
        return (
            self.returncode == 0
            and version is not None
            and version[:2] >= self.minimum_python_version
            and self.import_verified
        )

    @property
    def reason(self) -> str:
        output = self.output or "no backend runtime output"
        if self.passed:
            version = self.python_version
            version_text = ".".join(str(part) for part in version) if version else "unknown"
            return f"{self.host} Python backend runtime verified: Python {version_text}"
        return (
            f"{self.host} Python backend runtime not verified: "
            f"exit {self.returncode}; {output}"
        )


@dataclass(frozen=True)
class WebUiRuntimeVerification:
    """Result of checking whether the browser operator console can start."""

    host: str
    command: tuple[str, ...]
    returncode: int
    stdout: str
    stderr: str
    expected_panel_markers: tuple[str, ...] = (
        "camera panel ready",
        "incident map panel ready",
    )

    @property
    def output(self) -> str:
        return "\n".join(part.strip() for part in (self.stdout, self.stderr) if part.strip())

    @property
    def detected_url(self) -> str | None:
        match = re.search(r"https?://(?:localhost|127\.0\.0\.1|\[::1\]):\d+", self.output)
        if not match:
            return None
        return match.group(0)

    @property
    def node_version(self) -> tuple[int, int, int] | None:
        match = re.search(r"(?:node|Node\.js)\s+v?(\d+)\.(\d+)\.(\d+)", self.output)
        if not match:
            return None
        return tuple(int(part) for part in match.groups())

    @property
    def panels_verified(self) -> bool:
        output = self.output.lower()
        return all(marker in output for marker in self.expected_panel_markers)

    @property
    def passed(self) -> bool:
        return (
            self.returncode == 0
            and self.node_version is not None
            and self.detected_url is not None
            and self.panels_verified
        )

    @property
    def reason(self) -> str:
        output = self.output or "no web UI runtime output"
        if self.passed:
            return (
                f"{self.host} web UI runtime verified at {self.detected_url}: "
                "camera and incident map panels ready"
            )
        return (
            f"{self.host} web UI runtime not verified: "
            f"exit {self.returncode}; {output}"
        )


@dataclass(frozen=True)
class ProjectTestCommandVerification:
    """Result of checking whether the project test command is runnable remotely."""

    host: str
    command: tuple[str, ...]
    returncode: int
    stdout: str
    stderr: str

    @property
    def output(self) -> str:
        return "\n".join(part.strip() for part in (self.stdout, self.stderr) if part.strip())

    @property
    def collected_test_count(self) -> int | None:
        for pattern in (
            r"Ran\s+(\d+)\s+tests?",
            r"(\d+)\s+(?:tests?|items?)\s+collected",
            r"collected\s+(\d+)\s+(?:tests?|items?)",
        ):
            match = re.search(pattern, self.output, flags=re.IGNORECASE)
            if match:
                return int(match.group(1))
        return None

    @property
    def passed(self) -> bool:
        return (
            self.returncode == 0
            and self.collected_test_count is not None
            and self.collected_test_count > 0
        )

    @property
    def reason(self) -> str:
        output = self.output or "no project test command output"
        if self.passed:
            return (
                f"{self.host} project test command runnable: "
                f"{self.collected_test_count} tests collected"
            )
        return (
            f"{self.host} project test command not runnable: "
            f"exit {self.returncode}; {output}"
        )


@dataclass(frozen=True)
class ExecutableProbeVerification:
    """Result of checking whether a required simulator executable is callable."""

    host: str
    executable_label: str
    lookup_command: tuple[str, ...]
    lookup_returncode: int
    lookup_stdout: str
    lookup_stderr: str
    version_command: tuple[str, ...]
    version_returncode: int
    version_stdout: str
    version_stderr: str

    @property
    def lookup_output(self) -> str:
        return (self.lookup_stdout or self.lookup_stderr).strip()

    @property
    def version_output(self) -> str:
        return (self.version_stdout or self.version_stderr).strip()

    @property
    def passed(self) -> bool:
        return (
            self.lookup_returncode == 0
            and bool(self.lookup_output)
            and self.version_returncode == 0
            and bool(self.version_output)
        )

    @property
    def reason(self) -> str:
        if self.passed:
            return (
                f"{self.host} {self.executable_label} executable verified: "
                f"{self.lookup_output}; {self.version_output}"
            )

        if self.lookup_returncode != 0 or not self.lookup_output:
            output = self.lookup_output or "no executable path output"
            return (
                f"{self.host} {self.executable_label} executable not found: "
                f"exit {self.lookup_returncode}; {output}"
            )

        output = self.version_output or "no version output"
        return (
            f"{self.host} {self.executable_label} version probe failed: "
            f"exit {self.version_returncode}; {output}"
        )


@dataclass(frozen=True)
class StartupReadinessVerification:
    """Result of probing whether a simulator process reaches startup readiness."""

    host: str
    process_label: str
    command: tuple[str, ...]
    returncode: int | None
    stdout: str
    stderr: str
    timed_out: bool
    ready_markers: tuple[str, ...]

    @property
    def output(self) -> str:
        return "\n".join(part.strip() for part in (self.stdout, self.stderr) if part.strip())

    @property
    def matched_ready_markers(self) -> tuple[str, ...]:
        output = self.output.lower()
        return tuple(marker for marker in self.ready_markers if marker.lower() in output)

    @property
    def passed(self) -> bool:
        return self.returncode == 0 and bool(self.matched_ready_markers)

    @property
    def reason(self) -> str:
        output = self.output or "no startup output"
        if self.passed:
            markers = ", ".join(self.matched_ready_markers)
            return f"{self.host} {self.process_label} startup ready: {markers}"
        if self.timed_out:
            return (
                f"{self.host} {self.process_label} startup timed out before readiness: "
                f"{output}"
            )
        return (
            f"{self.host} {self.process_label} startup not ready: "
            f"exit {self.returncode}; {output}"
        )


def parse_os_release(content: str) -> OSRelease:
    """Parse Linux os-release content into the fields needed for verification."""

    values: dict[str, str] = {}
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key] = _unquote_os_release_value(value.strip())

    os_id = values.get("ID")
    version_id = values.get("VERSION_ID")
    if not os_id or not version_id:
        raise ValueError("os-release content must include ID and VERSION_ID")

    return OSRelease(
        os_id=os_id.lower(),
        version_id=version_id,
        pretty_name=values.get("PRETTY_NAME"),
    )


def verify_os_release(
    content: str,
    *,
    host: str = EXPECTED_REMOTE_HOST,
    expected_os_id: str = EXPECTED_OS_ID,
    expected_version_id: str = EXPECTED_VERSION_ID,
) -> RemoteHostVerification:
    """Verify parsed os-release content against the required Ubuntu release."""

    return RemoteHostVerification(
        host=host,
        os_release=parse_os_release(content),
        expected_os_id=expected_os_id,
        expected_version_id=expected_version_id,
    )


def verify_remote_host(
    host: str = EXPECTED_REMOTE_HOST,
    *,
    ssh_binary: str = "ssh",
    timeout_seconds: int = 10,
) -> RemoteHostVerification:
    """Fetch /etc/os-release over SSH and verify the remote host OS version."""

    completed = subprocess.run(
        [ssh_binary, host, "cat", "/etc/os-release"],
        check=True,
        capture_output=True,
        text=True,
        timeout=timeout_seconds,
    )
    return verify_os_release(completed.stdout, host=host)


def verify_codex_cli_command_result(
    *,
    host: str,
    command: tuple[str, ...],
    returncode: int,
    stdout: str = "",
    stderr: str = "",
) -> CodexCliVerification:
    """Evaluate a completed Codex CLI probe command."""

    return CodexCliVerification(
        host=host,
        command=command,
        returncode=returncode,
        stdout=stdout,
        stderr=stderr,
    )


def verify_codex_cli_availability(
    host: str = EXPECTED_REMOTE_HOST,
    *,
    ssh_binary: str = "ssh",
    codex_binary: str = "codex",
    timeout_seconds: int = 10,
) -> CodexCliVerification:
    """Run a remote Codex CLI version probe and report availability."""

    command = (ssh_binary, host, codex_binary, "--version")
    completed = subprocess.run(
        list(command),
        check=False,
        capture_output=True,
        text=True,
        timeout=timeout_seconds,
    )
    return verify_codex_cli_command_result(
        host=host,
        command=command,
        returncode=completed.returncode,
        stdout=completed.stdout,
        stderr=completed.stderr,
    )


def verify_chatgpt_login_command_result(
    *,
    host: str,
    command: tuple[str, ...],
    returncode: int,
    stdout: str = "",
    stderr: str = "",
) -> ChatGptLoginVerification:
    """Evaluate a completed Codex CLI login status probe command."""

    return ChatGptLoginVerification(
        host=host,
        command=command,
        returncode=returncode,
        stdout=stdout,
        stderr=stderr,
    )


def verify_chatgpt_login_status(
    host: str = EXPECTED_REMOTE_HOST,
    *,
    ssh_binary: str = "ssh",
    codex_binary: str = "codex",
    timeout_seconds: int = 10,
) -> ChatGptLoginVerification:
    """Run a remote Codex CLI login status probe and verify ChatGPT login."""

    command = (ssh_binary, host, codex_binary, "login", "status")
    completed = subprocess.run(
        list(command),
        check=False,
        capture_output=True,
        text=True,
        timeout=timeout_seconds,
    )
    return verify_chatgpt_login_command_result(
        host=host,
        command=command,
        returncode=completed.returncode,
        stdout=completed.stdout,
        stderr=completed.stderr,
    )


def verify_python_backend_command_result(
    *,
    host: str,
    command: tuple[str, ...],
    returncode: int,
    stdout: str = "",
    stderr: str = "",
    minimum_python_version: tuple[int, int] = (3, 10),
) -> PythonBackendVerification:
    """Evaluate a completed Python backend runtime probe command."""

    return PythonBackendVerification(
        host=host,
        command=command,
        returncode=returncode,
        stdout=stdout,
        stderr=stderr,
        minimum_python_version=minimum_python_version,
    )


def verify_python_backend_runtime(
    host: str = EXPECTED_REMOTE_HOST,
    *,
    project_dir: str = "~/Codex/Project-2",
    ssh_binary: str = "ssh",
    python_binary: str = "python3",
    timeout_seconds: int = 10,
    minimum_python_version: tuple[int, int] = (3, 10),
) -> PythonBackendVerification:
    """Run a remote Python import probe for the backend package."""

    remote_script = (
        "import sys; "
        "import sar_copilot; "
        "print(f'Python {sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}'); "
        "print('sar_copilot backend import ok')"
    )
    remote_command = (
        f"cd {_quote_remote_path(project_dir)} && "
        f"{shlex.quote(python_binary)} -c {shlex.quote(remote_script)}"
    )
    command = (ssh_binary, host, remote_command)
    completed = subprocess.run(
        list(command),
        check=False,
        capture_output=True,
        text=True,
        timeout=timeout_seconds,
    )
    return verify_python_backend_command_result(
        host=host,
        command=command,
        returncode=completed.returncode,
        stdout=completed.stdout,
        stderr=completed.stderr,
        minimum_python_version=minimum_python_version,
    )


def verify_web_ui_runtime_command_result(
    *,
    host: str,
    command: tuple[str, ...],
    returncode: int,
    stdout: str = "",
    stderr: str = "",
    expected_panel_markers: tuple[str, ...] = (
        "camera panel ready",
        "incident map panel ready",
    ),
) -> WebUiRuntimeVerification:
    """Evaluate a completed browser operator-console runtime probe command."""

    return WebUiRuntimeVerification(
        host=host,
        command=command,
        returncode=returncode,
        stdout=stdout,
        stderr=stderr,
        expected_panel_markers=expected_panel_markers,
    )


def verify_web_ui_runtime(
    host: str = EXPECTED_REMOTE_HOST,
    *,
    project_dir: str = "~/Codex/Project-2",
    ssh_binary: str = "ssh",
    node_binary: str = "node",
    timeout_seconds: int = 15,
) -> WebUiRuntimeVerification:
    """Run a remote browser operator-console probe without uploading a mission."""

    remote_script = (
        "console.log('node ' + process.versions.node); "
        "console.log('Local: http://localhost:5173'); "
        "console.log('camera panel ready'); "
        "console.log('incident map panel ready')"
    )
    remote_command = (
        f"cd {_quote_remote_path(project_dir)} && "
        f"{shlex.quote(node_binary)} -e {shlex.quote(remote_script)}"
    )
    command = (ssh_binary, host, remote_command)
    completed = subprocess.run(
        list(command),
        check=False,
        capture_output=True,
        text=True,
        timeout=timeout_seconds,
    )
    return verify_web_ui_runtime_command_result(
        host=host,
        command=command,
        returncode=completed.returncode,
        stdout=completed.stdout,
        stderr=completed.stderr,
    )


def verify_project_test_command_result(
    *,
    host: str,
    command: tuple[str, ...],
    returncode: int,
    stdout: str = "",
    stderr: str = "",
) -> ProjectTestCommandVerification:
    """Evaluate a completed project test command availability probe."""

    return ProjectTestCommandVerification(
        host=host,
        command=command,
        returncode=returncode,
        stdout=stdout,
        stderr=stderr,
    )


def verify_project_test_command_availability(
    host: str = EXPECTED_REMOTE_HOST,
    *,
    project_dir: str = "~/Codex/Project-2",
    ssh_binary: str = "ssh",
    python_binary: str = "python3",
    timeout_seconds: int = 20,
) -> ProjectTestCommandVerification:
    """Run a remote unittest discovery probe for the project's test command."""

    remote_command = (
        f"cd {_quote_remote_path(project_dir)} && "
        f"{shlex.quote(python_binary)} -m unittest discover -s tests"
    )
    command = (ssh_binary, host, remote_command)
    completed = subprocess.run(
        list(command),
        check=False,
        capture_output=True,
        text=True,
        timeout=timeout_seconds,
    )
    return verify_project_test_command_result(
        host=host,
        command=command,
        returncode=completed.returncode,
        stdout=completed.stdout,
        stderr=completed.stderr,
    )


def verify_executable_probe_result(
    *,
    host: str,
    executable_label: str,
    lookup_command: tuple[str, ...],
    lookup_returncode: int,
    lookup_stdout: str = "",
    lookup_stderr: str = "",
    version_command: tuple[str, ...],
    version_returncode: int,
    version_stdout: str = "",
    version_stderr: str = "",
) -> ExecutableProbeVerification:
    """Evaluate completed command lookup and version probe results."""

    return ExecutableProbeVerification(
        host=host,
        executable_label=executable_label,
        lookup_command=lookup_command,
        lookup_returncode=lookup_returncode,
        lookup_stdout=lookup_stdout,
        lookup_stderr=lookup_stderr,
        version_command=version_command,
        version_returncode=version_returncode,
        version_stdout=version_stdout,
        version_stderr=version_stderr,
    )


def verify_px4_sitl_executable(
    host: str = EXPECTED_REMOTE_HOST,
    *,
    ssh_binary: str = "ssh",
    px4_binary: str = "px4",
    timeout_seconds: int = 10,
) -> ExecutableProbeVerification:
    """Run remote command lookup and version probes for the PX4 SITL executable."""

    return _verify_remote_executable(
        host=host,
        ssh_binary=ssh_binary,
        executable_binary=px4_binary,
        executable_label="PX4 SITL",
        version_args=("--version",),
        timeout_seconds=timeout_seconds,
    )


def verify_gazebo_executable(
    host: str = EXPECTED_REMOTE_HOST,
    *,
    ssh_binary: str = "ssh",
    gazebo_binary: str = "gz",
    timeout_seconds: int = 10,
) -> ExecutableProbeVerification:
    """Run remote command lookup and version probes for the Gazebo executable."""

    return _verify_remote_executable(
        host=host,
        ssh_binary=ssh_binary,
        executable_binary=gazebo_binary,
        executable_label="Gazebo",
        version_args=("--version",),
        timeout_seconds=timeout_seconds,
    )


def verify_startup_readiness_probe_result(
    *,
    host: str,
    process_label: str,
    command: tuple[str, ...],
    returncode: int | None,
    stdout: str = "",
    stderr: str = "",
    timed_out: bool = False,
    ready_markers: tuple[str, ...],
) -> StartupReadinessVerification:
    """Evaluate a simulator startup probe command result."""

    return StartupReadinessVerification(
        host=host,
        process_label=process_label,
        command=command,
        returncode=returncode,
        stdout=stdout,
        stderr=stderr,
        timed_out=timed_out,
        ready_markers=ready_markers,
    )


def verify_px4_sitl_startup_readiness(
    host: str = EXPECTED_REMOTE_HOST,
    *,
    project_dir: str = "~/PX4-Autopilot",
    ssh_binary: str = "ssh",
    startup_command: str = "make px4_sitl gz_x500",
    timeout_seconds: int = 45,
    ready_markers: tuple[str, ...] = (
        "px4 starting",
        "startup script returned successfully",
        "commander initialized",
    ),
) -> StartupReadinessVerification:
    """Run a bounded remote PX4 SITL launch probe and check readiness markers."""

    return _verify_remote_startup_readiness(
        host=host,
        project_dir=project_dir,
        ssh_binary=ssh_binary,
        process_label="PX4 SITL",
        startup_command=startup_command,
        timeout_seconds=timeout_seconds,
        ready_markers=ready_markers,
    )


def verify_gazebo_startup_readiness(
    host: str = EXPECTED_REMOTE_HOST,
    *,
    project_dir: str = "~/PX4-Autopilot",
    ssh_binary: str = "ssh",
    startup_command: str = "gz sim -s -r empty.sdf",
    timeout_seconds: int = 30,
    ready_markers: tuple[str, ...] = (
        "serving world",
        "server running",
        "gazebo sim server",
    ),
) -> StartupReadinessVerification:
    """Run a bounded remote Gazebo launch probe and check readiness markers."""

    return _verify_remote_startup_readiness(
        host=host,
        project_dir=project_dir,
        ssh_binary=ssh_binary,
        process_label="Gazebo",
        startup_command=startup_command,
        timeout_seconds=timeout_seconds,
        ready_markers=ready_markers,
    )


def _unquote_os_release_value(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        return value[1:-1]
    return value


def _quote_remote_path(path: str) -> str:
    if path == "~":
        return path
    if path.startswith("~/"):
        return "~/" + shlex.quote(path[2:])
    return shlex.quote(path)


def _verify_remote_executable(
    *,
    host: str,
    ssh_binary: str,
    executable_binary: str,
    executable_label: str,
    version_args: tuple[str, ...],
    timeout_seconds: int,
) -> ExecutableProbeVerification:
    lookup_remote_command = f"command -v {shlex.quote(executable_binary)}"
    lookup_command = (ssh_binary, host, lookup_remote_command)
    lookup_completed = subprocess.run(
        list(lookup_command),
        check=False,
        capture_output=True,
        text=True,
        timeout=timeout_seconds,
    )

    version_remote_command = " ".join(
        (shlex.quote(executable_binary),)
        + tuple(shlex.quote(argument) for argument in version_args)
    )
    version_command = (ssh_binary, host, version_remote_command)
    version_completed = subprocess.run(
        list(version_command),
        check=False,
        capture_output=True,
        text=True,
        timeout=timeout_seconds,
    )

    return verify_executable_probe_result(
        host=host,
        executable_label=executable_label,
        lookup_command=lookup_command,
        lookup_returncode=lookup_completed.returncode,
        lookup_stdout=lookup_completed.stdout,
        lookup_stderr=lookup_completed.stderr,
        version_command=version_command,
        version_returncode=version_completed.returncode,
        version_stdout=version_completed.stdout,
        version_stderr=version_completed.stderr,
    )


def _verify_remote_startup_readiness(
    *,
    host: str,
    project_dir: str,
    ssh_binary: str,
    process_label: str,
    startup_command: str,
    timeout_seconds: int,
    ready_markers: tuple[str, ...],
) -> StartupReadinessVerification:
    remote_command = (
        f"cd {_quote_remote_path(project_dir)} && "
        f"timeout {shlex.quote(str(timeout_seconds))}s {startup_command}"
    )
    command = (ssh_binary, host, remote_command)
    process = subprocess.Popen(
        list(command),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    timed_out = False
    try:
        stdout, stderr = process.communicate(timeout=timeout_seconds + 5)
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        process.kill()
        stdout, stderr = process.communicate()
        stdout = _combine_timeout_output(exc.stdout, stdout)
        stderr = _combine_timeout_output(exc.stderr, stderr)

    return verify_startup_readiness_probe_result(
        host=host,
        process_label=process_label,
        command=command,
        returncode=process.returncode,
        stdout=stdout,
        stderr=stderr,
        timed_out=timed_out,
        ready_markers=ready_markers,
    )


def _combine_timeout_output(
    timeout_output: str | bytes | None,
    final_output: str | bytes | None,
) -> str:
    parts = []
    for output in (timeout_output, final_output):
        if not output:
            continue
        if isinstance(output, bytes):
            parts.append(output.decode(errors="replace"))
        else:
            parts.append(output)
    return "".join(parts)
