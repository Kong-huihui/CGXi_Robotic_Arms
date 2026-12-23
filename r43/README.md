# R43 腕部组件与 AG-105 侧连杆

[双臂主场景](../CGXi_Dual_G6_IsaacSim.usd) · [开合对照](assembly.png)

双臂、牛奶蛙、黄玩具交接三个 USD 均内嵌几何。毛绒场景通过子层继承交接场景。直接打开主 USD 可看初始张开位。用项目启动器运行 Isaac Sim 时，侧连杆才会依据实际指节角跟随开合。开合对照图为模型单独渲染，支架和外杆着色以便辨认。

需要查看交接特写、左右腕或顶置相机画面时，在项目根目录运行 `bash run_g6_live.sh --camera-check`。截图会生成在 `.isaacsim-local/check/cameras/`。

## 几何来源

- [R43_SW_Closed.step](../R43_SW_Closed.step) 共 60 个实体。每只腕部采用前支架、后半环、4 颗螺钉、D455 的两个实体、估算插头和估算线缆。略过腕部代理、M3 预留空间与已有的法兰、传感器和夹爪零件。
- 对照[张开位 STEP](../isaacsim-handoff/model_source/AG-105-145-open.step)，每侧补入外连杆、摇杆、短连杆、指座、套筒、活塞杆、套环及三根销。原夹爪的驱动、指垫接触面、质量和惯量不变。新增件参与几何净距检查，未给它们单独设置接触响应或受力变形。
- 支架安装于 G6_link6 的 Z = 10 mm 法兰面，两只腕部沿用原有安装侧。相机光轴采用 STEP 坐标系的 (0, 1, −3) 方向，视点在前窗中间，保留原仿真内参和相机路径。实际外参、内参及柔性线缆走向需另行标定。
- [links.py](links.py) 依据 37 mm 摇杆和 88.9 mm 外连杆的两圆交点求销轴位置。短连杆下端缺少中间姿态，按两份 CAD 的约 0.32° 角差插值。该模型用于平行夹持时的外形跟随，不模拟自适应包络抓取。闭合端沿用原驱动的 0.05 mm 最小开度。
- [净距检查](../calibration/SAFETY.md) 将运动件的扫掠范围计入所属刚体，指座和指尖分开计算。支架、后环与螺钉、相机、插头及线缆分别计算。线缆仅覆盖 STEP 给出的固定估算线段，末端不代表完整布线。

## 离线重建

在项目根目录执行。几何缓存已随项目保存，只有重新从 STEP 提取网格时才需要第一条命令及 cadquery-ocp。第二条使用 NumPy 和 USD Python 库重建三个场景的腕部及侧件。第三条还需要 SciPy。

```sh
python3 -B r43/build.py
python3 -B workcell_cameras.py
python3 -B -m unittest -v r43.test_model
bash calibration/offline.sh --test-clearance
bash run_g6_live.sh --camera-check
```

STEP 重新导出后，应检查实体索引、销孔与坐标系再更新文件摘要。标定姿态视图由 calibration/compare.py 的 snapshot 写入对应连杆姿态。原始测量记录独立保存。
