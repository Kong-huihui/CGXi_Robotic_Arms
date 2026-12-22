"""Prepare the isolated ACT 5G launcher on the C6 workstation.

Place this script beside network_policy.py, client.py and wire.py in
calibration/c6_ros2/act_5g. Running it only generates files in act_5g.
No services, model processes, camera or robot connections are started.
"""

import argparse
import hashlib
import os
from pathlib import Path
from tempfile import TemporaryDirectory


COPY = (
    "temporal.py", "streaming.py", "arm.py", "arm.sh", "act_feedback.py",
    "eyes.py", "eyes.sh", "status.py", "grip_review.py", "parking.py",
)
NETWORK = ("network_policy.py", "client.py", "wire.py")


def edit(text, before, after):
    if text.count(before) != 1:
        raise ValueError(f"Unexpected ACT source at {before[:60]!r}")
    return text.replace(before, after, 1)


def section(text, first, following, new=""):
    start = text.index(first)
    end = text.index(following, start)
    return edit(text, text[start:end], new)


def launcher(text):
    text = section(text, '    parser = argparse.ArgumentParser(', '    os.umask(0o077)', '''
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("mode", choices=("check", "move", "status", "stop"))
    parser.add_argument("--attended", action="store_true",
                        help="Confirm operator attendance and clear workcell for this single move")
    args = parser.parse_args()
    if args.attended != (args.mode == "move"):
        parser.error("move requires --attended, which is valid only for move")
    if args.mode in ("status", "stop"):
        return inspect(stop=args.mode == "stop")
    worker = ["/usr/bin/python3", "-Bu", str(SRC / "worker.py"), args.mode]
    if args.attended:
        worker.append("--attended")
''')
    return edit(text, 'request = dict(mode=args.mode, unit=UNIT,',
                'request = dict(mode=args.mode, backend="cgxi_5g", attended=args.attended, unit=UNIT,')


def worker(text):
    text = section(text, '    parser = argparse.ArgumentParser(', '    os.umask(0o077)', '''
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("mode", choices=("check", "move"))
    parser.add_argument("--attended", action="store_true")
    args = parser.parse_args()
    request = json.loads((job / "request.json").read_text())
    if (request.get("backend") != "cgxi_5g" or request.get("mode") != args.mode
            or request.get("attended") is not args.attended or args.attended != (args.mode == "move")):
        parser.error("C6 5G session mode or attendance mismatch")
    for name in ("pair.pem", "ca.pem"):
        if not (SRC / name).is_file():
            raise FileNotFoundError(SRC / name)
''')
    text = edit(text, '"rgb_act.py", "replay.py", "status.py", "grip_review.py"):',
                '"client.py", "wire.py", "status.py", "grip_review.py"):')
    text = edit(text, '    ipc.mkdir()', '''    ipc.mkdir()
    shutil.copy2(SRC / "network_policy.py", job / "rgb_act.py")''')
    text = edit(text, 'recorder = SRC.parent / "real_collect/visual_trial"', 'recorder = SRC')
    text = section(text, '    if args.mode == "offline":', '        env = dict(os.environ,', '    try:\n')
    text = edit(text, 'env = dict(os.environ, LOCAL_ACT_OUT=',
                'env = dict(os.environ, CGXI_TLS_DIR=str(SRC), LOCAL_ACT_OUT=')
    text = section(text, '        if args.mode == "replay":', '        services["eyes"] =')
    text = section(text, '        if args.mode == "observe":', '        def seal(')
    # Preserve the original error code if a child fails during setup.
    text = edit(text, 'subprocess.CalledProcessError(code, argv)',
                'subprocess.CalledProcessError(code, proc.args)')
    # The original move seal covers all .py files in this job, including the
    # policy adapter, client and wire modules. TLS material stays outside it.
    for guard in ('*job.glob("*.py")', 'seal("verified", files)', 'seal("launch.verified",',
                  'm["writes_enabled"] is False', 'wait_for(check/"passed.json")',
                  'controller = start(args.mode', 'arm("status")'):
        if guard not in text:
            raise ValueError(f"Missing ACT guard: {guard}")
    return text


def build(dst):
    if dst.parts[-3:] != ("calibration", "c6_ros2", "act_5g"):
        raise ValueError("Expected CGxi/calibration/c6_ros2/act_5g")
    src = dst.parent / "act_trial"
    recorder = dst.parent / "real_collect/visual_trial"
    files = {name: (src / name).read_bytes() for name in COPY}
    shell=files["arm.sh"].decode()
    if shell.count("\nexec bwrap ")!=1 or not shell.splitlines()[-1].startswith("exec bwrap "):
        raise RuntimeError("unexpected arm launcher")
    files["arm.sh"]=(shell.rsplit("\nexec bwrap ",1)[0]+"\n"+(dst/"isolate.sh").read_text()).encode()
    for name in ("sigrec.py", "signal_info.c"):
        files[name] = (recorder / name).read_bytes()
    for name, change in (("worker.py", worker), ("run.py", launcher)):
        files[name] = change((src / name).read_text(encoding="utf-8")).encode()
    for name, data in files.items():
        if name.endswith(".py"):
            compile(data, name, "exec")
    for name in NETWORK:
        compile((dst / name).read_bytes(), name, "exec")
    return files


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    dst = Path(__file__).resolve().parent
    files = build(dst)
    os.umask(0o077)
    with TemporaryDirectory(dir=dst) as tmp:
        for name, data in files.items():
            path = Path(tmp) / name
            path.write_bytes(data)
            if name.endswith(".sh"):
                path.chmod(0o700)
        # Install the launcher last. Do not replace existing replay, networking,
        # run archives or keys from deployment.
        for name, data in files.items():
            (Path(tmp) / name).replace(dst / name)
            print(hashlib.sha256(data).hexdigest(), name)


if __name__ == "__main__":
    main()
