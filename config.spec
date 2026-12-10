config:
  # string, default "camera".
  # ROS namespace / topic prefix for all streams.
  camera_name: camera

  # string, default "dabai_dcw.launch.py".
  # Launch file from the vendored OrbbecSDK_ROS2 driver, selected per
  # camera model — e.g. "gemini_330_series.launch.py" for the Gemini
  # 335/336 (330-series) cameras.
  launch_file: dabai_dcw.launch.py

  # bool, default true. HW-align depth to the color frame.
  depth_registration: true

  # bool, default false. Debug RViz viewer; off in headless deploys.
  enable_d2c_viewer: false

  # int, defaults 640 / 480 / 10.
  # Color stream width / height / fps.
  color_width: 640
  color_height: 480
  color_fps: 10

  # string, default "MJPG". Color pixel format.
  color_format: MJPG

  # int, defaults 640 / 400 / 10.
  # Depth stream width / height / fps. 0 disables the depth stream.
  depth_width: 640
  depth_height: 400
  depth_fps: 10

  # string, default "". Pin to a specific device when several are
  # connected.
  serial_number: ""

  # string, default "". Pin to a specific USB port.
  usb_port: ""

  # float, seconds, default 30.0; must be > 0.
  # Max wait for the first RGB frame in on_activate before failing.
  sentinel_timeout_s: 30.0

  # int, default 640; 0 keeps the sensor resolution.
  # Longest side fed to the camera/snapshot + camera/depth_snapshot MCP
  # tools. Snapshots are for agents and the web client, not the skills'
  # pixel-accurate path (that reads the rgb/depth topics directly).
  snapshot_max_width: 640

  # int, default 85; 1..100.
  # JPEG quality for both snapshot tools.
  snapshot_jpeg_quality: 85

  # float, metres, default 3.0; must be > 0.
  # depth_snapshot folds 0..this range into 8-bit grey (near = dark).
  # Display-only: metric depth is not preserved in the JPEG.
  snapshot_max_depth_m: 3.0

  # string, default "". Camera key reported by the calibrated_snapshot MCP
  # contract; must equal the deployment calibration's camera_key.
  # calibrated_camera_key: "..."

  # list[list[float]] 3x3 + list[float], optional. Rectification applied to
  # calibrated_snapshot only (the preview snapshot stays raw). Omit for no
  # undistortion; the planar hand-eye matrix must be solved on the same mode.
  # undistort_k: [[fx, 0, cx], [0, fy, cy], [0, 0, 1]]
  # undistort_d: [k1, k2, p1, p2, k3]

  # int, 1..100, default 95. JPEG quality for calibrated_snapshot. This
  # contract always keeps the sensor resolution (max_width is not applied).
  # calibrated_jpeg_quality: 95

  # Topic-name overrides (rarely needed; derived from camera_name
  # otherwise):
  # rgb_topic:          /<camera_name>/color/image_raw
  # depth_topic:        /<camera_name>/depth/image_raw
  # camera_info_topic:  /<camera_name>/color/camera_info
