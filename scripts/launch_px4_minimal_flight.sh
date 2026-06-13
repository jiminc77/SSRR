#!/usr/bin/env bash
set -euo pipefail

cd /home/jimin/Codex/Project-2
mkdir -p artifacts/px4_execution
cat > artifacts/px4_execution/gz_server_with_sensors.config <<'CFG'
<server_config>
  <plugins>
    <plugin entity_name="*" entity_type="world" filename="gz-sim-physics-system" name="gz::sim::systems::Physics"/>
    <plugin entity_name="*" entity_type="world" filename="gz-sim-user-commands-system" name="gz::sim::systems::UserCommands"/>
    <plugin entity_name="*" entity_type="world" filename="gz-sim-scene-broadcaster-system" name="gz::sim::systems::SceneBroadcaster"/>
    <plugin entity_name="*" entity_type="world" filename="gz-sim-sensors-system" name="gz::sim::systems::Sensors"/>
    <plugin entity_name="*" entity_type="world" filename="gz-sim-imu-system" name="gz::sim::systems::Imu"/>
    <plugin entity_name="*" entity_type="world" filename="gz-sim-navsat-system" name="gz::sim::systems::NavSat"/>
    <plugin entity_name="*" entity_type="world" filename="gz-sim-air-pressure-system" name="gz::sim::systems::AirPressure"/>
    <plugin entity_name="*" entity_type="world" filename="gz-sim-magnetometer-system" name="gz::sim::systems::Magnetometer"/>
  </plugins>
</server_config>
CFG

collect_sim_pids() {
  ps -eo pid=,comm=,args= | awk '
    $2 == "python3" && /px4_minimal_mission_evidence.py/ {print $1; next}
    $2 == "python3" && /px4_offboard_2wp_evidence.py/ {print $1; next}
    $2 == "python3" && /seed5_1_live_bridge.py/ {print $1; next}
    $2 == "px4" && /\.\/bin\/px4 -i 0 -d \.\/rootfs/ {print $1; next}
    $2 == "px4" && /PX4-Autopilot\/build\/px4_sitl_default\/bin\/px4/ {print $1; next}
    $2 != "bash" && $2 != "sh" && $2 != "sshd" && /gz sim --/ {print $1; next}
    $2 == "make" && /px4_sitl/ {print $1; next}
    $2 == "cmake" && /PX4-Autopilot\/build\/px4_sitl_default/ {print $1; next}
  ' | sort -u
}

