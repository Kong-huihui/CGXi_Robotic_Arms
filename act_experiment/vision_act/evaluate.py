"""Run the original four-trajectory validation on the separate trained checkpoint."""
from train import act, OUT
import torch

if __name__ == "__main__":
    torch.set_float32_matmul_precision("highest")
    act.evaluate(OUT)
