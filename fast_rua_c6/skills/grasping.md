# C6 manipulation skill

Use this guidance with the user's instruction, current RGB-D observations, and measured robot state. It describes practical grasping techniques for the C6/AG-105 workcell. Start by reading robot.state(). If an object is already held, plan its transport or appropriate release before starting a new pickup.

## Camera pixels and depth

- Both `over_shoulder` and `wrist` use **848 × 480 pixels each** (width × height). In each full frame, (0, 0) is the top left. Integer x runs right from 0 to 847 and y runs down from 0 to 479.
- For `robot.to_world("wrist", (x, y))`, use pixels from the same wrist frame, preferably inside the mask returned by `robot.find("wrist", ...)`. Map cropped, resized, normalized or side-by-side display coordinates back to that camera's original frame first. Each camera has its own origin.
- At close range, wrist RGB can be clear while depth is missing across the object. If the wrist estimate conflicts with the visible support surface (e.g. a bottom below the tabletop at z = 0.800 m), use `over_shoulder` to cross-check height and wrist RGB to inspect alignment.
- Prefer `t = robot.measure("blue cube")` or `robot.measure(mask)` with the default cameras for upright blocks. When both views match, `getattr(t, "wrist_depth", None)` reports coverage, the source of the dimensions, and a sample of the estimated top surface. `t.wrist_estimates_m[y, x]` gives estimated optical depth only in missing wrist pixels on that surface. Zero means no estimate. The sample is a surface point, not a proposed grasp center. The projection assumes a level top and may disagree with the wrist sensor.
- A single camera selection such as `cams=["wrist"]` gives an independent measurement without projection. `robot.to_world("wrist", (x, y))` continues to use sensor depth. For a current, supported top pixel with an estimate, `robot.to_world("wrist", (x, y), z=t.wrist_depth["top_z"])` intersects the ray with the estimated top plane. Remeasure after motion.

## Keep rigid blocks level throughout a transfer

- Choose a pickup orientation that can also reach the desired placement pose before closing on a block. If a vertical 90° grasp becomes singular at the gray tray, choose a reachable inclined orientation (often about 60°) **at the initial pickup**, while the block rests flat, and retain that orientation while holding the object. The wrist pitch describes the tool; the block can remain level with an inclined wrist when the grasp is established on a level block.
- Do not change wrist pitch or roll during a transfer of an upright rigid block unless intentionally rotating the object and planning its resulting pose. A block gripped with pitch 90° and carried at pitch 60° tilts by about 30°. Its low corner can hit the tray floor or side before its center reaches the estimated seating position. If the intended destination is unreachable at the grasp orientation, lift clear, select a reachable staging surface, set the block down level and regrasp at an orientation compatible with the destination.
- Before descending into a tray, inspect the external and wrist views for the held object's orientation and the opening. If the block is visibly tilted or its corner overhangs the opening, reposition/regrasp above or away from the tray instead of lowering it. At the final contact approach, use the true lowest block corner and small downward movements with fresh force observations, so there is an opportunity to reassess before further descent.

## Inspect and regrasp a tilted block

1. Immediately after a successful close, lift the block a short distance above its source support and call `robot.look("all")`. End that Python cell so the next model turn can actually inspect both views before transporting the block. The gripper can report holding even when the cube is tilted or held on one corner.
2. Inspect the cube's visible faces and edges against the calibrated table plane, tray rim, or a level reference block. Estimate how far the cube's top/bottom face departs from horizontal in pitch and roll. The camera's perspective and the wrist angle alone are insufficient to determine the cube angle. If the view is ambiguous, use a different view or the RGB-D measurement. As a planning guideline, a visibly tilted cube of roughly 10–15° or more, a corner grip, or a smaller tilt that would compromise tray clearance warrants a regrasp. Yaw in the horizontal plane is a separate alignment issue.
3. If tilted, do not carry the cube into the tray. Choose a clear patch of tabletop, lift away from obstacles if necessary, and move above that patch. Lower until the cube's lowest corner is just above the surface (e.g. about 1–2 cm), then open the gripper to let the cube settle. This small controlled drop is permitted for recovery on empty tabletop; the final destination still requires supported placement. Retreat without dragging the block.
4. Observe the settled cube again with both views, remeasure its pose and select a different grasp height, center, or wrist orientation that is reachable at the final destination. Reclose, lift a little, and inspect again. If the new grasp still tilts the cube, adjust and repeat based on the new observation. Continue the requested task once the cube is level and stable.

## Select a grasp

