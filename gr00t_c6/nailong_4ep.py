"""Continue the C6 pilot at update 500. Run with the stock GR00T CLI options."""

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


WINDOWS = 90 * (1444 - 16 + 1)
BATCH = 16 * 2
START = 500
# Round cumulative sample counts up to the next completed optimizer update.
SAVES = {math.ceil(k * WINDOWS / (2 * BATCH)): k / 2 for k in range(1, 9)}
END = max(SAVES)


def cosine(step):
    progress = min(1.0, max(0.0, (step - START) / (END - START)))
    return 0.5 * (1.0 + math.cos(math.pi * progress))


class HalfEpoch(TrainerCallback):
    def __init__(self, start_lr):
        self.start_lr = start_lr

    def on_train_begin(self, args, state, control, optimizer, **kwargs):
        if (args.train_batch_size * args.gradient_accumulation_steps * args.world_size != BATCH
                or state.max_steps != END or args.save_total_limit != len(SAVES)
                or args.save_only_model or state.global_step not in (START, *SAVES)):
            raise ValueError("Unexpected training or checkpoint configuration")
        expected = self.start_lr * cosine(state.global_step)
        for group in optimizer.param_groups:
            if not math.isclose(group["lr"], expected, rel_tol=1e-7, abs_tol=1e-12):
                raise ValueError(f"Restored lr {group['lr']} differs from expected {expected}")
        # Trainer reloads the pilot's 500-step interval from trainer_state.json.
        # The milestones below replace periodic saving, including after resumption.
        state.save_steps = 0
        plan = {
            "windows_per_epoch": WINDOWS, "samples_per_update": BATCH,
            "cosine_start": START, "start_lr": self.start_lr, "end_lr": 0.0,
            "checkpoints": [
                {"epoch": epoch, "step": s, "lr": self.start_lr * cosine(s),
                 "path": f"checkpoint-{s}"} for s, epoch in SAVES.items()
            ],
        }
        path = Path(args.output_dir) / "experiment_cfg" / "half_epochs.json"
        path.write_text(json.dumps(plan, indent=2) + "\n")
        print(f"RESUMED step={state.global_step} lr={expected:.12g} cosine_end={END} saves={list(SAVES)}", flush=True)
        self.on_log(args, state, control, logs={"loss": None})

    def on_log(self, args, state, control, logs=None, **kwargs):
        if not state.is_world_process_zero or "loss" not in (logs or {}):
            return
        try:
            from nailong_curves import update
            update(Path(args.output_dir), state.log_history, SAVES, self.start_lr, START)
        except Exception:
            # Plot failures must never interrupt training or checkpoint saving.
            traceback.print_exc()

    def on_step_end(self, args, state, control, **kwargs):
        control.should_save = state.global_step in SAVES
        if state.global_step == END:
            control.should_log = True
        return control

    def on_save(self, args, state, control, **kwargs):
        path = Path(args.output_dir) / f"checkpoint-{state.global_step}"
        required = ("optimizer.pt", "scheduler.pt", "trainer_state.json", "rng_state.pth",
                    "processor_config.json", "experiment_cfg/half_epochs.json")
        if not all((path / item).is_file() for item in required) or not list(path.glob("*.safetensors")):
            raise RuntimeError(f"Incomplete training checkpoint {path}")
        print(f"CHECKPOINT epoch={SAVES[state.global_step]} step={state.global_step} path={path}", flush=True)


class C6Trainer(experiment.Gr00tTrainer):
    def train(self, resume_from_checkpoint=None, **kwargs):
        if resume_from_checkpoint is not True:
            raise ValueError("This run requires --resume-from-checkpoint")
        source = Path(get_last_checkpoint(self.args.output_dir) or os.environ["C6_PILOT_CHECKPOINT"])
        step = json.loads((source / "trainer_state.json").read_text())["global_step"]
        if step == START:
            saved = torch.load(source / "scheduler.pt", map_location="cpu", weights_only=True)
            if saved["last_epoch"] != START or len(set(saved["_last_lr"])) != 1:
                raise ValueError("Unexpected pilot scheduler state")
            self.start_lr = saved["_last_lr"][0]
        else:
            self.start_lr = json.loads((source / "experiment_cfg/half_epochs.json").read_text())["start_lr"]
        if sum(sum(ds.shard_lengths) for ds in self.train_dataset.datasets) != WINDOWS:
            raise ValueError("Training dataset size changed")
        self.add_callback(HalfEpoch(self.start_lr))
        return super().train(resume_from_checkpoint=str(source), **kwargs)

    def create_scheduler(self, num_training_steps, optimizer=None):
        if self.lr_scheduler is None:
            # PyTorch restores last_epoch and the original base_lrs. The new
            # LambdaLR function continues from the checkpoint's actual rate.
            def scale(step):
                return self.start_lr * cosine(step) / self.args.learning_rate

            self.lr_scheduler = torch.optim.lr_scheduler.LambdaLR(
                self.optimizer if optimizer is None else optimizer, scale
            )
            self._created_lr_scheduler = True
        return self.lr_scheduler


if __name__ == "__main__":
    # Substitute the trainer for this process only, keeping the installed CLI.
    experiment.Gr00tTrainer = C6Trainer
    runpy.run_module("gr00t.experiment.launch_finetune", run_name="__main__")
