# primitive-orbbec-camera-rbnx

Robonix package wrapping **Orbbec RGBD cameras** — a multi-model driver layer over the vendored OrbbecSDK_ROS2, with the launch file selected by config (`launch_file`). Validated on **Dabai DCW** and **Gemini 336L** (330-series). Owns the `primitive/camera/*` namespace. Exposes the camera's RGB + depth + camera_info streams under generic contracts plus the JPEG `snapshot` / `depth_snapshot` preview tools and the full-resolution `calibrated_snapshot` pick-stack tool, so consumers (grasp / detection / scene / vision skills / Pilot / the web client) resolve names through atlas — no hardcoded `/camera/color/image_raw` paths on the consumer side.

Catalog name: `robonix.primitive.orbbec.camera`.

## Capability surface

| Contract                                | Mode       | Transport | Source / handler                                            |
| --------------------------------------- | ---------- | --------- | ----------------------------------------------------------- |
| `robonix/primitive/camera/driver`       | rpc        | gRPC      | `Driver(CMD_INIT, config_json)` — lifecycle gate            |
| `robonix/primitive/camera/rgb`          | topic_out  | ROS 2     | `/<camera_name>/color/image_raw` (sensor_msgs/Image)        |
| `robonix/primitive/camera/depth`        | topic_out  | ROS 2     | `/<camera_name>/depth/image_raw` (sensor_msgs/Image; HW-aligned to color when `depth_registration=true`) |
| `robonix/primitive/camera/camera_info`  | topic_out  | ROS 2     | `/<camera_name>/color/camera_info` (sensor_msgs/CameraInfo) |
| `robonix/primitive/camera/snapshot`     | rpc        | MCP       | `snapshot` tool — latest RGB frame as JPEG (sensor_msgs/Image) |
| `robonix/primitive/camera/depth_snapshot` | rpc      | MCP       | `depth_snapshot` tool — depth as 8-bit grey JPEG (preview only) |
| `robonix/primitive/camera/calibrated_snapshot` | rpc | MCP      | `calibrated_snapshot` tool — full-resolution RGB, optional undistortion; JSON with `jpeg_base64` + capture metadata |
| `robonix/primitive/camera/capture` | rpc        | MCP       | `capture` tool — rectified RGB8 `sensor_msgs/Image`, matching `CameraInfo`, timestamp and calibration revision (depth is rejected when disabled) |

`camera_info`, `calibrated_snapshot` and `capture` are **package-locally defined** (see `capabilities/primitive/camera/*.v1.toml`) because the robonix global tree does not ship them yet; codegen + atlas merge package-level capabilities automatically. Consumers use `camera_info` to synchronize RGB frames and, when depth is enabled, to back-project detections. The current deploy disables depth (`depth_width: 0`) and maps bbox pixels through the calibrated planar hand-eye matrix instead.

All three snapshot tools share one persistent-subscription cache: the latest raw frame per stream is kept, JPEG encoding happens only when a call arrives, and a call older than one second is served by a one-shot re-read. `camera/rgb` / `camera/depth` remain the high-rate data plane for skills.

- `snapshot` / `depth_snapshot` are the agent-facing previews (downscaled to `snapshot_max_width`, JPEG bytes in a `sensor_msgs/Image`). Pilot sees the RGB frame as vision input and the web client renders it; `depth_snapshot` folds metric depth into an 8-bit grey preview.
- `calibrated_snapshot` is the pick-stack frame for the detection service: sensor resolution, never downscaled, same-K-undistorted with the camera_info K/D (`cv2.undistort(img, K, D, newCameraMatrix=K)`, requires OpenCV), force re-encoded as JPEG, and returned as a JSON envelope (`camera_key`, `mime_type`, `jpeg_base64`, `captured_at_unix_s`, `age_s`, `frame_id`, `image_size`) so consumers know which calibration the pixels belong to.
- `capture` is the newer standard alias consumed by `object_detect_for_arm`: it returns the same full-resolution, same-K-undistorted RGB pixels as raw `rgb8` bytes with matching `camera_info`, acquisition stamp, `age_s`, `sample_id` and `calibration_revision`; requesting depth returns `ok=false` while this deploy has depth disabled.

`extrinsics` stays undeclared until a real handler exists — per the packaging rules, manifest entries must correspond to real `declare_ros2_*/@cap.mcp(...)` handlers.

## Boot ordering

Boot this **before** any consumer of `primitive/camera/*`. In the deployed pick stack, `object_detect_for_arm` resolves the camera provider and captures `calibrated_snapshot` frames (plus the `rgb` / `camera_info` streams when it needs them) during its `Driver(CMD_INIT)` call. `grasp_planning` and `arm_manipulation` consume the detection result and do not read camera topics directly.

## Driver-init lifecycle

`start.sh` brings up the atlas bridge — no ROS spawn. The bridge opens a gRPC server, registers the provider, declares only `primitive/camera/driver` (auto-emitted by the framework when codegen produces a `Driver` Servicer), then blocks on `Driver(CMD_INIT, config_json)`.

When `rbnx boot` invokes Init it passes the manifest's `config:` block as JSON. The lifecycle then runs:

1. `CMD_INIT`: parse and validate cfg (camera name, resolution / fps, `depth_registration`, USB pin, sentinel timeout, `expected_camera_key`);
2. `CMD_ACTIVATE`: spawn `ros2 launch orbbec_camera <launch_file> …`;
3. wait for the first `sensor_msgs/Image` and `sensor_msgs/CameraInfo` on the configured RGB topics (sentinel);
4. derive the camera fingerprint from the actual device (driver-log serial/format, camera_info K/D, image size, processing mode) and compare it with `expected_camera_key` — mismatch returns `state="error"` with the actual fingerprint and kills the driver;
5. declare `primitive/camera/{rgb, depth, camera_info}` on atlas;
6. subscribe both streams so the snapshot RPCs serve the latest frame.

