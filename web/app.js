(function () {
  "use strict";

  var MAP_VISUAL_INSET_PCT = { left: 18, right: 9, top: 10, bottom: 18 };
  var worldState = null;
  var selectedContext = { building_id: null, roi_id: null, source_view: "none" };
  var lastParserResult = null;
  var lastPreviewResult = null;
  var activePreviewRunId = null;
  var activeRunId = null;
  var lastTelemetry = null;
  var cameraStreamActive = false;
  var lastHeadingState = { degrees: 0, source: "unavailable" };
  var activeRunContext = null;

  function text(id, value) {
    var node = document.getElementById(id);
    if (node) node.textContent = value == null ? "" : String(value);
  }

  function jsonText(id, value) {
    var node = document.getElementById(id);
    if (node) node.textContent = JSON.stringify(value, null, 2);
  }

  function setBadge(id, value, ok) {
    var node = document.getElementById(id);
    if (!node) return;
    var label = value == null ? "" : String(value);
    var stale = label.toLowerCase() === "stale";
    node.textContent = label;
    node.classList.toggle("enabled", Boolean(ok));
    node.classList.toggle("disabled", !ok && !stale);
    node.classList.toggle("stale", stale);
  }

  function setDot(id, ok) {
    var node = document.getElementById(id);
    if (!node) return;
    node.textContent = "";
    node.classList.toggle("ready", Boolean(ok));
  }

  function pct(value, min, max) {
    if (max === min) return 0;
    return ((value - min) / (max - min)) * 100;
  }

  function clamp(value, min, max) {
    return Math.max(min, Math.min(max, value));
  }

  function round(value, digits) {
    var scale = Math.pow(10, digits == null ? 2 : digits);
    return Math.round(Number(value || 0) * scale) / scale;
  }

  function normalizeDeg(value) {
    var deg = Number(value || 0) % 360;
    return deg < 0 ? deg + 360 : deg;
  }

  function clearChildren(node) {
    while (node && node.firstChild) node.removeChild(node.firstChild);
  }

  function fmtAge(value) {
    if (typeof value !== "number") return "n/a";
    if (value < 1) return value.toFixed(2) + "s";
    return value.toFixed(1) + "s";
  }

  function bounds() {
    return worldState && worldState.world_bounds ? worldState.world_bounds : { min_x: 0, min_y: 0, max_x: 120, max_y: 90 };
  }

  function worldWidth() {
    var b = bounds();
    return b.max_x - b.min_x;
  }

  function worldHeight() {
    var b = bounds();
    return b.max_y - b.min_y;
  }

  function mapArea() {
    return {
      left: MAP_VISUAL_INSET_PCT.left,
      top: MAP_VISUAL_INSET_PCT.top,
      width: 100 - MAP_VISUAL_INSET_PCT.left - MAP_VISUAL_INSET_PCT.right,
      height: 100 - MAP_VISUAL_INSET_PCT.top - MAP_VISUAL_INSET_PCT.bottom
    };
  }

  function worldToScreen(point) {
    var b = bounds();
    var area = mapArea();
    var xPct = pct(point.x, b.min_x, b.max_x);
    var yPct = pct(point.y, b.min_y, b.max_y);
    return {
      left_pct: clamp(area.left + (xPct * area.width / 100), area.left, area.left + area.width),
      top_pct: clamp(area.top + ((100 - yPct) * area.height / 100), area.top, area.top + area.height)
    };
  }

  function worldRectToScreen(rect) {
    var area = mapArea();
    var topLeft = worldToScreen({ x: rect.x, y: rect.y + rect.height });
    return {
      left_pct: topLeft.left_pct,
      top_pct: topLeft.top_pct,
      width_pct: pct(rect.width, 0, worldWidth()) * area.width / 100,
      height_pct: pct(rect.height, 0, worldHeight()) * area.height / 100
    };
  }

  function cameraTopicLabel(topic) {
    if (!topic) return "Gazebo camera";
    var match = String(topic).match(/model\/([^/]+).*\/sensor\/([^/]+)\/image/);
    if (match) return match[1].replace(/_/g, " ") + " camera";
    return "Gazebo camera";
  }

  function setTextWithTitle(id, value, title) {
    var node = document.getElementById(id);
    if (!node) return;
    node.textContent = value == null ? "" : String(value);
    if (title) {
      node.title = String(title);
      node.dataset.fullValue = String(title);
    } else {
      node.removeAttribute("title");
      delete node.dataset.fullValue;
    }
  }

  function shortRunId(runId) {
    if (!runId) return "No active run";
    var value = String(runId);
    var suffix = value.split("_").pop() || value.slice(-10);
    return "..." + suffix.slice(-10);
  }

  function shortSemanticsText(policy, relation) {
    var cls = policy && policy.execution_class;
    if (cls === "camera_preview_action_only" || cls === "camera_roi_action_only") return "Camera/ROI action only; no flight side effects.";
    if (cls === "mavros2_offboard_scan_segments") return "MAVROS2 OFFBOARD 3-segment scan; set_pose=false.";
    if (cls === "mavros2_return_home_or_land_fallback") return "RTL requested; land fallback if RTL unobserved; no AUTO.MISSION.";
    if (cls === "mavros2_abort_or_no_active_job_hold") return "Current-position hold; active abort not claimed.";
    if (cls === "mavros2_current_position_hover" || cls === "mavros2_current_position_hold") return "MAVROS2 OFFBOARD current-position hold.";
    if ((relation && relation.summary) || (policy && (cls === "actual_px4_selected_viewpoint_local_move" || cls === "mavros2_offboard_compact_selected_building_viewpoint" || cls === "mavros2_offboard_check_behind"))) return "MAVROS2 OFFBOARD setpoint execution; set_pose=false.";
    return "Execution semantics pending.";
  }

  function headingAgeSeconds(telemetry) {
    if (!telemetry) return null;
    if (typeof telemetry.attitude_update_age_seconds === "number") return telemetry.attitude_update_age_seconds;
    if (typeof telemetry.last_update_age_seconds === "number" && telemetry.heading_source === "PX4 ATTITUDE.yaw") return telemetry.last_update_age_seconds;
    return null;
  }

  function headingIsFresh(telemetry) {
    var age = headingAgeSeconds(telemetry);
    return telemetry && telemetry.heading_source === "PX4 ATTITUDE.yaw" && typeof telemetry.heading_yaw_deg === "number" && typeof age === "number" && age < 2.0;
  }

  function shortBuildingLabel(building) {
    var label = String((building && building.label) || (building && building.id) || "Building").replace(/\s+/g, " ").trim();
    var words = label.split(" ").filter(Boolean);
    if (words.length >= 2) return words.map(function (word) { return word[0]; }).join("").slice(0, 3).toUpperCase();
    return label.slice(0, 3).toUpperCase();
  }

  function findBuildingById(buildingId) {
    if (!buildingId || !worldState || !Array.isArray(worldState.buildings)) return null;
    for (var i = 0; i < worldState.buildings.length; i += 1) {
      if (worldState.buildings[i].id === buildingId) return worldState.buildings[i];
    }
    return null;
  }

  function applyContextDisplay(context, options) {
    var opts = options || {};
    var buildingId = context && (context.building_id || context.selected_building_id);
    var roiId = context && (context.roi_id || context.selected_roi_id);
    if (!buildingId && !roiId) return;
    selectedContext = { building_id: buildingId || null, roi_id: roiId || null, source_view: (context && context.source_view) || "map" };
    if (opts.fromRun) activeRunContext = selectedContext;
    var building = findBuildingById(buildingId);
    text("selected-building", buildingId ? ((building && building.label ? building.label : "Selected building") + " (" + buildingId + ")") : "No building selected");
    text("selected-roi", roiId || "No ROI selected");
    setBadge("context-status", buildingId ? "Run context" : (roiId ? "ROI context" : "No selection"), Boolean(buildingId || roiId));
    document.querySelectorAll(".map-building").forEach(function (node) {
      node.classList.toggle("selected", Boolean(buildingId && node.dataset.entityId === buildingId));
    });
    document.querySelectorAll(".map-marker.target").forEach(function (node) {
      node.classList.toggle("selected", Boolean(roiId && node.dataset.entityId && roiId.indexOf(node.dataset.entityId) >= 0));
    });
    syncDebugState();
  }

  function applyRunContext(run) {
    var context = run && (run.selected_context || { building_id: run.selected_building_id, roi_id: run.selected_roi_id, source_view: "map" });
    if (context && (context.building_id || context.selected_building_id || context.roi_id || context.selected_roi_id)) {
      applyContextDisplay(context, { fromRun: true });
    }
  }

  function headingFromTelemetry(telemetry) {
    if (headingIsFresh(telemetry)) {
      var yawEnuDeg = normalizeDeg(telemetry.heading_yaw_deg);
      var mapBearingDeg = normalizeDeg(90 - yawEnuDeg);
      return {
        degrees: mapBearingDeg,
        yaw_enu_deg: yawEnuDeg,
        source: "PX4 ATTITUDE.yaw",
        transform_formula: "map_bearing_deg = (90 - yaw_enu_deg) mod 360; CSS frustum points north at 0deg",
        age_seconds: headingAgeSeconds(telemetry),
        fresh: true
      };
    }
    return { degrees: 0, source: telemetry && telemetry.heading_source === "PX4 ATTITUDE.yaw" ? "PX4 ATTITUDE.yaw stale" : "unavailable", age_seconds: headingAgeSeconds(telemetry), fresh: false };
  }

  function coordinateTransformArtifact() {
    var b = bounds();
    var sample = {};
    if (worldState && Array.isArray(worldState.buildings)) {
      worldState.buildings.forEach(function (building) {
        sample[building.id] = worldRectToScreen(building);
      });
    }
    return {
      coordinate_frame: worldState && worldState.coordinate_frame || "local_enu_meters",
      screen_frame: "css_percent_left_top_with_visual_inset",
      visual_inset_pct: MAP_VISUAL_INSET_PCT,
      formula: {
        left_pct: "inset.left + pct(east_x, min_x, max_x) * usable_width / 100",
        top_pct: "inset.top + (100 - pct(north_y, min_y, max_y)) * usable_height / 100",
        building_top_pct: "worldToScreen({x: building.x, y: building.y + building.height}).top_pct"
      },
      axis_convention: {
        east_x_positive: "right",
        north_y_positive: "up"
      },
      heading_source: lastHeadingState,
      yaw_transform_formula: "map_bearing_deg = (90 - yaw_enu_deg) mod 360; UI map is ENU north-up",
      world_bounds: b,
      sample_building_rects: sample
    };
  }

  function syncDebugState() {
    window.seed53DemoState = {
      selectedContext: selectedContext,
      activePreviewRunId: activePreviewRunId,
      activeRunId: activeRunId
    };
    window.seed53CoordinateTransform = coordinateTransformArtifact();
    window.seed53HeadingState = lastHeadingState;
  }

  function resetWaypoints() {
    clearChildren(document.querySelector('[data-layer="waypoint"]'));
    var body = document.getElementById("preview-waypoints-body");
    if (body) body.innerHTML = '<tr><td colspan="5">Waiting for mission preview.</td></tr>';
  }

  function resetFlow(reason) {
    lastParserResult = null;
    lastPreviewResult = null;
    activePreviewRunId = null;
    activeRunId = null;
    setBadge("parser-status", "Parser ready", false);
    setBadge("execution-status-badge", "No active run", false);
    var previewButton = document.getElementById("preview-command");
    var approveButton = document.getElementById("approve-execute");
    if (previewButton) previewButton.disabled = true;
    if (approveButton) approveButton.disabled = true;
    text("parsed-command-summary", "Waiting");
    text("contract-summary", "Waiting");
    text("preview-summary", "Waiting");
    text("safety-summary", "Waiting");
    setTextWithTitle("run-id-summary", "No active run", "");
    text("execution-mode-summary", "No active run");
    text("upload-ack-summary", "Waiting");
    text("start-ack-summary", "Waiting");
    text("mission-progress-summary", "Waiting");
    text("target-distance-summary", "Waiting");
    text("rtl-summary", "Waiting");
    text("job-state-summary", reason || "Waiting");
    text("execution-summary", "Preview gated; approval required");
    text("preview-waypoint-summary", "Waiting");
    text("uploaded-mission-summary", "Waiting");
    text("execution-semantics-summary", "Visible move details appear after approval.");
    resetWaypoints();
    jsonText("parser-output", { status: "waiting", selected_context: selectedContext, reset_reason: reason || "flow_reset" });
    jsonText("preview-output", { status: "waiting_for_preview" });
    jsonText("execution-output", { status: "no_active_run", previous_run_display: "Previous actual run is collapsed under debug." });
    syncDebugState();
  }

  function setSelectedBuilding(building) {
    activeRunContext = null;
    selectedContext = { building_id: building ? building.id : null, roi_id: null, source_view: building ? "map" : "none" };
    text("selected-building", building ? building.label + " (" + building.id + ")" : "No building selected");
    text("selected-roi", "No ROI selected");
    setBadge("context-status", building ? "Building selected" : "No selection", Boolean(building));
    document.querySelectorAll(".map-building").forEach(function (node) {
      node.classList.toggle("selected", Boolean(building && node.dataset.entityId === building.id));
    });
    document.querySelectorAll(".map-marker.target").forEach(function (node) { node.classList.remove("selected"); });
    resetFlow(building ? "Selection changed" : "Selection cleared");
  }

  function setSelectedRoi(target) {
    var roiId = target ? "roi_" + target.id + "_camera_view_alpha" : null;
    selectedContext = { building_id: null, roi_id: roiId, source_view: target ? "map" : "none" };
    text("selected-building", "No building selected");
    text("selected-roi", target ? target.label + " (" + roiId + ")" : "No ROI selected");
    setBadge("context-status", target ? "ROI selected" : "No selection", Boolean(target));
    document.querySelectorAll(".map-building").forEach(function (node) { node.classList.remove("selected"); });
    document.querySelectorAll(".map-marker.target").forEach(function (node) {
      node.classList.toggle("selected", Boolean(target && node.dataset.entityId === target.id));
    });
    resetFlow(target ? "ROI changed" : "ROI cleared");
  }

  function renderWorld(world) {
    worldState = world;
    text("scenario-id", world.scenario_id || "urban_collapse_v1");
    var map = document.getElementById("incident-map");
    if (!map) return;
    ["roads", "buildings", "hazards", "targets", "waypoint", "drone"].forEach(function (layer) {
      clearChildren(map.querySelector('[data-layer="' + layer + '"]'));
    });

    var roadLayer = map.querySelector('[data-layer="roads"]');
    (world.roads || []).forEach(function (road) {
      var start = worldToScreen(road.start);
      var end = worldToScreen(road.end);
      var dx = end.left_pct - start.left_pct;
      var dy = end.top_pct - start.top_pct;
      var item = document.createElement("div");
      item.className = "map-road " + road.status;
      item.dataset.entityId = road.id;
      item.title = road.label + " (" + road.id + ")";
      item.style.left = start.left_pct + "%";
      item.style.top = start.top_pct + "%";
      item.style.width = Math.sqrt(dx * dx + dy * dy) + "%";
      item.style.transform = "rotate(" + (Math.atan2(dy, dx) * 180 / Math.PI) + "deg)";
      roadLayer.appendChild(item);
    });

    var buildingLayer = map.querySelector('[data-layer="buildings"]');
    (world.buildings || []).forEach(function (building) {
      var rect = worldRectToScreen(building);
      var item = document.createElement("button");
      item.type = "button";
      item.className = "map-building " + building.condition;
      item.dataset.entityId = building.id;
      item.dataset.label = shortBuildingLabel(building);
      item.title = building.label + " (" + building.id + ")";
      item.setAttribute("aria-label", "Select building " + building.label);
      item.style.left = rect.left_pct + "%";
      item.style.top = rect.top_pct + "%";
      item.style.width = rect.width_pct + "%";
      item.style.height = rect.height_pct + "%";
      item.addEventListener("click", function () { setSelectedBuilding(building); });
      buildingLayer.appendChild(item);
    });
    if (activeRunContext) applyContextDisplay(activeRunContext, { fromRun: true });

    var hazardLayer = map.querySelector('[data-layer="hazards"]');
    (world.hazards || []).forEach(function (hazard) {
      var point = worldToScreen(hazard);
      var item = document.createElement("div");
      item.className = "map-marker hazard";
      item.dataset.entityId = hazard.id;
      item.textContent = "!";
      item.dataset.label = hazard.label;
      item.title = hazard.label + " (" + hazard.id + ")";
      item.style.left = point.left_pct + "%";
      item.style.top = point.top_pct + "%";
      hazardLayer.appendChild(item);
    });

    var targetLayer = map.querySelector('[data-layer="targets"]');
    (world.search_targets || []).forEach(function (target) {
      var point = worldToScreen(target);
      var item = document.createElement("button");
      item.type = "button";
      item.className = "map-marker target";
      item.dataset.entityId = target.id;
      item.textContent = "T";
      item.dataset.label = target.label;
      item.title = target.label + " (" + target.id + ")";
      item.setAttribute("aria-label", "Select ROI " + target.label);
      item.style.left = point.left_pct + "%";
      item.style.top = point.top_pct + "%";
      item.addEventListener("click", function () { setSelectedRoi(target); });
      targetLayer.appendChild(item);
    });
    syncDebugState();
  }

  function renderPreviewWaypoints(waypoints) {
    var layer = document.querySelector('[data-layer="waypoint"]');
    clearChildren(layer);
    var body = document.getElementById("preview-waypoints-body");
    if (body) body.innerHTML = "";
    if (!Array.isArray(waypoints) || waypoints.length === 0) {
      resetWaypoints();
      return;
    }
    waypoints.forEach(function (waypoint, index) {
      if (typeof waypoint.x === "number" && typeof waypoint.y === "number" && layer) {
        var point = worldToScreen({ x: waypoint.x, y: waypoint.y });
        var marker = document.createElement("div");
        marker.className = "map-marker waypoint";
        marker.textContent = "W" + (index + 1);
        marker.title = waypoint.id || "Preview waypoint";
        marker.style.left = point.left_pct + "%";
        marker.style.top = point.top_pct + "%";
        layer.appendChild(marker);
      }
      if (body) {
        var row = document.createElement("tr");
        row.innerHTML = "<td>" + (index + 1) + "</td><td>" + (waypoint.action || waypoint.id || "view") + "</td><td>" + round(waypoint.x, 2) + "</td><td>" + round(waypoint.y, 2) + "</td><td>" + round(waypoint.altitude_m, 1) + "</td>";
        body.appendChild(row);
      }
    });
  }

  function renderDrone(telemetry) {
    lastTelemetry = telemetry || null;
    var layer = document.querySelector('[data-layer="drone"]');
    clearChildren(layer);
    var status = telemetry && telemetry.status;
    if (!layer || status !== "live" || !telemetry.world_position_enu_m) {
      lastHeadingState = { degrees: 0, source: status === "stale" ? "stale" : "unavailable", age_seconds: telemetry && telemetry.last_update_age_seconds, fresh: false };
      setBadge("telemetry-status", status === "stale" ? "Stale" : "Waiting", false);
      text("telemetry-summary", status === "stale" ? "Telemetry stale; map marker hidden" : "Waiting for fresh LOCAL_POS_NED");
      setTextWithTitle("telemetry-source", telemetry && telemetry.source_message_type === "LOCAL_POSITION_NED" ? "LOCAL_POS_NED" : (telemetry && telemetry.source_message_type || "LOCAL_POS_NED"), telemetry && telemetry.source_message_type || "LOCAL_POSITION_NED");
      text("telemetry-age", fmtAge(telemetry && telemetry.last_update_age_seconds));
      text("telemetry-position", "waiting");
      text("heading-source-summary", status === "stale" ? "Stale telemetry; frustum hidden" : "Heading source waiting");
      syncDebugState();
      return;
    }
    var pos = telemetry.world_position_enu_m;
    var point = worldToScreen(pos);
    var heading = headingFromTelemetry(telemetry);
    lastHeadingState = heading;
    if (heading.fresh) {
      var frustum = document.createElement("div");
      frustum.className = "map-frustum";
      frustum.style.left = point.left_pct + "%";
      frustum.style.top = point.top_pct + "%";
      frustum.style.transform = "translate(-50%, 0) rotate(" + heading.degrees + "deg)";
      frustum.title = "Camera frustum, map bearing " + round(heading.degrees, 1) + " degrees from north, yaw ENU " + round(heading.yaw_enu_deg, 1) + " degrees, source: " + heading.source;
      layer.appendChild(frustum);
    }
    var marker = document.createElement("div");
    marker.className = "map-marker drone live";
    marker.textContent = "D";
    marker.title = heading.fresh ? "Live drone marker, heading " + round(heading.degrees, 1) + " degrees, source: " + heading.source : "Live drone marker; heading stale, frustum hidden";
    marker.style.left = point.left_pct + "%";
    marker.style.top = point.top_pct + "%";
    if (heading.fresh) {
      var arrow = document.createElement("span");
      arrow.className = "drone-heading";
      arrow.style.transform = "translateX(-50%) rotate(" + heading.degrees + "deg)";
      marker.appendChild(arrow);
    }
    layer.appendChild(marker);
    setBadge("telemetry-status", "Live", true);
    setTextWithTitle("telemetry-source", telemetry.source_message_type === "LOCAL_POSITION_NED" ? "LOCAL_POS_NED" : (telemetry.source_message_type || "LOCAL_POS_NED"), telemetry.source_message_type || "LOCAL_POSITION_NED");
    text("telemetry-position", "E " + pos.x.toFixed(2) + " N " + pos.y.toFixed(2) + " alt " + pos.z.toFixed(2));
    text("telemetry-age", fmtAge(telemetry.last_update_age_seconds));
    var headingSummary = heading.fresh ? "heading " + round(heading.degrees, 1) + " deg from " + heading.source : "heading stale; frustum hidden";
    text("telemetry-summary", "Fresh LOCAL_POS_NED; " + headingSummary);
    text("heading-source-summary", heading.fresh ? "Heading: PX4 yaw " + fmtAge(heading.age_seconds) : "Heading stale; frustum hidden");
    syncDebugState();
  }

  function renderCamera(camera) {
    var img = document.getElementById("live-camera-image");
    var empty = document.getElementById("camera-empty");
    if (camera && camera.status === "live") {
      if (img) {
        if (!cameraStreamActive || !String(img.src || "").includes("/api/live/camera/stream.mjpg")) {
          img.src = "/api/live/camera/stream.mjpg?started=" + encodeURIComponent(Date.now());
          cameraStreamActive = true;
        }
        img.style.display = "block";
      }
      if (empty) empty.style.display = "none";
      setBadge("camera-status", "Live", true);
      text("camera-topic", cameraTopicLabel(camera.topic));
      text("camera-age", "age " + fmtAge(camera.last_update_age_seconds));
      text("camera-summary", "MJPEG camera stream, age " + fmtAge(camera.last_update_age_seconds) + (camera.fps_estimate_hz ? ", bridge " + round(camera.fps_estimate_hz, 1) + " Hz" : ""));
      return;
    }
    if (img) { img.style.display = "none"; img.removeAttribute("src"); cameraStreamActive = false; }
    if (empty) {
      empty.style.display = "grid";
      empty.textContent = camera && camera.status === "stale" ? "Gazebo camera stream stale" : "Waiting for Gazebo camera frame";
    }
    setBadge("camera-status", camera && camera.status === "stale" ? "Stale" : "Waiting", false);
    text("camera-topic", "Gazebo camera");
    text("camera-age", "age " + fmtAge(camera && camera.last_update_age_seconds));
    text("camera-summary", camera && camera.status === "stale" ? "Camera stale, age " + fmtAge(camera.last_update_age_seconds) : "Waiting for fresh Gazebo camera");
  }

  function renderLiveStatus(payload) {
    window.seed53LastLivePayload = payload || null;
    var camera = payload && payload.camera ? payload.camera : null;
    var telemetry = payload && payload.telemetry ? payload.telemetry : null;
    var bridge = payload && payload.live_bridge_process ? payload.live_bridge_process : { running: false };
    renderCamera(camera);
    renderDrone(telemetry);
    var ok = Boolean(payload && payload.ok);
    var stale = Boolean((camera && camera.status === "stale") || (telemetry && telemetry.status === "stale"));
    var bridgeLabel = ok ? "Live" : (!bridge.running ? "Bridge down" : stale ? "Stale" : "Waiting");
    setBadge("bridge-status", bridgeLabel, ok);
    setDot("backend-dot", ok);
    text("backend-status", ok ? "Fresh camera + telemetry" : bridgeLabel);
    text("bridge-process-summary", bridge.running ? ("running (" + (bridge.pid_count || 1) + ")") : "not running");
    jsonText("live-output", {
      endpoint: payload && payload.endpoint,
      ok: ok,
      bridge_process_running: bridge.running,
      freshness_thresholds_seconds: payload && payload.freshness_thresholds_seconds,
      stream_scope: payload && payload.live_stream_scope,
      camera_status: camera && camera.status,
      camera_age_seconds: camera && camera.last_update_age_seconds,
      camera_sequence: camera && camera.frame_sequence,
      camera_hash: camera && camera.frame_sha256,
      camera_topic_full: camera && camera.topic,
      telemetry_status: telemetry && telemetry.status,
      telemetry_age_seconds: telemetry && telemetry.last_update_age_seconds,
      telemetry_heading_yaw_deg: telemetry && telemetry.heading_yaw_deg,
      telemetry_map_bearing_deg: lastHeadingState && lastHeadingState.degrees,
      yaw_transform_formula: lastHeadingState && lastHeadingState.transform_formula,
      telemetry_heading_source: telemetry && telemetry.heading_source,
      telemetry_heading_age_seconds: telemetry && headingAgeSeconds(telemetry),
      frustum_visible: lastHeadingState && lastHeadingState.fresh,
      coordinate_frame: worldState && worldState.coordinate_frame,
      coordinate_transform: coordinateTransformArtifact(),
      approval_execution_policy: payload && payload.approval_execution_policy,
      selected_context: selectedContext,
      active_run_id: activeRunId,
      active_preview_run_id: activePreviewRunId
    });
  }

  function summarizeContract(contract) {
    if (!contract) return "Waiting";
    if (contract.target) return contract.task_type + " -> " + (contract.target.label || contract.target.entity_id);
    if (contract.roi) return contract.task_type + " -> ROI";
    return contract.task_type || "Parsed";
  }

  function firstPreviewWaypoint(preview) {
    var waypoints = preview && Array.isArray(preview.waypoints) ? preview.waypoints : [];
    return waypoints.length ? waypoints[0] : null;
  }

  function previewWaypointText(preview) {
    var wp = firstPreviewWaypoint(preview);
    if (!wp) return "No preview waypoint";
    return round(wp.x, 1) + "E / " + round(wp.y, 1) + "N / " + round(wp.altitude_m, 1) + "m";
  }

  function policyModeLabel(policy, run) {
    var cls = policy && policy.execution_class;
    if (cls === "camera_preview_action_only" || cls === "camera_roi_action_only" || (run && run.actual_px4_execution === false)) return "Camera/ROI";
    if (cls === "mavros2_return_home_or_land_fallback") return "MAVROS2 RTL/LAND";
    if (cls === "mavros2_current_position_hover" || cls === "mavros2_current_position_hold" || cls === "mavros2_abort_or_no_active_job_hold") return "MAVROS2 HOLD";
    if (run && run.actual_px4_execution) return "MAVROS2 OFFBOARD";
    if (policy && (cls === "actual_px4_selected_viewpoint_local_move" || cls === "mavros2_offboard_compact_selected_building_viewpoint" || cls === "mavros2_offboard_check_behind" || cls === "mavros2_offboard_scan_segments")) return "MAVROS2 OFFBOARD";
    if (policy && cls === "actual_px4_hold_position") return "PX4 hold";
    return "Preview only";
  }

  function policySemanticsText(policy) {
    var cls = policy && policy.execution_class;
    if (cls === "camera_preview_action_only" || cls === "camera_roi_action_only") {
      return "Camera/ROI action only; no MAVROS2 OFFBOARD flight expected.";
    }
    if (cls === "mavros2_offboard_scan_segments") return "MAVROS2 OFFBOARD scan-around uses 3+ compact viewpoint segments.";
    if (cls === "mavros2_return_home_or_land_fallback") return "Return home uses MAVROS2 RTL request or explicit land fallback.";
    if (cls === "mavros2_current_position_hover" || cls === "mavros2_current_position_hold" || cls === "mavros2_abort_or_no_active_job_hold") return "MAVROS2 OFFBOARD current-position hold primitive after approval.";
    if (policy && (cls === "actual_px4_selected_viewpoint_local_move" || cls === "mavros2_offboard_compact_selected_building_viewpoint" || cls === "mavros2_offboard_check_behind")) {
      return "Selected-building MAVROS2 OFFBOARD compact move after approval; preview waypoint is intent.";
    }
    if (policy && cls === "actual_px4_hold_position") {
      return "MAVROS2 OFFBOARD hold-position action after approval.";
    }
    return policy && policy.reason ? policy.reason : "Execution semantics pending.";
  }

  function ackSummary(ack, noUploadText) {
    if (!ack) return noUploadText || "Waiting";
    return ack.accepted ? "Accepted" : "Rejected";
  }

  function uploadedMissionSummary(upload, run) {
    if (!upload) {
      if (run && run.actual_px4_execution === false) return "No OFFBOARD flight target";
      return "Waiting";
    }
    var count = upload.mission_item_count || (Array.isArray(upload.items) ? upload.items.length : 0);
    return upload.accepted ? count + " NAV items uploaded" : count + " NAV items rejected";
  }

  function missionProgressSummary(run) {
    if (!run || !run.actual_px4_execution) {
      if (run && run.actual_px4_execution === false) return "Camera action only";
      return "Waiting";
    }
    var ev = run.mission_progress_evidence || {};
    if (ev.auto_mission_mode_observed || ev.mission_mode_observed) return "Mission mode OK";
    if (ev.mission_current_observed && ev.mission_item_reached_observed) return "Mission progress OK";
    if (ev.mission_current_observed) return "Mission current OK";
    if (ev.mission_item_reached_observed) return "Item reached OK";
    if (run.offboard_mode_observed_or_accepted) return "OFFBOARD accepted";
    return "Waiting";
  }

  function renderParserResult(payload) {
    lastParserResult = payload;
    lastPreviewResult = null;
    activePreviewRunId = null;
    activeRunId = null;
    var ok = payload && payload.status === "parsed";
    setBadge("parser-status", ok ? "Parsed" : (payload && payload.status ? payload.status : "Parser"), ok);
    setBadge("execution-status-badge", "No active run", false);
    var previewButton = document.getElementById("preview-command");
    var approveButton = document.getElementById("approve-execute");
    if (previewButton) previewButton.disabled = !ok;
    if (approveButton) approveButton.disabled = true;
    var structured = payload && payload.structured_command || {};
    text("parsed-command-summary", ok ? (structured.normalized_intent || "parsed") : (payload && payload.status || "Blocked"));
    text("contract-summary", summarizeContract(payload && payload.observation_contract));
    text("preview-summary", "Waiting for preview");
    text("safety-summary", "Waiting");
    setTextWithTitle("run-id-summary", "No active run", "");
    text("execution-mode-summary", "No active run");
    text("job-state-summary", "Not approved");
    text("mission-progress-summary", "Waiting");
    text("preview-waypoint-summary", "Waiting");
    text("uploaded-mission-summary", "Waiting");
    text("execution-semantics-summary", "Parsed command only; approval gate not reached.");
    resetWaypoints();
    jsonText("parser-output", {
      status: payload && payload.status,
      selected_context: selectedContext,
      structured_command: payload && payload.structured_command,
      observation_contract: payload && payload.observation_contract,
      error: payload && payload.error,
      pre_approval_mission_upload_calls: 0,
      pre_approval_mission_start_calls: 0
    });
    jsonText("preview-output", { status: "waiting_for_preview" });
    jsonText("execution-output", { status: "no_active_run_after_parse", current_execution_reset: true });
    syncDebugState();
  }

  function commandParams(includePreviewRunId) {
    var input = document.getElementById("command-input");
    var params = new URLSearchParams();
    params.set("command_text", input ? input.value : "");
    if (selectedContext.building_id) params.set("selected_building_id", selectedContext.building_id);
    if (selectedContext.roi_id) params.set("selected_roi_id", selectedContext.roi_id);
    params.set("source_view", selectedContext.source_view || "none");
    params.set("operator_id", "operator_seed5_4_ui");
    if (includePreviewRunId && activePreviewRunId) params.set("run_id", activePreviewRunId);
    return params;
  }

  function parseCommand() {
    setBadge("parser-status", "Parsing", false);
    fetch("/api/llm/parse?" + commandParams(false).toString(), { headers: { Accept: "application/json" } })
      .then(function (response) { return response.json(); })
      .then(renderParserResult)
      .catch(function () { renderParserResult({ status: "llm_parser_blocked", error: { code: "request_failed" } }); });
  }

  function renderPreviewResult(payload) {
    lastPreviewResult = payload;
    var preview = payload && payload.mission_preview || null;
    var waypoints = preview && preview.waypoints || [];
    var safe = Boolean(payload && payload.preview_present && payload.safety_report && payload.safety_report.passed && payload.action_plan_valid !== false && payload.parser_valid !== false);
    var blocked = Boolean(payload && (!safe || (payload.safety_report && payload.safety_report.passed === false) || payload.action_plan_valid === false || payload.parser_valid === false));
    if (payload && payload.run_id) activePreviewRunId = payload.run_id;
    activeRunId = null;
    var approveButton = document.getElementById("approve-execute");
    if (approveButton) approveButton.disabled = !safe;
    setBadge("parser-status", safe ? "Parsed" : (blocked ? "Blocked" : "Preview"), safe);
    var policy = payload && payload.execution_policy;
    text("execution-summary", safe ? "Preview safe; approval required before MAVROS2 OFFBOARD" : "Preview blocked or unsafe");
    text("parsed-command-summary", payload && payload.structured_command ? payload.structured_command.normalized_intent : "Parsed");
    text("contract-summary", summarizeContract(payload && payload.observation_contract));
    text("preview-summary", safe && waypoints.length ? (waypoints.length + " WP") : (safe && policy && policy.camera_roi_action_only ? "Camera ROI" : (safe ? (policy && policy.execution_class || "Action") : (blocked ? "Blocked" : "No waypoint"))));
    text("safety-summary", payload && payload.safety_report ? payload.safety_report.safety_status : "Unknown");
    setTextWithTitle("run-id-summary", shortRunId(payload && payload.run_id), payload && payload.run_id);
    text("execution-mode-summary", policyModeLabel(policy));
    text("upload-ack-summary", "Approval required");
    text("start-ack-summary", "Approval required");
    text("mission-progress-summary", "Not started");
    text("target-distance-summary", "Not started");
    text("rtl-summary", "Not started");
    text("job-state-summary", "Awaiting approval");
    text("preview-waypoint-summary", previewWaypointText(preview));
    text("uploaded-mission-summary", "No OFFBOARD before approval");
    text("execution-semantics-summary", shortSemanticsText(policy));
    renderPreviewWaypoints(safe ? waypoints : []);
    setBadge("execution-status-badge", safe ? "Preview ready" : "Blocked", safe);
    jsonText("preview-output", {
      endpoint: payload && payload.endpoint,
      run_id: payload && payload.run_id,
      parser_status: payload && payload.parser_status,
      parser_valid: payload && payload.parser_valid,
      action_plan_valid: payload && payload.action_plan_valid,
      parser_cache_hit: payload && payload.parser_cache_hit,
      llm_call_count: payload && payload.llm_call_count,
      parser_mode: payload && payload.parser_mode,
      selected_context: selectedContext,
      execution_policy: policy,
      preview_id: preview && preview.preview_id,
      waypoints: waypoints,
      safety_report: payload && payload.safety_report,
      approval_gate: payload && payload.approval_gate,
      viewpoint_computation: preview && preview.viewpoint_computation,
      pre_approval_mission_upload_calls: 0,
      pre_approval_mission_start_calls: 0
    });
    jsonText("execution-output", { status: "approval_required_before_execution", run_id: payload && payload.run_id, execution_policy: policy });
    syncDebugState();
  }

  function previewCommand() {
    text("preview-summary", "Building preview...");
    jsonText("preview-output", { status: "building_oauth_parser_mission_preview" });
    fetch("/api/seed5_4/preview?" + commandParams(false).toString(), { headers: { Accept: "application/json" } })
      .then(function (response) { return response.json(); })
      .then(renderPreviewResult)
      .catch(function () { renderPreviewResult({ preview_present: false, error: { code: "request_failed" } }); });
  }

  function renderApprovalResult(payload) {
    if (payload && payload.run_id) activeRunId = payload.run_id;
    var job = payload && payload.execution_job ? payload.execution_job : null;
    var policy = (job && job.execution_policy) || (payload && payload.approval_record && payload.approval_record.execution_policy) || (lastPreviewResult && lastPreviewResult.execution_policy);
    setTextWithTitle("run-id-summary", shortRunId(payload && payload.run_id), payload && payload.run_id);
    text("execution-mode-summary", policyModeLabel(policy));
    text("job-state-summary", job && job.status ? job.status : payload && payload.approval_status || "Approval pending");
    text("upload-ack-summary", policy && policy.actual_px4_execution ? "Running" : "n/a");
    text("start-ack-summary", policy && policy.actual_px4_execution ? "Running" : "n/a");
    text("mission-progress-summary", policy && policy.actual_px4_execution ? "Running" : "Camera action complete");
    text("target-distance-summary", policy && policy.actual_px4_execution ? "Running" : "n/a");
    text("rtl-summary", policy && policy.actual_px4_execution ? "Running" : "n/a");
    text("uploaded-mission-summary", policy && policy.actual_px4_execution ? "Executor starting" : "No OFFBOARD flight target");
    text("execution-semantics-summary", shortSemanticsText(policy));
    setBadge("execution-status-badge", job && job.status ? job.status : "approved", false);
    jsonText("execution-output", {
      endpoint: payload && payload.endpoint,
      run_id: payload && payload.run_id,
      approval_status: payload && payload.approval_status,
      job_status: job && job.status,
      job_state: job && job.job_state,
      actual_px4_execution: job && job.actual_px4_execution,
      execution_policy: policy,
      job_status_endpoint: payload && payload.job_status_endpoint,
      px4_mission_upload_calls_before_approval: payload && payload.px4_mission_upload_calls_before_approval,
      px4_mission_start_calls_before_approval: payload && payload.px4_mission_start_calls_before_approval
    });
    var status = job && job.status ? job.status : payload && payload.approval_status;
    text("execution-summary", payload && payload.approval_status === "approved_for_mavros2_offboard_execution" ? "MAVROS2 OFFBOARD job " + status : "Approval blocked");
    syncDebugState();
    loadExecutionStatus();
  }

  function approveCommand() {
    text("job-state-summary", "Approving");
    jsonText("execution-output", { status: "approving_preview_and_launching_execution_job", run_id: activePreviewRunId });
    fetch("/api/seed5_4/approve?" + commandParams(true).toString(), { headers: { Accept: "application/json" } })
      .then(function (response) { return response.json(); })
      .then(renderApprovalResult)
      .catch(function () { renderApprovalResult({ approval_status: "request_failed" }); });
  }

  function renderExecutionStatus(payload) {
    if (!payload || (!payload.execution_run && !payload.job)) return;
    var run = payload.execution_run || {};
    var job = payload.job || {};
    var status = payload.job_status || job.status || (run.success ? "succeeded" : "unknown");
    var policy = run.execution_policy || job.execution_policy || (lastPreviewResult && lastPreviewResult.execution_policy);
    var preview = run.mission_preview || (lastPreviewResult && lastPreviewResult.mission_preview);
    var actionPlan = run.action_plan || {};
    var actions = Array.isArray(actionPlan.actions) ? actionPlan.actions.map(function (action) { return action.primitive || action.name || action.action_id; }).filter(Boolean).join(" > ") : "";
    activeRunId = payload.run_id || activeRunId;
    applyRunContext(run);
    text("parsed-command-summary", run.command_text || (actionPlan.intent || "ActionPlan run"));
    text("contract-summary", (run.selected_building_id || (run.selected_context && run.selected_context.building_id)) ? ("building -> " + (run.selected_building_id || run.selected_context.building_id)) : (actions || "ActionPlan"));
    text("preview-summary", preview && Array.isArray(preview.waypoints) && preview.waypoints.length ? (preview.waypoints.length + " WP") : (run.executor_path || actions || "OFFBOARD primitive run"));
    text("safety-summary", run.expert_validation && run.expert_validation.valid === false ? "blocked" : "validated");
    setTextWithTitle("run-id-summary", shortRunId(payload.run_id || activeRunId), payload.run_id || activeRunId);
    text("execution-mode-summary", policyModeLabel(policy, run));
    text("job-state-summary", status);
    text("upload-ack-summary", run.armed_observed === true ? "Observed" : (run.arm_service_success_observed ? "Service OK" : (run.actual_px4_execution === false ? "n/a" : "Waiting")));
    text("start-ack-summary", run.offboard_mode_observed === true ? "Observed" : (run.offboard_mode_observed_or_accepted ? "Accepted" : (run.actual_px4_execution === false ? "n/a" : "Waiting")));
    text("mission-progress-summary", run.scan_segment_count ? (run.scan_segment_count + " scan segments") : (run.px4_controlled_motion_observed ? "PX4 telemetry motion OK" : missionProgressSummary(run)));
    var dist = (typeof run.target_distance_m === "number") ? run.target_distance_m : run.min_distance_to_target_m;
    text("target-distance-summary", typeof dist === "number" ? dist.toFixed(3) + " m" : (run.actual_px4_execution === false ? "n/a" : "Waiting"));
    text("rtl-summary", run.return_home_degraded === true ? "Land fallback" : (run.rtl_mode_observed === true ? "RTL observed" : (run.land_or_rtl_completed === true ? "Landed" : run.land_or_rtl_completed === false ? "Not complete" : (run.actual_px4_execution === false ? "n/a" : "Waiting"))));
    text("execution-summary", "MAVROS2 OFFBOARD job " + status);
    text("preview-waypoint-summary", previewWaypointText(preview));
    text("uploaded-mission-summary", run.compact_execution_target_enu_m ? (round(run.compact_execution_target_enu_m.x, 1) + "E / " + round(run.compact_execution_target_enu_m.y, 1) + "N") : uploadedMissionSummary(null, run));
    var relation = run.preview_uploaded_mission_relation || {};
    text("execution-semantics-summary", shortSemanticsText(policy, relation));
    setBadge("execution-status-badge", status, status === "succeeded" || status === "succeeded_camera_roi_action");
    jsonText("execution-output", {
      run_id: payload.run_id,
      job_status: status,
      job_state: job.job_state,
      success: run.success,
      actual_px4_execution: run.actual_px4_execution,
      execution_policy: policy,
      offboard_claim_boundary: run.claim_boundary,
      mission_progress_evidence: run.mission_progress_evidence,
      approval_status: run.approval_status || job.approval_status,
      armed_observed: run.armed_observed,
      offboard_mode_observed_or_accepted: run.offboard_mode_observed_or_accepted,
      min_distance_to_target_m: run.min_distance_to_target_m,
      compact_target_reached_within_1_5m: run.compact_target_reached_within_1_5m,
      land_or_rtl_completed: run.land_or_rtl_completed,
      camera_frame_after: run.camera_frame_after,
      position_trace_path: run.position_trace_path
    });
  }

  function loadExecutionStatus() {
    if (!activeRunId) return;
    fetch("/api/seed5_4/execution/status?run_id=" + encodeURIComponent(activeRunId), { headers: { Accept: "application/json" } })
      .then(function (response) { return response.json(); })
      .then(renderExecutionStatus)
      .catch(function () {});
  }

  function loadCurrentExecutionSummary() {
    fetch("/api/seed5_4/execution/status", { headers: { Accept: "application/json" } })
      .then(function (response) { return response.json(); })
      .then(function (payload) {
        if (!payload || !payload.ok || !payload.execution_run || !payload.execution_run.actual_px4_execution) return;
        renderExecutionStatus(payload);
      })
      .catch(function () {});
  }

  function loadPreviousExecutionSummary() {
    fetch("/api/seed5_4/execution/status", { headers: { Accept: "application/json" } })
      .then(function (response) { return response.json(); })
      .then(function (payload) {
        var run = payload && payload.execution_run || {};
        if (!payload || !payload.run_id || !run.actual_px4_execution) return;
        var prevStatus = payload.job_status || "unknown";
        var prevTarget = typeof run.min_distance_to_target_m === "number" ? run.min_distance_to_target_m.toFixed(3) + "m" : "n/a";
        text("previous-run-summary", prevStatus + " | " + shortRunId(payload.run_id) + " | target " + prevTarget + " | RTL " + (run.rtl_completed ? "complete" : "n/a"));
        setTextWithTitle("previous-run-summary", document.getElementById("previous-run-summary").textContent, payload.run_id);
      })
      .catch(function () {});
  }

  function renderClaimBoundary(payload) {
    if (!payload) return;
    var summary = payload.claim_boundary_summary || {};
    var claim = payload.claim_boundary || {};
    var parser = payload.parser_source_matrix || {};
    var returnHome = payload.return_home_claim_audit || {};
    var stopHover = payload.stop_hover_claim_audit || {};
    var scan = payload.scan_recon_claim_audit || {};
    var rows = Array.isArray(parser.rows) ? parser.rows : [];
    var oauthRows = rows.filter(function (row) { return row.oauth_parse_status === "parsed" || row.parser_status === "parsed"; }).length;
    var smokeRows = rows.filter(function (row) { return row.claim_smoke_only === true; }).length;
    var returnText = returnHome.claim_text || summary.return_home || "RTL not claimed complete";
    var stopText = stopHover.claim_text || summary.stop_and_hover || "No active abort claim";
    var scanText = scan.claim_text || summary.scan || "Compact scan only";
    setTextWithTitle("claim-execution-boundary", "MAVROS2 OFFBOARD", summary.execution || claim.primary_claim_boundary || "No PX4 AUTO.MISSION upload/start claim");
    setTextWithTitle("claim-return-home", "Land fallback", returnText);
    setTextWithTitle("claim-stop-hover", "Hold only", stopText);
    setTextWithTitle("claim-parser-source", "Parser QA: OAuth " + oauthRows + "/7", summary.parser || "OAuth parser QA evidence is separate from execution wrapper evidence");
    setTextWithTitle("claim-execution-source", "smoke/cache " + smokeRows + "/7", "Execution evidence: smoke/cache wrappers " + smokeRows + "/7; Seed 5.4.2 wrapper evidence is deterministic smoke/cache and is not claimed as OAuth-driven execution");
    setTextWithTitle("claim-scan-boundary", "3-segment recon", scanText);
    setTextWithTitle("claim-seed6-gate", payload.seed6_started || payload.seed6_allowed ? "Blocked" : "Not started / not allowed", "seed6_started=false; seed6_allowed=false");
    window.seed543ClaimBoundary = payload;
  }

  function loadClaimBoundary() {
    fetch("/api/seed5_4_3/claim-boundary", { headers: { Accept: "application/json" } })
      .then(function (response) { return response.json(); })
      .then(renderClaimBoundary)
      .catch(function () {
        text("claim-execution-boundary", "claim boundary unavailable");
      });
  }

  function renderSeed532Status(payload) {
    if (!payload) return;
    var context = payload.selected_context || {};
    var plan = payload.action_plan_preview || {};
    var validation = payload.validation_result || {};
    var approval = payload.approval_gate || {};
    var backend = payload.backend_capability_status || {};
    var fsm = payload.fsm_status || {};
    var actions = Array.isArray(plan.actions) ? plan.actions.map(function (action) { return action.primitive; }).join(" > ") : "n/a";
    var selected = context.building_id || context.roi_id || "none";
    text("seed532-context-summary", selected);
    text("seed532-plan-summary", plan.plan_id ? actions : "No ActionPlan");
    text("seed532-validation-summary", validation.valid ? "valid" : "blocked");
    text("seed532-approval-summary", approval.required ? approval.status : "not_required");
    text("seed532-backend-summary", backend.stable_backend_exists ? "stable backend" : "capability unavailable");
    text("seed532-gate-summary", "seed5_4_allowed=" + String(Boolean(backend.seed5_4_allowed)));
    text("seed532-fsm-summary", fsm.terminal_state || "pending");
    text("seed532-claim-summary", payload.claim_boundary || "semantic middleware only");
    window.seed532Status = payload;
  }

  function loadSeed532Status() {
    fetch("/api/seed5_3_2/status", { headers: { Accept: "application/json" } })
      .then(function (response) { return response.json(); })
      .then(renderSeed532Status)
      .catch(function () {
        text("seed532-backend-summary", "status unavailable");
      });
  }

  function loadWorld() {
    fetch("/api/world", { headers: { Accept: "application/json" } })
      .then(function (response) { return response.json(); })
      .then(function (payload) { if (payload.world) renderWorld(payload.world); })
      .catch(function () { text("scenario-id", "world unavailable"); });
  }

  function loadState() {
    fetch("/api/state", { headers: { Accept: "application/json" } })
      .then(function (response) { return response.json(); })
      .then(function (payload) {
        text("remote-root", payload.remote_root || "/home/jimin/Codex/Project-2");
      })
      .catch(function () {});
  }

  function pollLive() {
    return fetch("/api/live/status", { headers: { Accept: "application/json" } })
      .then(function (response) { return response.json(); })
      .then(function (payload) { renderLiveStatus(payload); return payload; })
      .catch(function () {
        var fallback = { ok: false, live_bridge_process: { running: false }, camera: { status: "unavailable" }, telemetry: { status: "unavailable" } };
        renderLiveStatus(fallback);
        return fallback;
      });
  }

  document.addEventListener("DOMContentLoaded", function () {
    document.body.dataset.shellState = "seed5-4-offboard-demo";
    syncDebugState();
    loadWorld();
    loadState();
    pollLive();
    loadSeed532Status();
    loadClaimBoundary();
    resetFlow("No active run");
    loadCurrentExecutionSummary();
    loadPreviousExecutionSummary();
    var parseButton = document.getElementById("parse-command");
    var previewButton = document.getElementById("preview-command");
    var approveButton = document.getElementById("approve-execute");
    var input = document.getElementById("command-input");
    var overlayToggle = document.getElementById("toggle-risk-overlays");
    if (overlayToggle) overlayToggle.addEventListener("change", function () {
      document.body.dataset.riskOverlays = overlayToggle.checked ? "on" : "off";
    });
    document.body.dataset.riskOverlays = "off";
    if (parseButton) parseButton.addEventListener("click", parseCommand);
    if (previewButton) previewButton.addEventListener("click", previewCommand);
    if (approveButton) approveButton.addEventListener("click", approveCommand);
    if (input) input.addEventListener("input", function () { resetFlow("Command changed"); });
    window.seed53PollLiveNow = pollLive;
    window.setInterval(pollLive, 750);
    window.setInterval(function () { if (activeRunId) loadExecutionStatus(); }, 5000);
  });
}());