- Identify the requested object using a short English phrase with SAM3, for example `robot.find("over_shoulder", "yellow cube")`. Select the intended instance and use `robot.measure(mask)` for its 3D center, top, size, and suggested grip yaw. Inspect the outline if the identity or dimensions are uncertain.
- A square cube can be rotated in the horizontal plane even though its length and width are equal. Align the gripper closing axis with the normal to an opposing pair of flat faces, never the diagonal between corners. The C6 RGB-D measurement of a cube now estimates `grip_yaw` from the top face footprint and lists the orthogonal alternative if available. Use that yaw (or the 90° alternative if the first is unreachable) with roll 0 and a reachable pitch, and perform the yaw change above the block before descending. At yaw 0 the jaws close along world Y; for a cube rotated approximately 25° relative to the table, a matching jaw yaw is approximately 25° or -65°. If the measurement reports uncertain direction, inspect the outlines in a fresh view and estimate the edge angle from calibrated world points. Do not treat a square like a round object.
- Choose accessible opposing surfaces across a dimension that fits between the 145 mm fingers. Use the visible geometry to choose the wrist pitch and grasp yaw. Align the actual finger closing direction with the short side of the object; use the measured center for lateral alignment. Do not rely only on the color or the object name.
- The endpoint of `robot.goto` is the midpoint of the metal fingertips at the current opening, not the flange. As the AG-105 closes, its fingers extend downward along the approach direction. A previous 116 mm to approximately 77 mm close moved the fingertip midpoint about 10 mm along that direction. Account for this when choosing the pre-close height near the table.
- For a rigid block, grip the sides around its middle, leaving some object below the fingertip contact and clearance above the support. For a soft object, choose a sufficiently wide, stable section where both pads can make contact. Thin, irregular, or reflective objects can require another view or a different grasp.

## Execute the grasp

1. For an upright cube, compare the fitted top face `t.top_xy` with the visible outline and the full depth cloud center. A base far below the 0.800 m table, an implausibly tall cube, or a large shift of a stationary object suggests poor depth. Check the unobstructed view separately with `robot.measure(label, cams=["over_shoulder"])` or the wrist view. Use a clearly visible complete top face for XY alignment.
2. Open or pre-shape the jaws above the blocks. Consider both fingers including their thickness. At yaw 0 the open fingers extend along ±Y. When another block is near that axis, consider the other face pair or a smaller opening that still clears the target. Complete XY and orientation changes up high. If remeasurement changes the target, realign there before descending. A single goto that changes XY and Z sweeps diagonally, even if its preview says reachable.
3. Move straight down in world Z with orientation fixed, including for an inclined wrist. Close, check holding, and lift vertically before lateral travel. If empty, rise clear before correcting XY or yaw and trying again.
4. Travel above surrounding objects. For an object that should remain upright, maintaining the grasp pitch/yaw during transport and placement avoids unintentionally rotating the object. At transport clearance, compare the held object and destination from the images. Correct for any offset between the object center and fingertips so the object, rather than the fingertips alone, is aligned with the destination. Lower the object onto the chosen support using the placement guidance below, then release, retreat, and use a fresh view to assess the result.

Example after choosing a verified center, opening, orientation and heights from the scene. The alignment and descent can run in one Python cell.

```python
# Start clear of the blocks. Use the latest verified x, y even after remeasurement.
robot.gripper(opening)
above = robot.goto((x, y, transit_z), pitch=pitch, yaw=yaw, roll=0)
if above.ok:
    down = robot.goto(by=(0, 0, pick_z - above.at[2]))
    if down.ok:
        g = robot.gripper("close")
        print(g)
        print(robot.goto(by=(0, 0, lift_distance)))
        robot.look("all")
```

## Place rigid blocks onto a support

1. Seat the block while still gripping it. Keep its tilt and grasp unchanged. Save the original supporting surface as `source_z` and the destination surface as `support_z` in metres. The table is 0.800. For the same gray tray the earlier floor estimate was 0.805. Check the actual interior, since the visible rim and the overall box bounds are poor floor estimates. For stacking remeasure the placed block and use its top and center.
2. Save the latest measurement, e.g. `gray = robot.measure("gray box")`. An object inside can hide the interior. Resolve a changed center using the exposed edges and both views. Complete lateral corrections high above the opening. Account for any offset between block center and fingertip center after closing.
3. `g = robot.gripper("close")` records the actual post-close point as `g.pick_at`, retained as `robot.state().pick_at` through the lift. With an unchanged level grasp, `seat_z = g.pick_at[2] + support_z - source_z`. For example, a post-close z of 0.8305 from the table gives a seat near 0.8355 on a 0.805 floor. Reusing the open-jaw pickup height of 0.850 would leave the block suspended.
4. Use ordinary travel for clear free space. Approach vertically and leave a short final descent, e.g. 8 mm if the opening and clearances are well observed. Allow more distance for uncertainty, tilted corners or wall contact. Use force monitoring from the earliest plausible contact. A 100 mm move at 0.01 m/s takes about 20 s including acceleration and holds.
5. From that aligned pose, run the following as a separate observation step. The tool uses the post-close height, keeps XY and orientation, and never opens the jaws. It samples relative to a stationary airborne baseline at 20 Hz. It ends the descent on a force change (default `force_delta=2.5` in native units) or at the estimated seat. A preview with `dry_run=True` checks reachability only.

