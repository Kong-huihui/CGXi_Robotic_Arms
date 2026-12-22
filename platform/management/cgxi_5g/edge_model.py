"""C6 ACT epoch 109 and its end head. One ordered stream per instance.

The caller owns request ordering and resets the stream between trials.
Inputs are already resized RGB images, six joint angles (deg), and gap (mm).
No camera, controller, robot SDK, network service or remote model download.
"""

import hashlib
import os
import time
from pathlib import Path

import numpy as np
import torch
from lerobot.configs.policies import PreTrainedConfig
from lerobot.policies.act.modeling_act import ACTPolicy
from safetensors.torch import load_file
from torch import nn


MODEL_SHA256 = "4ef0468351e3a3943623c219baa9ebc1751fa26d9b388302889665b0a1d30af3"
CONFIG_SHA256 = "2066b396767dba6d85a325c1a6fdc3d11405ff068050813b6630f379c496cdd5"
HEAD_SHA256 = "7277e328daa5b15a5ee77703e40757643f0a0b2b0c903c0ac527956d52ae224d"
CAMERAS = ("observation.images.beam", "observation.images.right_wrist")


def _verify(path, expected):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    if digest.hexdigest() != expected:
        raise ValueError(f"Unexpected C6 epoch-109 file: {path.name}")


class _EndHead(nn.Module):
    """Same architecture and target scaling as act_experiment/c6_real/terminal.py."""

    def __init__(self):
        super().__init__()
        self.net = nn.Sequential(nn.Linear(256 * 3, 64), nn.SiLU(), nn.Linear(64, 1))

    def forward(self, features):
        return self.net(features).squeeze(-1) * 64


