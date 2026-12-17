# SPDX-License-Identifier: Apache-2.0
"""sensor_msgs/Image -> JPEG conversion for the camera snapshot contracts.

Kept free of rclpy and robonix imports so it can be unit-tested without a ROS
graph: callers pass anything exposing ``height``, ``width``, ``encoding``,
``step`` and ``data`` (``sensor_msgs/msg/Image`` satisfies that).

The snapshot contracts are one-shot RPCs for agents and the web client, not the
high-rate data plane, so converting through Pillow is fine. ``mjpeg``/``jpeg``
payloads are passed through untouched when no downscale is requested; otherwise
they are decoded, resized and re-encoded.
"""

from __future__ import annotations

from io import BytesIO

import numpy as np
from PIL import Image as PILImage

# Encodings whose `data` is already an encoded still image.
_PASSTHROUGH = frozenset({"mjpeg", "jpeg", "jpg"})

# channels + numpy dtype per raw pixel encoding. Depth encodings are metric
# (16UC1 in millimetres, 32FC1 in metres) and get normalised for display.
_RAW_ENCODINGS = {
    "rgb8": (3, np.uint8),
    "bgr8": (3, np.uint8),
    "rgba8": (4, np.uint8),
    "bgra8": (4, np.uint8),
    "mono8": (1, np.uint8),
    "8uc1": (1, np.uint8),
    "16uc1": (1, np.uint16),
    "mono16": (1, np.uint16),
    "32fc1": (1, np.float32),
}


def to_jpeg(
    msg,
    *,
    max_width: int = 640,
    quality: int = 85,
    max_depth_m: float = 3.0,
) -> tuple[bytes, int, int]:
    """Encode one Image message as JPEG.

    Returns ``(jpeg_bytes, width, height)`` where width/height describe the
    encoded image (after an optional downscale). ``max_width=0`` keeps the
    original resolution; a passthrough payload is then not re-encoded.
    """
    width = int(msg.width)
    height = int(msg.height)
    if width <= 0 or height <= 0:
        raise ValueError(f"invalid image size {width}x{height}")
    encoding = str(msg.encoding or "").lower()

    if encoding in _PASSTHROUGH and (max_width <= 0 or width <= max_width):
        return bytes(msg.data), width, height

    if encoding in _PASSTHROUGH:
        image = PILImage.open(BytesIO(bytes(msg.data)))
        image.load()
        image = image.convert("RGB")
    else:
        image = PILImage.fromarray(_pixels(msg, encoding, width, height, max_depth_m))

    if max_width > 0 and image.width > max_width:
        target_h = max(1, round(image.height * max_width / image.width))
        image = image.resize((max_width, target_h), PILImage.LANCZOS)

    buf = BytesIO()
    image.save(buf, format="JPEG", quality=int(quality))
    return buf.getvalue(), image.width, image.height


def calibrated_jpeg(
    msg,
    *,
    k,
    d,
    quality: int = 95,
) -> tuple[bytes, int, int]:
    """Undistort (same-K) and force-encode one Image message as JPEG.

    Mirrors the calibration tool: ``cv2.undistort(image, K, D)`` keeps the
    original intrinsics as ``newCameraMatrix``. The result is always decoded
    and re-encoded (never passed through), so ``quality`` and the
    ``undistorted-sameK-v1`` processing mode both apply.
    """
    image, width, height = _calibrated_bgr(msg, k=k, d=d)
    import cv2

    ok, encoded = cv2.imencode(
        ".jpg", image,
        [int(cv2.IMWRITE_JPEG_QUALITY), int(quality)],
    )
    if not ok:
        raise RuntimeError("could not encode the calibrated frame")
    return encoded.tobytes(), width, height


def calibrated_rgb(
    msg,
    *,
    k,
    d,
) -> tuple[bytes, int, int]:
    """Undistort (same-K) and return packed RGB8 bytes for camera/capture."""
    image, width, height = _calibrated_bgr(msg, k=k, d=d)
    rgb = np.ascontiguousarray(image[:, :, ::-1])
    return rgb.tobytes(), width, height


def _calibrated_bgr(msg, *, k, d):
    """Undistort one Image message to a BGR uint8 array (same-K)."""
    try:
        import cv2
    except ImportError as exc:
        raise RuntimeError(
            "OpenCV (cv2) is required for calibrated camera images"
        ) from exc

    width = int(msg.width)
    height = int(msg.height)
    if width <= 0 or height <= 0:
        raise ValueError(f"invalid image size {width}x{height}")
    encoding = str(msg.encoding or "").lower()

    if encoding in _PASSTHROUGH:
        bgr = cv2.imdecode(
            np.frombuffer(bytes(msg.data), np.uint8), cv2.IMREAD_COLOR
        )
        if bgr is None:
            raise ValueError("could not decode the camera frame")
    else:
        pixels = _pixels(msg, encoding, width, height, 3.0)
        # _pixels returns RGB for every colour encoding; OpenCV wants BGR.
        bgr = (
            np.ascontiguousarray(pixels[:, :, ::-1])
            if pixels.ndim == 3
            else np.ascontiguousarray(pixels)
        )

    camera_matrix = np.asarray(k, dtype=np.float64).reshape(3, 3)
    dist_coeffs = np.asarray(d, dtype=np.float64).reshape(-1)
    image = cv2.undistort(bgr, camera_matrix, dist_coeffs, None, camera_matrix)
    return image, int(image.shape[1]), int(image.shape[0])


def _pixels(
    msg, encoding: str, width: int, height: int, max_depth_m: float
) -> np.ndarray:
    spec = _RAW_ENCODINGS.get(encoding)
    if spec is None:
        raise ValueError(f"unsupported image encoding: {encoding!r}")
    channels, dtype = spec

    row_bytes = width * channels * np.dtype(dtype).itemsize
    # `step` may exceed the pixel bytes per row (row padding) — slice it off
    # instead of assuming the buffer is tightly packed.
    step = int(getattr(msg, "step", 0) or row_bytes)
    if step < row_bytes:
        raise ValueError(f"step {step} < row size {row_bytes}")
    raw = np.frombuffer(bytes(msg.data), dtype=np.uint8, count=step * height)
    rows = raw.reshape(height, step)[:, :row_bytes]
    pixels = rows.reshape(height, row_bytes).view(dtype)
    arr = pixels.reshape(height, width) if channels == 1 else pixels.reshape(
        height, width, channels
    )

    if encoding == "rgb8":
        return arr
    if encoding == "bgr8":
        return arr[:, :, ::-1]
    if encoding == "rgba8":
        return arr[:, :, :3]
    if encoding == "bgra8":
        return arr[:, :, [2, 1, 0]]
    if encoding in ("mono8", "8uc1"):
        return arr
    # Depth: normalise metres to 8-bit grey so the JPEG is a usable preview.
    # Metric depth is not preserved — consumers that need metres read the
    # `camera/depth` topic instead.
    if encoding in ("16uc1", "mono16"):
        metres = arr.astype(np.float32) / 1000.0
    else:  # 32fc1
        metres = arr.astype(np.float32)
    grey = np.clip(metres / max(max_depth_m, 1e-6) * 255.0, 0.0, 255.0)
    grey = np.nan_to_num(grey, nan=0.0, posinf=255.0, neginf=0.0)
    return grey.astype(np.uint8)
