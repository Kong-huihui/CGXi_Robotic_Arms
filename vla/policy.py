"""A small, non-pretrained, one-second action-chunk policy for this bench."""
import cv2
import numpy as np
import torch
from torch import nn

HORIZON = 20
LAGS = (0, 3, 10, 20)
ARM = [0, 1, 2, 3, 4, 5, 7, 8, 9, 10, 11, 12]
JAW = [6, 13]
CHANNELS = [f"{side}_{key}" for side in ("left", "right")
            for key in [*(f"J{i}_deg" for i in range(1, 7)), "gap_mm"]]


def shrink(rgb):
    """Area resize, RGB order retained. Accepts one or several three-view frames."""
    x = np.asarray(rgb, dtype=np.uint8)
    assert x.shape[-4:] == (3, 160, 256, 3)
    y = np.empty((x.size//(160*256*3), 64, 96, 3), dtype=np.uint8)
    for i, image in enumerate(x.reshape(-1, 160, 256, 3)):
        cv2.resize(image, (96, 64), dst=y[i], interpolation=cv2.INTER_AREA)
    return y.reshape(*x.shape[:-3], 64, 96, 3)


def text_counts(text, vocab):
    # A fixed Chinese prompt. No claim of distinguishing novel instructions.
    if set(text)-set(vocab):
        raise ValueError("Unknown characters. Choose a recorded instruction.")
    return np.array([text.count(c) for c in vocab], dtype=np.float32)


def history(states):
    """[N,T,14] -> [N,T,56]. No previous episode leaks into the lagged observations."""
    t = torch.arange(states.size(1), device=states.device)
    return torch.cat([states] + [states - states[:, (t-lag).clamp_min(0)] for lag in LAGS[1:]], -1)


class TinyVLA(nn.Module):
    def __init__(self, vocab):
        super().__init__()
        self.vocab = vocab
        self.register_buffer("state_mean", torch.zeros(56))
        self.register_buffer("state_std", torch.ones(56))
        self.register_buffer("scale", torch.ones(HORIZON, 14))
        layers = []
        for a,b,k in [(3,16,5),(16,32,3),(32,48,3),(48,48,3)]:
            layers.extend([nn.Conv2d(a,b,k,stride=2,padding=k//2,bias=False),
                           nn.BatchNorm2d(b), nn.SiLU()])
        self.camera = nn.Sequential(*layers, nn.Conv2d(48,8,1), nn.Flatten())
        self.visual = nn.Sequential(nn.Linear(3*8*4*6,128), nn.LayerNorm(128), nn.SiLU())
        self.text = nn.Sequential(nn.Linear(len(vocab),32,bias=False), nn.LayerNorm(32), nn.SiLU())
        self.proprio = nn.Sequential(nn.Linear(56,96), nn.LayerNorm(96), nn.SiLU())
        self.head = nn.Sequential(nn.Linear(256,256), nn.SiLU(), nn.Linear(256,256),
                                  nn.SiLU(), nn.Linear(256,HORIZON*14))

    @torch.no_grad()
    def fit_normalization(self, states, deltas, mask):
        self.state_mean.copy_(states.mean(0))
        self.state_std.copy_(states.std(0).clamp_min(.3))
        rms = ((deltas.square()*mask).sum(0)/mask.sum(0)).sqrt()
        # Keep the rare jaw movements relevant without amplifying nearly fixed joints.
        floor = torch.full_like(rms, .25)
        floor[:,JAW] = 1.
        self.scale.copy_(rms.maximum(floor))

    def forward(self, rgb, counts, state):
        b = rgb.shape[0]
        frames = rgb.reshape(-1,64,96,3).permute(0,3,1,2).float()/127.5-1.
        visual = self.visual(self.camera(frames).reshape(b,-1))
        words = self.text(counts)
        joints = self.proprio((state-self.state_mean)/self.state_std)
        x = torch.cat((visual,words,joints),dim=-1)
        return self.head(x).reshape(b,HORIZON,14)

    @torch.no_grad()
    def predict(self, rgb, instruction, state_history):
        """Return 20 absolute joint/width targets. History ends with the current measurement."""
        device = self.scale.device
        s = torch.as_tensor(state_history, device=device, dtype=torch.float32).reshape(1,-1,14)
        text = torch.as_tensor(text_counts(instruction,self.vocab), device=device)[None]
        images = torch.as_tensor(shrink(rgb),device=device)[None]
        pred = self(images, text, history(s)[:,-1])
        return (pred[0]*self.scale+s[0,-1]).cpu().numpy()


def load_policy(path, device="cpu"):
    payload = torch.load(path, weights_only=True, map_location=device)
    model = TinyVLA(payload["vocab"]).to(device)
    model.load_state_dict(payload["weights"])
    return model.eval()
