# C6 manipulation skill

## 1. Observe and plan the order

Align **before** opening. Make one placement per requested destination. After release leave that object where it landed. “Center as closely as possible” describes the approach before release. It does not request a second attempt. Report any residual offset, rotation or missed placement.

Read `s = robot.state()` and both images first. If already holding, identify the object before planning. Check `s.pick_at` and `s.pick_angles`. A new task can start with a cube still held but no post-close reference. Current height cannot reconstruct that grasp. In that case explain the missing reference and the held object if you cannot proceed. Never preset the gap while holding.

- Both RGB-D views, `over_shoulder` and `wrist`, are 848 × 480. Full-frame pixels start at top left, x 0–847 and y 0–479. Use pixels from the named view at the current pose.
- For a unique object, `t = robot.measure(label)` uses SAM3 and depth in the available views. For multiple matches, choose a mask from `robot.find("over_shoulder", label)` and measure that mask. Check `t.found`. Use `t = robot.measure(t)` to update. `robot.look(t)` shows current images with matching outlines where available. `robot.look("all")` shows both views.
- `robot.to_world("wrist", (x, y))` uses depth. Adding `z=...` projects onto that plane. `robot.to_pixel(xyz, camera)` projects a world point. If wrist depth has holes or puts a block under the table, cross-check with `robot.measure(label, cams=["over_shoulder"])` and wrist RGB. Check `t.face_source` when a square fit relies on outlines.

### Measure the destination before each pickup

Follow the requested destinations. Only stacking has a **base cube** (lower) and an **upper cube**. Set both heights afresh for each pickup, in metres. `source_z` is the surface supporting the moving cube just before pickup. `support_z` is the surface that will support it after placement.

| Move | Set `destination` to | `source_z` | `support_z` | Center over |
| --- | --- | --- | --- | --- |
| Base cube from table into empty tray | Tray | 0.800 | Measured tray floor | Tray opening |
| Upper cube from table onto base | Settled base cube | 0.800 | Measured base top | Base top face |
| User explicitly requests repositioning an existing upper cube | Same base cube | Verified base top | Same base top | Base top face |
| Take upper cube off a stack to the table | Clear table patch | Verified base top | 0.800 | Requested table XY |
| Move cube from tray floor to the table | Clear table patch | Verified tray floor | 0.800 | Requested table XY |
| Move between table positions | Clear table patch | 0.800 | 0.800 | Requested table XY |

For a tray or block destination, measure its exposed surface while empty-handed. For a bare table destination use the chosen patch directly.

```python
target = robot.measure(destination)
print(target)
support_z = getattr(target, "support_z", None) if target.found else None
robot.look(target)
```

After seating the base, withdraw and switch `destination` to the base cube. Run the measurement above and save `base_top_z = support_z` and `base_xy = target.top_xy` before fetching the upper cube. Find a clear view if either is missing. A measurement while holding updates alignment and may lack height data.

Only when explicitly asked to reposition an existing upper cube, use `source_z = support_z = base_top_z` for the unchanged base. Make that move once. If the base moved, refresh the destination and preserve the actual source height at pickup.

## 2. Align and grasp

- For an upright cube, prefer the verified top-face center `t.top_xy` over a cloud center biased toward a side. Use `t.grip_yaw` or the orthogonal candidate printed with the fit. A square turned +25° can be gripped at +25° or −65°. Unknown yaw calls for a clearer outline or calibrated edge points. Zero is appropriate only for aligned faces. For other shapes select opposing surfaces within the jaw stroke.
- Choose a pitch reachable at both ends while the block is level. Earlier tray and stacking poses used about 60° and 55° respectively. Try candidates in one cell with `robot.goto(xyz, pitch=p, yaw=yaw, roll=0, dry_run=True)`. Check `.ok` and `.why`. Each preview starts at the real pose. If singular, try a different pitch or the other face pair before gripping.
- Preset the gap at clearance before **each** pickup, even when the previous release left the fingers fully open. For the 80 mm cubes try `opening = 0.70` (about 102 mm). A long closing stroke shifts the fingertip midpoint. Aim around mid-height. Align high, then descend and lift vertically at fixed angles.

Example with verified heights in metres, a chosen opening fraction and a clear path. For a missed grasp, clear the pickup vertically before reassessing the current object pose.

```python
robot.gripper(opening)
above = robot.goto((x, y, transit_z), pitch=pitch, yaw=yaw, roll=0)
print(above)
if above.ok:
    down = robot.goto(by=(0, 0, pick_z - above.at[2]))
    print(down)
    if down.ok:
        g = robot.gripper("close")
        print(g)
        if g.holding:
            print(robot.goto(by=(0, 0, lift_distance)))
        else:
            print(robot.goto(by=(0, 0, above.at[2] - robot.state().at[2])))
robot.look("all")
```

