# C6 vertical cube pickup and force-monitored placement

**抓取到松爪保持 pitch=90°、roll=0°，按方块边缘调整 yaw。** 抓取时按位置闭爪。放置前看双视角，确认居中、竖直且夹指不会碰壁。最后只调用一次 `robot.place_block(source_z, support_z)`。

**“放进盒子”默认就是放到盒内中央。** 明确指定的位置优先。堆叠时底块居中，上块对准底块实际顶面中心。上下两层都用测力下放。

**工具会在预计高度附近减速，经过预计高度后继续竖直慢探，接触即停，最深到桌面或下层方块对应的指尖高度。确认承重后先分段松爪，再空爪抬离。不要另外开爪、抬起复看或重复下探。**

## Measure with the hand empty

Check both 848 × 480 views, `over_shoulder` and `wrist`, and the current grip. For observation only, report what you see without motion. Follow the requested colors and order. Reset both heights for each pickup. All distances are in metres.

- Measure the moving cube with `cube = robot.measure("yellow cube")` or `robot.measure("blue cube")`. Check `.found`, `.top_xy`, `.grip_yaw` and the views. Set `source_z` to the surface under this cube. Both cubes picked from the bare table use 0.800, including the second pickup for a stack. The grasp point 0.840 is a fingertip target only. For a pickup inside a tray use its measured floor, and for an upper cube use the measured lower cube top.
- For an empty tray use `target = robot.measure("shallow gray tray")`. Check both pairs of opposite inner edges. A partial mask can give a good floor reading and a biased center. Save `target_xy = target.center[:2]` and `support_z = target.support_z` before pickup. Use the saved field even if `floor_z` is missing. In that case the tool starts slow probing at the rim and checks for contact below it. Never use the rim as a measured floor.
- For stacking, after the first release and automatic retreat, measure the exposed base as the new target. Save `target_xy = target.top_xy` and `support_z = target.support_z`. For a matched cube seated in the tray, this already includes the 0.080 m cube height above the tray floor. Keep the raw `target.top` for observation. For a bare table destination use the requested XY and 0.800.
- Pass the saved heights unchanged. Rounding a measurement or adding the cube height again can change the contact search.

## Vertical pickup and transfer

The C6 automatically sets the empty jaw to 0.70 (about 101.4 mm) before pickup and after withdrawal. Leave it there until closing on the cube. If starting low with a wider jaw, withdraw vertically to a clear hover first. The preset takes effect there. Use the updated fingertip position for planning.

Hover and remeasure the cube. Use `pick_xy = cube.top_xy` and `pick_yaw = cube.grip_yaw` from the same clear view. Preview the pickup and placement with `robot.goto(..., dry_run=True)` at pitch 90, roll 0. Each preview starts at the current pose and opening. For a mid-height grasp use source or target surface plus 0.040 m for a rough reach check only. If needed try the equivalent face pair 90° away at both ends. Report an unreachable vertical grasp if neither works.

Correct XY and yaw at clearance with `robot.goto((*pick_xy, robot.state().at[2]), pitch=90, yaw=pick_yaw, roll=0)`. Descend vertically in a separate move to grip near mid-height. Call `grip = robot.gripper("close")`. Check `grip.holding` and the recorded post-close `pick_at`. Withdraw vertically on a miss. Lift vertically, check for slip or tilt, and clear obstacles before lateral travel. Keep the pickup yaw for a tray. Turn to match base edges at clearance for stacking.

## Center the held cube

During lateral travel keep the held cube and fingers clear of obstacles. For a tray or stack recheck XY after any yaw change. Keep the original `support_z` saved before pickup. For a bare table use the chosen XY directly.

```python
current = robot.measure(target)
print(current)
robot.look("all")
```

Use `current.align_xy` for a clear target or `current.saved_align_xy` for an unchanged target hidden by the cube. Both include the estimated grasp offset. A visible strip alone cannot locate the center. Check opposite gaps and complete all XY and yaw corrections above the destination. Skip any ordinary goto down to the release height.

## Finish each placement with one tool call

Once centered with the held cube above its support, start directly from the current height. Verify the cube is level and the fingers clear the walls in both views. Do not lift to a preset height before calling the tool. It keeps XY and angles fixed, slows near the estimated seat and probes for support. After confirming sustained load at rest it opens in stages, withdraws empty and restores the 0.70 opening. Leave the retreat height automatic.

```python
result = robot.place_block(source_z, support_z)
print(result)
robot.look("all")
```

For `placed`, verify both views. The empty retreat is complete. Leave that block untouched. Continue only remaining requested moves or call `finish` now. For any other status, report the observed state with `finish` and stay in place. No extra motion, open, or second attempt.
