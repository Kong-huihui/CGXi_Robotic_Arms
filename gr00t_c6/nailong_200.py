"""Resume the 100-scene GR00T run with 190 train episodes and ten held out."""
import json
import math
import os
import runpy
import traceback
from pathlib import Path

import torch
from transformers import TrainerCallback
from transformers.trainer_utils import get_last_checkpoint
import gr00t.experiment.experiment as experiment

START = 16077
WINDOWS = 190 * (1444 - 16 + 1)
BATCH = 16 * 2
WARMUP = 500
PEAK = 1.5e-5
# Keep the optimizer's original base rate. LambdaLR scales it to the new curve.
BASE = 1e-4
SAVES = {START + math.ceil(k * WINDOWS / (2 * BATCH)): k / 2 for k in range(1, 9)}
END = max(SAVES)


def rate(step):
    offset = max(0, step - START)
    if offset <= WARMUP:
        return PEAK * offset / WARMUP
    t = min(1.0, (offset - WARMUP) / (END - START - WARMUP))
    return PEAK * 0.5 * (1 + math.cos(math.pi * t))


def scale(step):
    return rate(step) / BASE


class Milestones(TrainerCallback):
    def on_train_begin(self, args, state, control, optimizer, lr_scheduler, **kwargs):
        s = state.global_step
        if (args.train_batch_size * args.gradient_accumulation_steps * args.world_size != BATCH
                or state.max_steps != END or args.save_total_limit != len(SAVES)
                or args.save_only_model or s not in (START, *SAVES)):
            raise ValueError("Inconsistent training configuration")
        if not optimizer.state or lr_scheduler.state_dict()['last_epoch'] != s:
            raise ValueError("Optimizer or scheduler state not restored")
        for group in optimizer.param_groups:
            if not math.isclose(group["lr"], rate(s), rel_tol=1e-7, abs_tol=1e-12):
                raise ValueError(f"Restored lr {group['lr']} differs from scheduled {rate(s)}")
        state.save_steps = 0
        plan = {
            "windows_per_epoch": WINDOWS, "samples_per_update": BATCH,
            "train_episodes": 190, "validation_episodes": 10,
            "parent": os.environ["C6_PARENT"], "start_step": START,
            "warmup_steps": WARMUP, "cosine_start": START + WARMUP,
            "start_lr": 0.0, "peak_lr": PEAK, "end_lr": 0.0,
            "checkpoints": [{"epoch": epoch, "step": step, "lr": rate(step),
                            "path": f"checkpoint-{step}"} for step, epoch in SAVES.items()],
        }
        dest = Path(args.output_dir) / "experiment_cfg" / "half_epochs.json"
        dest.write_text(json.dumps(plan, indent=2) + "\n")
        print(f"C6_RESUME step={s} optimizer_states={len(optimizer.state)} "
              f"windows={WINDOWS} peak={PEAK} final={END} checkpoints={list(SAVES)}", flush=True)

    def on_log(self, args, state, control, logs=None, **kwargs):
        if not state.is_world_process_zero or "loss" not in (logs or {}):
            return
        recent = [x for x in state.log_history if x.get('step', 0) > START and 'loss' in x]
        if not recent:
            return
        try:
            from nailong_200_curves import update
            update(Path(args.output_dir), recent, SAVES, rate, START, WARMUP)
        except Exception:
            traceback.print_exc()

    def on_step_end(self, args, state, control, optimizer, **kwargs):
        s = state.global_step
        control.should_save = s in SAVES
        if s in (START + 1, START + 10, START + WARMUP, END) or s in SAVES:
            for group in optimizer.param_groups:
                if not math.isclose(group["lr"], rate(s), rel_tol=1e-7, abs_tol=1e-12):
                    raise ValueError(f"Step {s} learning rate mismatch")
            print(f"C6_STEP step={s} lr={optimizer.param_groups[0]['lr']:.12g}", flush=True)
        if s in (START + 10, END) or s in SAVES:
            control.should_log = True
        return control

    def on_save(self, args, state, control, **kwargs):
        path = Path(args.output_dir) / f"checkpoint-{state.global_step}"
        required = ("optimizer.pt", "scheduler.pt", "trainer_state.json", "rng_state.pth",
                    "processor_config.json", "statistics.json", "experiment_cfg/half_epochs.json")
        if not all((path / f).is_file() for f in required) or not list(path.glob("*.safetensors")):
            raise RuntimeError(f"Incomplete checkpoint {path}")
        print(f"C6_SAVED epoch={SAVES[state.global_step]} step={state.global_step}", flush=True)


class ExpandedTrainer(experiment.Gr00tTrainer):
    def train(self, resume_from_checkpoint=None, **kwargs):
        if resume_from_checkpoint is not True:
            raise ValueError("--resume-from-checkpoint required")
        latest = get_last_checkpoint(self.args.output_dir)
        source = Path(latest or os.environ["C6_PARENT"])
        step = json.loads((source / "trainer_state.json").read_text())["global_step"]
        if (not latest and step != START) or (latest and step not in SAVES):
            raise ValueError("Wrong parent or resume checkpoint")
        state = torch.load(source / "scheduler.pt", map_location="cpu", weights_only=True)
        if (state["last_epoch"] != step or set(state["base_lrs"]) != {BASE}
                or not all(math.isclose(v, rate(step), abs_tol=1e-12) for v in state["_last_lr"])):
            raise ValueError("Incompatible checkpoint schedule")
        if sum(sum(ds.shard_lengths) for ds in self.train_dataset.datasets) != WINDOWS:
            raise ValueError("Unexpected number of training windows")
        self.add_callback(Milestones())
        print(f"C6_SOURCE {source}", flush=True)
        return super().train(resume_from_checkpoint=str(source), **kwargs)

    def create_scheduler(self, num_training_steps, optimizer=None):
        if self.lr_scheduler is None:
            self.lr_scheduler = torch.optim.lr_scheduler.LambdaLR(
                self.optimizer if optimizer is None else optimizer, scale
            )
            self._created_lr_scheduler = True
        return self.lr_scheduler


if __name__ == "__main__":
    experiment.Gr00tTrainer = ExpandedTrainer
    runpy.run_module("gr00t.experiment.launch_finetune", run_name="__main__")