```python
m = robot.lower_to_support(source_z, support_z)
print(m)
robot.look("all")
```

6. Inspect both images and `m.contact` before choosing the next action. `target_reached` means travel ended without crossing the threshold. `contact_detected` can also mean a corner or wall. Compare the peak with `settled_force_change_norm`, `settled_raw_delta` and the spread of the baseline. The latter two readings come from stationary samples. Units and axis signs are uncalibrated. A transient peak alone cannot establish seating. `above_seat_mm` is the signed height error relative to the geometric estimate.
7. If the load has transferred near the expected height and the block is centered, open and retreat vertically. On early or side contact, lift clear and realign. With ambiguous feedback verify actual support with fresh geometry and views. Never descend further just to trigger a larger reading. If stacking, never search past the lower block for the tray floor. If tilt or grip changed, remeasure the lowest corner and use a short `robot.goto(..., speed=0.01, force_delta=2.5)` with the revised geometry.

## Verify and correct placement

After releasing and retreating, compare the latest views and gripper state with the user's full request. If the requested arrangement and retreat are complete, call the separate `finish` tool immediately. Replaying the placement descent and opening an already empty gripper cannot improve the block's position.

**Example — completed single-block task.** The user asked “把桌面上的黄色方块放到灰盒里面的中央，完成后张开夹爪并退开。” The latest view shows the yellow cube resting in the center of the gray box. The gripper is open, `holding=False`, and the fingertips have already lifted clear. The next call is `finish` with these arguments.

```json
{"status":"done","summary":"黄块已放在灰盒中央，夹爪已张开并退开。"}
```

- If the user also requested a blue cube on top, the yellow placement completes only the first step. Once the yellow cube is level and stable in the box, proceed to the blue cube.
- If the view is ambiguous, use a fresh observation to resolve the uncertainty. If a specific placement error needs correction, use `robot.find` and `robot.measure` at the block's current location, regrasp, reposition and verify. If correction is unreachable, report the obstacle and what was achieved.

## Reachability and recovery

- Before grasping, consider both the pickup and placement locations. Each `robot.goto(..., dry_run=True)` previews from the current measured pose without moving. Inspect `.ok` and `.why` for each candidate. A successful preview of the approach does not verify the whole transfer.
- For a singular pose above a block, keep the measured face-aligned yaw and try several pitches in one Python cell. For example, with `above` and `yaw` from this scene:

```python
for pitch in (60, 55, 50, 45):
    trial = robot.goto(above, pitch=pitch, yaw=yaw, roll=0, dry_run=True)
    print(trial)
    if trial.ok:
        break
```

Use a feasible candidate for the next decision. If none works, reconsider the approach height, staging pose or other pair of faces. Adding full turns to yaw repeats the same orientation.
- The real gray tray near world X = 0.41 m has limited top-down reach. Earlier C6 trials successfully carried and placed 80 mm cubes using approximately 60° downward pitch for the tray and approximately 55° for stacking above the lower cube. These angles are examples of reachable poses from those scenes, not required grasp angles for other objects or positions.
- A failed long Cartesian move does not mean the whole task is impossible. From a low grasp, try first lifting at the same X/Y, then moving at clearance with a reachable orientation. If the solver reports a singular pose or an out-of-range target, try a different pitch/yaw, shorter Cartesian segments, or a suitable intermediate pose. Changing only roll at a nearly vertical wrist may not resolve a reach problem.
- If already holding an object vertically and the destination is only reachable at a tilt, consider the object's resulting orientation. Choose an attainable placement or, where there is a suitable clear staging surface, set the object down and regrasp it at a compatible tilt before transporting.
- Use feedback from each action to decide the next action. Repeating an identical observation or unreachable request without a change in scene or intent rarely adds information. Try a different feasible plan, or finish with a clear explanation if blocked. When the requested arrangement is observed, finish and summarize the result.

- When a short sequence is already clear from current measurements, combine the successive robot calls in one Python cell and use their returned values to decide whether to proceed. For example, approach and descend, then test the gripper holding result before lifting. For rigid blocks stop the cell after the short lift and camera look, so that the next decision incorporates the observed orientation. This saves model turns while preserving visual inspection. Take new pictures when they can change the next decision.
