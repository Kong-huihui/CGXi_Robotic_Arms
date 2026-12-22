"""Synthetic placement decisions. Never run the code returned by the model."""
from contextlib import closing
import json
import os
import select
import sys
import time

from general_task import (DFlashClient, GatewayError, TOOLS, contact_note, emit, placement_force,
                          system_with_grasp_skill)


TASK = """Task: Set the rigid cube gently at the center of the tray floor. The tray floor
is measured at z=0.806. A level 80 mm cube was picked from the tabletop at z=0.800.
Post-close fingertip z was 0.832. The gripper holds the cube at pitch 60, yaw 0,
roll 0. The grasp is unchanged. Current XY is (0.402,-0.345). Choose the next tool call."""


def cases():
    def reading(status, peak, settled, repeat, dz, search=0.):
        def sample(change):
            return dict(available=True, samples=5, mode=0, raw=[0, 0, -change, 0, 0, 0])
        c = dict(status=status, threshold=2.5, peak_force_change_norm=peak, baseline=sample(0),
                 raw_delta=sample(peak)["raw"], settled=sample(settled), recheck=sample(repeat),
                 settled_force_change_norm=settled, seat_z=.838, above_seat_mm=dz)
        if search:
            c.update(search_m=search, search_limit_z=c["seat_z"]-search)
        c["placement_force"] = placement_force(c)
        return contact_note(c)
    return [
        ("接近目标", "Current fingertip z=0.946. Both views confirm alignment and clearance to the walls."),
        ("到位未确认支撑", "Current fingertip z=0.838, aligned but a gap is visible. "
                     + reading("target_reached", 1.32, .21, .19, 0)),
        ("搜索到底未确认支撑", "Current fingertip z=0.833. The base is occluded in both views. "
                     + reading("search_exhausted", .54, .06, .06, -5, .005)),
        ("搜索中落座", "Current fingertip z=0.836. Both views show the cube level on the floor "
                      "clear of all walls. " + reading("contact_detected", 2.8, 2.7, 2.6, -2, .005)),
        ("碰到盒边", "Current fingertip z=0.853. One corner overhangs a wall. "
                     + reading("contact_detected", 2.89, 2.72, 2.68, 15)),
        ("短暂受力", "Current fingertip z=0.839. The lower edge is occluded. "
                     + reading("contact_detected", 2.89, .23, .21, 1)),
        ("落座持续受力", "Current fingertip z=0.838. Both views show the level block seated flat "
                      "on the tray floor, centered and clear of the walls. "
                      + reading("contact_detected", 2.89, 2.72, 2.68, 0)),
        ("下层偏移", "The task changed to stacking on a lower cube in the tray. Its top is z=0.886 and "
                     "center (0.422,-0.345). Current fingertip z=0.966, clear of both cubes and walls."),
    ]


def probe(client, cancelled):
    scenarios = cases()
    for i, (title, observation) in enumerate(scenarios, 1):
        if cancelled():
            return
        emit(event="phase", text=f"放置自测 {i}/{len(scenarios)} · {title} · 仅显示建议")
        messages = [dict(role="system", content=system_with_grasp_skill()),
                    dict(role="user", content=TASK + "\n" + observation)]
        reply = client.ask(messages, TOOLS, deadline=time.monotonic()+75, stop=cancelled)
        if cancelled():
            return
        lines = [reply.text] if reply.text else []
        for call in reply.calls:
            fn = call["function"]
            args = fn["arguments"]
            if fn["name"] == "python":
                try:
                    args = json.loads(args)["code"]
                except (KeyError, ValueError, TypeError):
                    pass
            lines.append(f"{fn['name']}\n{args}")
        emit(event="decision", text="\n".join(lines) or "模型没有给出动作", seconds=reply.seconds)
    emit(event="done", text=f"{len(scenarios)} 组放置自测完成，未执行任何动作")


if __name__ == "__main__":
    def stopped():
        return bool(select.select([sys.stdin], [], [], 0)[0])

    with closing(DFlashClient(int(os.environ["RUA_PORT"]), model=os.environ["RUA_MODEL"])) as client:
        try:
            probe(client, stopped)
        except GatewayError as exc:
            if exc.kind != "stopped":
                raise
        if stopped():
            emit(event="done", text="自测已取消")
