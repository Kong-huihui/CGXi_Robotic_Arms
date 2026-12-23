"""RealSense startup shared by local preview and the C6 task worker."""
from contextlib import suppress

import pyrealsense2 as rs


def camera_error(name, serial, error):
    label = {"beam": "横梁", "wrist": "腕部"}.get(name, name)
    detail = str(error)
    if "VIDIOC_S_FMT" in detail and "errno=5" in detail:
        detail = "USB 视频流配置失败（VIDIOC_S_FMT，I/O 错误 5），请检查 USB 连接"
    return f"{label}相机 {serial}：{detail}"


def open_stream(serial, depth, stop, retry):
    """Retry transient startup failures only, before publishing any frame."""
    for attempt in range(3):
        if stop.is_set():
            return None
        pipeline = rs.pipeline()
        config = rs.config()
        config.enable_device(serial)
        config.enable_stream(rs.stream.color, 848, 480, rs.format.rgb8, 30)
        if depth:
            config.enable_stream(rs.stream.depth, 848, 480, rs.format.z16, 30)
        ready = False
        try:
            profile = pipeline.start(config)
            if profile.get_device().get_info(rs.camera_info.serial_number) != serial:
                raise ValueError("相机序列号与请求不符")
            # Preserve the existing 20-frame warmup. The caller receives frame 20.
            for _ in range(19):
                if stop.is_set():
                    return None
                pipeline.wait_for_frames(2200)
            ready = True
            return pipeline
        except RuntimeError as error:
            transient = ("disconnected", "reconnect", "errno=5", "input/output error",
                         "frame didn't arrive", "no device connected", "device unavailable")
            if attempt == 2 or not any(s in str(error).lower() for s in transient):
                raise
            retry(attempt + 1, error)
        finally:
            if not ready:
                with suppress(RuntimeError):
                    pipeline.stop()
                del pipeline
        if stop.wait(.5 * (attempt + 1)):
            return None