The snapshot MCP tools are declared at startup (before `CMD_INIT`), the same
way every Robonix provider advertises its capabilities; until the camera is
activated their handlers report that no stream is available.

Atlas only ever advertises endpoints we've confirmed are publishing. `CMD_DEACTIVATE` drops the snapshot subscriptions and kills the orbbec subprocess; `CMD_SHUTDOWN` additionally stops the ROS context so the process exits cleanly. Idempotent.

If the camera is not connected or the driver stalls, the sentinel times out and Init returns `state="error"`.

## Layout

```
primitive-orbbec-camera-rbnx/
├── package_manifest.yaml
├── capabilities/
│   └── primitive/camera/{camera_info,calibrated_snapshot}.v1.toml  # package-local contracts
├── orbbec_camera/
│   ├── __init__.py
│   ├── images.py                              # sensor_msgs/Image → JPEG (pure, unit-tested)
│   └── main.py                                # lifecycle + sentinel + snapshot tools
├── tests/
│   └── test_snapshot_images.py                # conversion unit tests (no ROS graph)
├── scripts/
│   ├── build.sh                               # colcon build src + rbnx codegen
│   └── start.sh                               # source ROS, exec main
└── src/
    └── OrbbecSDK_ROS2/                        # VENDORED orbbec/OrbbecSDK_ROS2
        ├── orbbec_camera/                     # ROS 2 driver pkg
        ├── orbbec_camera_msgs/
        └── orbbec_description/
```

## Config (passed via `Driver(CMD_INIT, config_json)`)

```yaml
launch_file:        dabai_dcw.launch.py  # any launch file the vendored driver ships, per model —
                                     # e.g. gemini_330_series.launch.py (Gemini 335/336)
camera_name:        camera        # ROS namespace; topic prefix
depth_registration: true          # HW-align depth to color frame
enable_d2c_viewer:  false         # debug RViz; off in deploy
color_width:        640
color_height:       480
color_fps:          10            # dabai_dcw firmware default
color_format:       MJPG          # pixel format passed to the driver
depth_width:        640           # 0 disables the depth stream
depth_height:       400
depth_fps:          10
serial_number:      ""            # pin to specific device when multiple connected
usb_port:           ""
sentinel_timeout_s: 30.0          # max wait for first RGB frame in on_activate
snapshot_max_width: 640           # preview snapshots downscale to this width; 0 = sensor resolution
snapshot_jpeg_quality: 85         # preview JPEG quality, 1..100
snapshot_max_depth_m: 3.0         # depth preview: 0..this range → 8-bit grey (near = dark)
# Calibrated frame (camera/calibrated_snapshot, pick stack):
expected_camera_key: ""          # required; SHA-256 fingerprint of the actual device mode
                                 # (serial + stream format + camera_info K/D + WxH +
                                 # processing "undistorted-sameK-v1"); must equal
                                 # camera_key in config/grasp/calibration.json
calibrated_jpeg_quality: 95      # 1..100; this frame always keeps the sensor resolution
# Topic-name overrides (rarely needed):
# rgb_topic:          /<camera_name>/color/image_raw
# depth_topic:        /<camera_name>/depth/image_raw
# camera_info_topic:  /<camera_name>/color/camera_info
```

### Multiple instances

The atlas `provider_id` comes from `RBNX_INSTANCE_NAME` (injected per instance by rbnx), falling back to `orbbec_camera`. The same package can therefore be deployed several times (e.g. `front_camera` + `arm_camera`), but each instance must also set a distinct `camera_name` — atlas isolation alone does not prevent ROS 2 topic collisions.

## Build / run standalone

```bash
bash scripts/build.sh                           # colcon build vendored src + rbnx codegen
ROBONIX_ATLAS=127.0.0.1:50051 \
    bash scripts/start.sh                       # registers, awaits Init
```

To drive the lifecycle manually (without `rbnx boot`), call the camera's `Driver` service with `CMD_INIT` and a config JSON, then call `CMD_ACTIVATE`. Init only validates configuration; Activate returns after the first RGB frame + CameraInfo is observed, the camera fingerprint matches `expected_camera_key`, and the three topic streams are declared.

## Verification

```bash
rbnx caps | grep camera
# Expected: orbbec_camera provider with
#   robonix/primitive/camera/{driver, rgb, depth, camera_info, snapshot, depth_snapshot, calibrated_snapshot}

ros2 topic hz /camera/color/image_raw           # ~10 Hz with default fps
ros2 topic hz /camera/depth/image_raw           # ~10 Hz
ros2 topic echo /camera/color/camera_info --once  # K, D, R, P intrinsics
```

Snapshot path (needs Pilot; the tool name is the contract leaf):

```bash
rbnx ask '只调用 provider_id=orbbec_camera 的 robonix/primitive/camera/snapshot 获取一帧，并描述你看到了什么；不要执行任何运动。'
```

The reply should describe the scene, which also proves Pilot attached the
frame as vision input. Without Pilot, any MCP client can call the tool after
resolving it through `Atlas/ConnectCapability`; the payload is a
`sensor_msgs/Image` whose `data` is base64 JPEG.

## Vendor / upstream

`src/OrbbecSDK_ROS2/` is a verbatim copy of [orbbec/OrbbecSDK_ROS2](https://github.com/orbbec/OrbbecSDK_ROS2). The Dabai DCW firmware-blob SDK ships under `orbbec_camera/SDK/{include,lib}/`. If anything diverges from upstream, drop a `*.patch` alongside `src/` documenting the diff.

## License

This package: Apache-2.0. Vendored OrbbecSDK_ROS2: see its LICENSE file.
