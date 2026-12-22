"""Validate the installed runtime, without constructing models or running a policy."""
import importlib
import importlib.metadata
import json
from pathlib import Path

import torch
from torchcodec.decoders import VideoDecoder
from gr00t.policy.gr00t_policy import Gr00tPolicy

root = Path(__file__).resolve().parent
for package in ("torch", "torchvision", "torchcodec", "flash_attn", "transformers", "deepspeed", "tensorrt", "gr00t"):
    mod = importlib.import_module(package)
    print(package, getattr(mod, "__version__", None) or importlib.metadata.version(package))
print("CUDA runtime", torch.version.cuda, "visible GPUs", torch.cuda.device_count())
assert torch.version.cuda == "12.8"
video = next((root / "Isaac-GR00T/demo_data/droid_sample/videos").rglob("*.mp4"))
frame = VideoDecoder(str(video), device="cpu", num_ffmpeg_threads=1)[0]
print("TorchCodec RGB frame", tuple(frame.shape))
assert frame.ndim == 3 and frame.shape[0] == 3
print("Policy class", Gr00tPolicy.__name__)
from deepspeed.ops.op_builder.builder import installed_cuda_version

assert installed_cuda_version() == (12, 8)
print("CUDA compiler", installed_cuda_version())
if torch.cuda.is_available():
    print("Detected", torch.cuda.get_device_name(0))
