"""One read-only C6 observation, with the normal Fast-RUA JSON event stream.

Pass a UTF-8 prompt on line one. Keep stdin open until completion, or send
STOP on its own line / close stdin to cancel. Run in a dedicated process.
"""
import os
import signal
import sys
from threading import Thread

import general_task as task


class ObservationClient(task.PrimitiveClient):
    def __init__(self):
        # primitive.py selects the SDK's ReadOnly device in session_read.
        super().__init__(mode="session_read")

    def call(self, request, mode):
        if mode != "state" or request not in (
            {"action": "state"}, {"action": "state", "force": True}
        ):
            raise task.Stop("只读观察拒绝非状态请求")
        return super().call(request, mode)


def read_state(request, mode):
    # Do not use call_primitive's standalone process fallback.
    client = task.primitive_session
    if not isinstance(client, ObservationClient):
        raise task.Stop("只读会话不可用")
    return client.call(request, mode)


class ObservationHost(task.C6Host):
    public = ("task", "state", "look", "find", "measure", "things",
              "camera", "image", "depth", "to_world", "to_pixel")

    def __init__(self, instruction, sam, attach, *, track_cubes=False):
        super().__init__(instruction, sam, attach, read_only=True,
                         track_cubes=track_cubes)

    def prepare_gripper(self, *, startup=True):
        return None

    def dispatch(self, name, args, kwargs):
        if name not in self.public:
            raise task.Stop("只读观察禁止运动、夹爪操作和预演")
        return super().dispatch(name, args, kwargs)

    def _execute(self, request):
        raise task.Stop("只读观察禁止执行动作")


def monitor(stream):
    try:
        while not task.stop.is_set():
            line = stream.readline(128)
            if not line or line.strip().upper() == b"STOP":
                return
    finally:
        task.stop.set()


def main():
    from pathlib import Path
    binary=str(Path(__file__).resolve().parent/"isolation")
    if os.environ["PATH"].split(os.pathsep)[0]!=binary:
        os.environ["PATH"]=binary+os.pathsep+os.environ["PATH"]
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: task.stop.set())
    if hasattr(signal, "SIGHUP"):
        signal.signal(signal.SIGHUP, lambda *_: task.stop.set())
    port = os.environ.get("RUA_PORT", "")
    if (not port.isascii() or not port.isdecimal() or len(port) > 5
            or not 1 <= int(port) <= 65535 or int(port) == 18727
            or not os.environ.get("VLLM_API_KEY")):
        task.emit(event="error", text="需要显式指定 5G 转发端口和本次会话凭据")
        return 2

    # An unbuffered reader avoids holding Python's stdin lock at shutdown.
    stream = os.fdopen(sys.stdin.fileno(), "rb", buffering=0, closefd=False)
    first = stream.readline(8193)
    if not first or first.strip().upper() == b"STOP" or task.stop.is_set():
        task.emit(event="done", text="已取消观察")
        return 0
    if not first.endswith(b"\n") or len(first) > 8192 or not first.strip():
        task.emit(event="error", text="需要一行非空的观察指令")
        return 2
    try:
        prompt = first.decode("utf-8").strip()
    except UnicodeDecodeError:
        task.emit(event="error", text="观察指令需使用 UTF-8")
        return 2
    prefix = "只观察，不移动机械臂。"
    if not prompt.startswith(prefix):
        prompt = prefix + prompt
    task.PrimitiveClient = ObservationClient
    task.call_primitive = read_state
    task.C6Host = ObservationHost
    Thread(target=monitor, args=(stream,), daemon=True).start()
    if not task.stop.is_set():
        task.main(prompt)
    else:
        task.emit(event="done", text="已取消观察")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
