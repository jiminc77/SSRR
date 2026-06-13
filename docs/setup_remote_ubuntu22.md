# Remote Ubuntu 22.04 Setup Notes

These notes summarize the environment used for the packaged Seed 5.4.4 evidence. They are intentionally operational rather than a fully portable installer.

## Base Environment

Validated on:

- Ubuntu 22.04
- Python 3.10
- ROS2 Humble
- MAVROS2
- PX4 SITL + Gazebo `gz_x500_mono_cam`
- Chrome/Chromium for screenshot QA
- Node.js for browser automation
- Codex CLI OAuth login for live parser calls

## Python Dependencies

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## ROS2 Humble + MAVROS2

Install ROS2 Humble and MAVROS2 using the official ROS2 apt repositories for Ubuntu 22.04. Then install MAVROS GeographicLib datasets. A typical setup has these components available:

```bash
source /opt/ros/humble/setup.bash
ros2 pkg prefix mavros
ros2 topic list
```

The Seed 5.4 scripts launch MAVROS2 with:

```bash
ros2 launch mavros px4.launch fcu_url:=udp://:14540@127.0.0.1:14557
```

## PX4 SITL

PX4 is not vendored into this repository. The validated layout used:

```text
external/PX4-Autopilot/
```

Typical setup:

```bash
mkdir -p external
git clone https://github.com/PX4/PX4-Autopilot.git --recursive external/PX4-Autopilot
cd external/PX4-Autopilot
make px4_sitl gz_x500_mono_cam
```

The demo world generator writes `urban_collapse_v1` assets into the PX4 Gazebo world/model locations used by the runner.

## Codex OAuth Parser

The parser is designed to use Codex CLI OAuth authentication. Run once on the target host:

```bash
codex login
```

Never print or commit `~/.codex/auth.json`.

## Full Demo QA

From the expected project path:

```bash
cd /home/jimin/Codex/Project-2
python3 scripts/seed5_4_4_run_all.py
```

The runner starts and validates:

- PX4/Gazebo disaster world
- MAVROS2 bridge
- Gazebo camera bridge
- MAVROS2 telemetry bridge
- web backend
- browser-driven operator flow
- final screenshots and evidence audits

## Browser Access

If the backend is running on a remote host:

```bash
ssh -L 8014:127.0.0.1:8014 AILAB-jimin-remote
```

Then open:

```text
http://127.0.0.1:8014/
```