## 3. Inspect the lift and transfer

End the pickup cell after a short lift. Check both views for slip, a corner grip or tilt relative to level references. An inclined wrist can hold a level cube. If the cube tilts enough to compromise clearance, recover on clear tabletop away from the destination. Only for a tilted regrasp, bring the lowest corner close to that patch, let the cube settle, withdraw, remeasure and change the grasp. Use supported placement for the task itself.

Lift clear before lateral travel. Preserve the pickup pitch and roll. Switching from pitch 90° to 60° while holding tilts the cube by about 30°. If a different tilt is needed, place on a reachable staging surface and regrasp.

**Yaw for placement.** Preserve the current heading when it already fits. For aligned stacking or a requested direction, compare corresponding edges in world XY. The tray center alone gives no edge direction. For an unmarked square at +25° going onto a base at +10°, turn the wrist by −15°. When a turn is needed and the swept corners and fingers are clear, turn at travel height. Keep pitch and roll fixed. With measured edge headings in degrees, the shortest equivalent turn for an unmarked square is

```python
delta = (target_edge - held_edge + 45) % 90 - 45
print(robot.goto(yaw=robot.state().angles[1] + delta))
robot.look("all")
```

Verify the heading and refresh XY afterward because an offset grip swings the center. A marked face may require a specific heading instead of square symmetry.

## 4. Place with feedback

### Center over the destination

At travel height after transport and yaw correction, remeasure the selected destination. For the upper cube aim at the base's top face even if the base sits off-center in the tray. Keep the saved `support_z`.

```python
current_target = robot.measure(target)
print(current_target)
robot.look(current_target)
```

Compare the saved and current face spans and centers in both views. A partial depth patch can shift the estimated center. Prefer `saved_align_xy` for an unchanged, occluded base and `observed_align_xy` for a clearly moved target. Both are fingertip XY at the current yaw. Refresh after turning. If the target is hidden, check the saved grasp-adjusted XY hint. At clearance, use the suggested `align_xy` if the views agree with it, or select the appropriate alternative. Keep the current travel height. Verify alignment before descending.

```python
xy = getattr(current_target, "align_xy", None)
if xy is not None:
    aligned = robot.goto((*xy, robot.state().at[2]))
    print(aligned.ok, aligned.target, aligned.at)
```

### Release a level block with force feedback

Pass the two surface heights directly. The tool accounts for the held cube and grasp offset. Both layers use the same monitored descent and release decision. Equal seat and search-limit heights mean force is monitored only down to the estimated seat.

```python
visually_seated = False
m = robot.lower_to_support(source_z, support_z)
print(m)
print(m.seat_z, m.search_limit_z)
robot.look("all")
```

Decide in the next turn for **every** cube. Check `m.contact["placement_force"]["evidence"]`, actual height and both views. `m.ok` only describes pose.

- **Unconfirmed.** With `no_crossing`, `unavailable` or `crossing_not_sustained`, keep holding. For example, a peak of 0.460 and 0.026 after halt at `target_reached` left the upper cube hanging. If useful, check once at rest.

```python
print(robot.state().force)
robot.look("all")
```

A near-zero `raw_delta_from_before_descent` means the load hardly changed. Check the saved support and grasp. On `search_exhausted` the search is complete. Correct only a specific error at clearance. If unresolved, finish stuck while holding.

- **Sustained contact.** Check for an edge or wall. If high, tilted or snagged, inspect and lift clear before correcting XY or yaw. In the next cell set `visually_seated` from the latest two views and actual height for this descent. Use True only for a level, supported block clear of edges.

For either 80 mm cube, use `robot.release_block(transit_z)` once. Choose an absolute travel height in metres clear of the cube and tray. Recheck that height for the upper cube whose top is at `support_z + 0.080`. The tool eases the gap to 90 mm, opens to 102 mm, lifts vertically from the new fingertip position, then opens fully. It includes the retreat. Do not add another open or lift after a completed release.

```python
evidence = (m.contact or {}).get("placement_force", {}).get("evidence")
if evidence == "persistent_change" and visually_seated:
    print(robot.release_block(transit_z))
else:
    print("Still holding", evidence)
robot.look("all")
```

## 5. Verify the whole task

Check the current views after the release and retreat. Leave placed objects untouched, even if off-center or crooked. No nudging, rotating, regrasping or hovering for another alignment pass. Continue only with remaining requested moves, including any necessary transfer from temporary staging.

For a stack, aim the upper cube at the actual settled base. If the base cannot support it, report the incomplete result. Once the final object is released and the requested retreat is complete, call `finish` directly. Use `done` for a successful placement and `keep_partial` for a missed or uncertain result. Describe any visible error. If still holding an unresolved load, report it with `stuck`.