class EdgeModel:
    def __init__(self, model_dir: str, head_path: str, device="cuda"):
        directory = Path(model_dir).resolve()
        head = Path(head_path).resolve()
        _verify(directory / "config.json", CONFIG_SHA256)
        _verify(directory / "model.safetensors", MODEL_SHA256)
        _verify(head, HEAD_SHA256)
        self.device = torch.device(device)
        cfg = PreTrainedConfig.from_pretrained(directory, local_files_only=True)
        if (tuple(cfg.image_features) != CAMERAS
                or (cfg.chunk_size, cfg.n_action_steps, cfg.temporal_ensemble_coeff) != (40, 1, 0.01)):
            raise ValueError("Wrong C6 image order or temporal ensemble settings")
        cfg.device = str(self.device)
        self.policy = ACTPolicy.from_pretrained(
            directory, config=cfg, strict=True, local_files_only=True
        ).eval().requires_grad_(False)
        self.head = _EndHead()
        self.head.load_state_dict(load_file(str(head), device="cpu"), strict=True)
        self.head.to(self.device).eval().requires_grad_(False)
        self._graph = None
        # Warm up the exact input and output path without retaining a dummy step.
        rgb = np.zeros((144, 256, 3), dtype=np.uint8)
        self.predict([0.0] * 7, rgb, rgb)
        self.reset()
        if os.environ.get("CGXI_CUDA_GRAPH") == "1":
            if self.device.type != "cuda":
                raise ValueError("CGXI_CUDA_GRAPH requires CUDA")
            with torch.cuda.device(self.device):
                self._enable_graph()

    def reset(self):
        self.policy.reset()

    def _graph_forward(self):
        # The epoch-109 config is pinned. LeRobot's MEAN_STD implementation
        # checks the same frozen tensors via GPU-to-host asserts each call.
        # Check them once before capture and reproduce the exact FP32 math.
        def normalize(key, value):
            stats = getattr(self.policy.normalize_inputs, "buffer_" + key.replace(".", "_"))
            return (value - stats["mean"]) / (stats["std"] + 1e-8)

        inputs = {
            "observation.state": normalize("observation.state", self._state),
            "observation.images": [
                normalize(key, image.permute(2, 0, 1).unsqueeze(0).float().div_(255.0))
                for key, image in zip(CAMERAS, self._rgb.unbind())
            ],
        }
        features = []

        def capture(_module, args):
            hidden, = args
            # Avoid constructing a host index tensor inside CUDA capture.
            features.append(torch.cat([hidden[:, i] for i in (0, 19, 39)], dim=1))

        handle = self.policy.model.action_head.register_forward_pre_hook(capture)
        try:
            # LeRobot creates an unqualified zero latent then transfers it
            # to the batch device. Allocate it on that device to begin with.
            with torch.device(self.device):
                normalized = self.policy.model(inputs)[0]
        finally:
            handle.remove()
        hidden, = features
        stats = self.policy.unnormalize_outputs.buffer_action
        return normalized * stats["std"] + stats["mean"], self.head(hidden)

    @torch.inference_mode()
    def _enable_graph(self):
        rng = np.random.default_rng(109)
        samples = [
            ([66.4 + i, 2.97, 99.45, 262.02, 24.18, 266.33, 144.9 - i],
             *rng.integers(0, 256, (2, 144, 256, 3), dtype=np.uint8))
            for i in range(3)
        ]
        expected = [self.predict(*sample) for sample in samples]
        self.reset()
        for module in (self.policy.normalize_inputs, self.policy.unnormalize_outputs):
            for value in module.state_dict().values():
                if not torch.isfinite(value).all():
                    raise ValueError("Nonfinite ACT normalization statistics")
        self._host_state = torch.empty((1, 7), dtype=torch.float32, pin_memory=True)
        self._host_rgb = torch.empty((2, 144, 256, 3), dtype=torch.uint8, pin_memory=True)
        self._state = torch.zeros_like(self._host_state, device=self.device)
        self._rgb = torch.zeros_like(self._host_rgb, device=self.device)
        stream = torch.cuda.Stream(device=self.device)
        stream.wait_stream(torch.cuda.current_stream())
        with torch.cuda.stream(stream):
            for _ in range(3):
                self._graph_forward()
        torch.cuda.current_stream().wait_stream(stream)
        graph = torch.cuda.CUDAGraph()
        with torch.cuda.graph(graph, stream=stream):
            self._windows, self._remaining = self._graph_forward()
        self._graph = graph
        for sample, reference in zip(samples, expected):
            actual = self.predict(*sample)
            for key in ("actions", "action", "remaining"):
                if actual[key] != reference[key]:
                    error = np.abs(np.asarray(actual[key]) - np.asarray(reference[key])).max()
                    raise RuntimeError(f"CUDA graph mismatch {key}, max error {error:g}")
        self.reset()
        print("CGXI_CUDA_GRAPH=1 exact FP32 equality for 3 synthetic steps", flush=True)

    def _replay(self, state, beam, wrist):
        self._host_state.numpy()[0] = state
        for dest, image in zip(self._host_rgb.numpy(), (beam, wrist)):
            if not isinstance(image, np.ndarray) or image.dtype != np.uint8 or image.shape != dest.shape:
                raise ValueError("Expected 144 x 256 x 3 uint8 RGB")
            dest[:] = image
        self._state.copy_(self._host_state, non_blocking=True)
        self._rgb.copy_(self._host_rgb, non_blocking=True)
        self._graph.replay()
        # Keep the native, stateful LeRobot ensemble outside the graph. The
        # single result transfer also fences reuse of our pinned input buffers.
        action = self.policy.temporal_ensembler.update(self._windows)
        values = torch.cat((self._windows.flatten(), action.flatten(), self._remaining)).cpu().numpy()
        if values.shape != (288,) or not np.isfinite(values).all():
            self.reset()
            raise ValueError("Invalid C6 graph prediction, discard session")
        return dict(actions=values[:280].reshape(40, 7).tolist(),
                    action=values[280:287].tolist(), remaining=values[287].item())

    def _image(self, rgb):
        if not isinstance(rgb, np.ndarray) or rgb.dtype != np.uint8 or rgb.shape != (144, 256, 3):
            raise ValueError("Expected 144 x 256 x 3 uint8 RGB")
        # The decoder may have returned a read-only view or negative channel stride.
        if not rgb.flags.writeable or not rgb.flags.c_contiguous:
            rgb = rgb.copy()
        return (torch.from_numpy(rgb).permute(2, 0, 1).unsqueeze(0)
                .to(self.device).float().div_(255.0))

    @torch.inference_mode()
    def predict(self, state, beam_rgb, wrist_rgb):
        started = time.monotonic()
        state = np.asarray(state, dtype=np.float32)
        if state.shape != (7,) or not np.isfinite(state).all():
            raise ValueError("Expected six finite joint angles and one gripper width")
        if self._graph is not None:
            result = self._replay(state, beam_rgb, wrist_rgb)
            result["latency_ms"] = (time.monotonic() - started) * 1000.0
            return result
        inputs = {
            CAMERAS[0]: self._image(beam_rgb),
            CAMERAS[1]: self._image(wrist_rgb),
            "observation.state": torch.tensor(state, device=self.device).unsqueeze(0),
        }
        features = []

        def capture(_module, args):
            hidden, = args
            if hidden.shape != (1, 40, 256):
                raise ValueError("Unexpected C6 decoder output")
            features.append(hidden[:, (0, 19, 39)].flatten(1))

        # One normalized forward pass. The end head and ACT use the same observation.
        handle = self.policy.model.action_head.register_forward_pre_hook(capture)
        try:
            windows = self.policy.predict_action_chunk(inputs)
        finally:
            handle.remove()
        hidden, = features
        action = self.policy.temporal_ensembler.update(windows)
        remaining = self.head(hidden).item()
        raw = windows[0].cpu().numpy()
        current = action[0].cpu().numpy()
        if (raw.shape != (40, 7) or current.shape != (7,)
                or not np.isfinite(raw).all() or not np.isfinite(current).all()
                or not np.isfinite(remaining)):
            self.reset()
            raise ValueError("Invalid C6 prediction, discard session")
        return dict(actions=raw.tolist(), action=current.tolist(), remaining=remaining,
                    latency_ms=(time.monotonic() - started) * 1000.0)
