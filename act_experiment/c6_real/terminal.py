"""Auxiliary time-to-end head on frozen two-camera ACT decoder features."""
from pathlib import Path
import hashlib

import torch
from torch import nn
from safetensors.torch import load_file

MODEL_HASH = "4ef0468351e3a3943623c219baa9ebc1751fa26d9b388302889665b0a1d30af3"
HORIZON = 40
CAP = 64


class EndHead(nn.Module):
    """Predict remaining demonstration ticks, censored at CAP, including this tick."""
    def __init__(self):
        super().__init__()
        self.net = nn.Sequential(nn.Linear(256 * 3, 64), nn.SiLU(), nn.Linear(64, 1))

    def forward(self, features):
        return self.net(features).squeeze(-1) * CAP

    @classmethod
    def load(cls, path, device):
        model = cls()
        model.load_state_dict(load_file(str(path), device="cpu"), strict=True)
        return model.to(device).eval().requires_grad_(False)


def check_weights(directory):
    if hashlib.sha256((Path(directory) / "model.safetensors").read_bytes()).hexdigest() != MODEL_HASH:
        raise ValueError("Expected the C6 epoch-109 checkpoint")


@torch.no_grad()
def predict(policy, inputs):
    # Read decoder tokens at three horizons. No phase, clock or gripper status.
    features = []
    def capture(module, args):
        x, = args
        if x.shape[1:] != (HORIZON, 256):
            raise ValueError("ACT decoder shape")
        features.append(x[:, (0, 19, 39)].flatten(1))
    handle = policy.model.action_head.register_forward_pre_hook(capture)
    try:
        actions = policy.predict_action_chunk(inputs)
    finally:
        handle.remove()
    hidden, = features
    return actions, hidden