stop_existing() {
  mapfile -t pids < <(collect_sim_pids)
  if ((${#pids[@]})); then
    kill -TERM "${pids[@]}" 2>/dev/null || true
    sleep 3
  fi
  mapfile -t pids < <(collect_sim_pids)
  if ((${#pids[@]})); then
    kill -KILL "${pids[@]}" 2>/dev/null || true
    sleep 1
  fi
}

stop_existing
rm -f /tmp/px4-sock-0

PX4_ROOT=/home/jimin/Codex/Project-2/external/PX4-Autopilot
BUILD=$PX4_ROOT/build/px4_sitl_default
AIRFRAME_X500="$BUILD/etc/init.d-posix/airframes/4001_gz_x500"
AIRFRAME_X500_SOURCE="$PX4_ROOT/ROMFS/px4fmu_common/init.d-posix/airframes/4001_gz_x500"
if [ -f "$AIRFRAME_X500_SOURCE" ]; then
  cp "$AIRFRAME_X500_SOURCE" "$AIRFRAME_X500"
elif [ -f "$AIRFRAME_X500.seed5_backup" ]; then
  cp "$AIRFRAME_X500.seed5_backup" "$AIRFRAME_X500"
fi

AIRFRAME_X500_MONO="$BUILD/etc/init.d-posix/airframes/4010_gz_x500_mono_cam"
AIRFRAME_X500_MONO_SOURCE="$PX4_ROOT/ROMFS/px4fmu_common/init.d-posix/airframes/4010_gz_x500_mono_cam"
if [ -f "$AIRFRAME_X500_MONO_SOURCE" ]; then
  cp "$AIRFRAME_X500_MONO_SOURCE" "$AIRFRAME_X500_MONO"
fi
if [ -n "${SEED5_SIM_GZ_EC_MIN_OVERRIDE:-}" ]; then
  python3 - "$AIRFRAME_X500" "$SEED5_SIM_GZ_EC_MIN_OVERRIDE" <<'PY_ECMIN'
from pathlib import Path
import re
import sys
path = Path(sys.argv[1])
value = sys.argv[2]
text = path.read_text(encoding="utf-8")
text = re.sub(r"param set-default SIM_GZ_EC_MIN([1-4])\s+\d+", rf"param set-default SIM_GZ_EC_MIN\1 {value}", text)
path.write_text(text, encoding="utf-8")
PY_ECMIN
fi
# Seed 5.3 flight-control foundation: keep the optional camera wrapper
# available for debug, but use official x500_mono_cam by default. The wrapper
# is isolated behind SEED5_USE_MODEL_WRAPPER=1 because final flight evidence
# must not depend on custom Gazebo pose/model hacks.
cp "$PX4_ROOT/Tools/simulation/gz/models/x500/model.sdf" "$PX4_ROOT/Tools/simulation/gz/models/x500_seed5/model.sdf"

python3 - "$AIRFRAME_X500_MONO" "${SEED5_USE_MODEL_WRAPPER:-0}" <<'PY_AIRFRAME'
from pathlib import Path
import sys
p = Path(sys.argv[1])
use_wrapper = str(sys.argv[2]).strip().lower() in {"1", "true", "yes"}
source = Path('/home/jimin/Codex/Project-2/external/PX4-Autopilot/ROMFS/px4fmu_common/init.d-posix/airframes/4010_gz_x500_mono_cam')
text = source.read_text(encoding="utf-8") if source.exists() else p.read_text(encoding="utf-8")
if use_wrapper:
    text = text.rstrip() + "\n\n# Debug only: spawn Seed 5 wrapper model. Main flight-control path uses official x500_mono_cam.\nPX4_SIM_MODEL=x500_mono_cam_seed5\n"
else:
    text = text.rstrip() + "\n\n# Seed 5.3 flight-control foundation: autostart may use gz_x500_mono_cam, but spawn the official Gazebo model name.\nPX4_SIM_MODEL=x500_mono_cam\n"
p.write_text(text, encoding="utf-8")
PY_AIRFRAME
rm -rf "$BUILD/rootfs"
rm -f "$BUILD/parameters.bson" "$BUILD/parameters_backup.bson" "$BUILD/dataman"
mkdir -p "$BUILD/rootfs"
python3 -m sar_copilot.gazebo_disaster_world > /home/jimin/Codex/Project-2/artifacts/px4_execution/seed5_1_world_generate.log
: > /home/jimin/Codex/Project-2/artifacts/px4_execution/px4_minimal_flight_launch.log

cd "$BUILD"
setsid env   HEADLESS=1   PX4_GZ_HEADLESS_RENDERING=1   PX4_SIM_SPEED_FACTOR=${PX4_SIM_SPEED_FACTOR:-1}   PX4_SIM_MODEL=${PX4_SIM_MODEL:-gz_x500_mono_cam}   GZ_IP=127.0.0.1   PX4_GZ_WORLD=${PX4_GZ_WORLD:-urban_collapse_v1}   PX4_GZ_MODEL_POSE=${PX4_GZ_MODEL_POSE:--18,-18,0.15,0,0,0}   PX4_GZ_WORLDS=$PX4_ROOT/Tools/simulation/gz/worlds   PX4_GZ_MODELS=$PX4_ROOT/Tools/simulation/gz/models   GZ_SIM_RESOURCE_PATH=$PX4_ROOT/Tools/simulation/gz/models   GZ_SIM_SERVER_CONFIG_PATH=$PX4_ROOT/Tools/simulation/gz/server.config   ./bin/px4 -i 0 -d ./rootfs   > /home/jimin/Codex/Project-2/artifacts/px4_execution/px4_minimal_flight_launch.log 2>&1 &
echo $! > /home/jimin/Codex/Project-2/artifacts/px4_execution/px4_minimal_flight_launch.pid
