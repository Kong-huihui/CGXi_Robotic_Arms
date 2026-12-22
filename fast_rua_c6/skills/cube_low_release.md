# C6 vertical cube pickup and low release

**抓取到松爪保持 pitch=90°、roll=0°，按方块边缘调整 yaw。** 每个方块都这样抓。先在高处对准，再竖直下探。松爪后竖直退开。

**“放进盒子”默认就是放到盒内中央。** 以方块中心对准盒口内沿的中心。下降后先保持夹持，用双视角复核，尽可能居中后再松爪。明确指定的位置优先。堆叠时底块居中，上块对准底块实际顶面中心。

Follow the requested colors and order. Check both views and the current grip first. Leave each released cube where it lands.

## Observe before each pickup

- Check both current 848 × 480 views, `over_shoulder` and `wrist`. Use `robot.measure("yellow cube")` or `robot.measure("blue cube")` with both views. Check `.found`, `.top_xy`, `.grip_yaw` and the reported measurement source. The tabletop tracker's height assumption applies only to free cubes on the table.
- While empty-handed, measure the destination in metres. For a clear table patch use 0.800. For an empty tray use `target = robot.measure("shallow gray tray")`. Check the center between both pairs of opposite inner edges. A good floor reading can come from a partial view. If the outline covers only part of the opening, move the empty hand for a clear view at travel height and remeasure before pickup.
- Save `target_xy = target.center[:2]` from the full opening and `support_z = target.support_z` from the exposed floor. The floor is also available as `target.floor_z`. The tray's `.top` is the higher rim.
- For a single camera use `robot.measure("gray box", cams=["over_shoulder"])`. To disambiguate, call `masks = robot.find("over_shoulder", "gray box")` with the camera first. Inspect the outlines with `robot.look(masks)` and measure the mask on the worktable. If the floor is unresolved, get a clearer view. After a tool error correct the call before retrying.
- For stacking, withdraw from the first cube and measure its actual top face before fetching the next cube. Save `target.top_xy` and `target.support_z`. Cross-check against the tray floor plus 0.080 m for a level base. Aim for the actual base even if it landed off-center. A later view with the hand in the way can hide that face.
- Set `source_z` to the surface under the moving cube at pickup, usually 0.800. Reset both heights for each cube. If a height is missing or inconsistent, get a clear view before pickup. If already holding, identify the object and check `robot.state().pick_at`. If that reference is missing, report it. The current pose alone cannot reconstruct the pickup height.

## Grasp and transfer

Keep `pitch=90, roll=0` through pickup, lift, transfer, descent and opening. Use the moving cube's `grip_yaw` to line up the finger pads with opposite faces. Preview the grasp and release poses with `robot.goto(..., dry_run=True)` at that yaw. Each preview starts at the current pose and opening. If needed, preview the equivalent face pair 90° away at both ends. If neither vertical grasp works, report the unreachable pose before pickup.

Preview the fingertip midpoint above the tray. For a level 80 mm cube gripped near its middle, estimate `preview_z = support_z + 0.040 + 0.003` in metres for a first reach check. The real release uses the measured closed grasp below. A failed preview at a different height or yaw does not establish that the intended pose is unreachable.

With an empty hand at clearance, preset `robot.gripper(0.70)` for each pickup. Hover above the cube and remeasure. Take `pick_xy = cube.top_xy` and `pick_yaw = cube.grip_yaw` from the same clear observation, preserving the chosen face pair. If either changed, finish the correction at the current travel height with `robot.goto((*pick_xy, robot.state().at[2]), pitch=90, yaw=pick_yaw, roll=0)`. Then descend in a separate Z-only move to grip near mid-height. Call `grip = robot.gripper("close")` and check `grip.holding`. An empty grasp calls for vertical withdrawal and a fresh observation. A successful grasp records the closed fingertip position in `pick_at`.

Check both views after a short lift for tilt or slip. Lift clear before lateral travel. Keep the pickup yaw for tray placement. If stacking requires a turn, align the cube edges at travel height. Above the destination, refresh XY with `current = robot.measure(target)` while keeping the saved height. Use `current.align_xy` for a fully visible target. If the held cube hides the unchanged target and only a strip remains visible, use `current.saved_align_xy` from the clear view. These already include the grasp offset. Center the held cube at travel height, then descend vertically.

## Low release for either layer

Use the lowest reliable release height with a small positive gap under the cube. Aim for 3 mm (0.003 m) when the estimates agree. Use the actual closed fingertip height relative to the pickup surface. This already includes the cube's height below the fingers. Count each layer once. If the lift fit shows a lower corner, include its extra distance. A tilted or slipping cube needs a new visual assessment at clearance.

For a level cube choose an absolute `transit_z` above the released cube top and tray rim. Descend vertically and end this cell with the gripper still closed. Inspect the new images before deciding to open.

```python
s = robot.state()
gap = 0.003  # Reference gap in metres for either layer
below = max(s.pick_at[2] - source_z, s.corner_below_m or 0.0)
release_z = support_z + below + gap
placement = robot.goto(by=(0, 0, release_z - s.at[2]))
print(placement)
robot.look("all")
```

### Center before opening

For a tray, compare left/right and front/back gaps between the held cube and inner walls in the new views. Move toward the wider gap until opposing gaps are as even as possible. For stacking, compare the cube edges with the base. Use world XY in metres. Recheck `current = robot.measure(target)` if needed. Choose `align_xy = current.align_xy` for a clear target or `align_xy = current.saved_align_xy` for an unchanged target hidden by the cube. A visible strip of rim alone cannot locate the center.

If already centered, skip the correction. For a visible offset, correct XY while holding, keeping orientation and height fixed when the cube and fingers have clearance. If the floor or rim is in the way, lift clear first, correct XY and descend vertically again. Check the new views before opening.

```python
if placement.ok:
    placement = robot.goto((*align_xy, robot.state().at[2]))
    print(placement)
    robot.look("all")
```

Once at the low release height and as centered as the observations allow, open and withdraw in a separate cell.

```python
if placement.ok:
    opened = robot.gripper(0.70)
    print(opened)
    if not opened.holding:
        print(robot.goto(by=(0, 0, transit_z - robot.state().at[2])))
robot.look("all")
```

Open at that low point without pressing farther down. The linkage raises the fingertips as they open. Withdraw from the measured post-open position. Fully open at clearance if requested. Compare opposite gaps around the released cube in both views. Report any offset or an uncertain center when occluded. Leave the cube untouched. Continue with the next requested cube or call `finish` after the final retreat.
