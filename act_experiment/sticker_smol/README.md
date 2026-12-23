# CGXi 单右臂 · SmolVLA 仿真实验

[100 条示范预览](run/gallery.html) · [LeRobot 数据目录](run/CGXi_right_plush_100) · [可迁移的打包文件](run/CGXi_right_plush_100.tar) · [采集验收](run/verified.json) · [短程微调结果](run/pilot/summary.json)

## 数据

右臂抓起奶娃，移至蓝色贴纸后松爪，不要求最终朝向或直立。左臂保持原位并纳入净距检查。两路相机分别位于顶梁和右腕。单臂状态及动作各 7 维，依次为六个关节角度和夹爪开度，单位为度和毫米。每条示范 301 组同步观测与动作。五类起始姿态各 20 条，各类采用固定的代表性朝向，在起点圆内改变位置。语言提示对应五种姿态，不含坐标和方位指引。中文和英文对照在 [prompts.json](run/CGXi_right_plush_100/prompts.json)，本次模型用英文。

起点圆半径 100 mm，圆心与贴纸圆心相隔 250 mm。贴纸半径 50 mm。右爪两个指垫都接触且抬升超过 55 mm 至少四个控制采样，随后松开、接触台面，末尾 0.5 秒稳定，玩偶身体中心投影落在贴纸内，夹指不得碰桌。原始 [data](data/) 中的位姿和接触信息用于仿真与验收，未写入 LeRobot 的模型输入。

[独立场景层](run/CGXi_single_right.usda) 使用已记录的右侧 C6 控制柜 DH 和 540 mm 安装板标定，夹爪装配采用 +90° 候选，另对 −90° 候选作路径几何检查。以 20 Hz 下发，按 240 Hz 插值并检查物理反馈，夹持设定 20%。源 USD 和控制器保持不变。只进行了仿真与离线验证，未核定实机抓取、接触或停机能力。禁止将本数据或预测直接下发真机。

## 迁移数据

复制 tar 和同名 .sha256 文件后，在服务器目标目录校验。归档只含数据、说明和验收信息，无需复制 Isaac Sim 场景或训练环境。

```bash
sha256sum -c CGXi_right_plush_100.tar.sha256
tar -xf CGXi_right_plush_100.tar
sha256sum -c dataset.sha256
```

使用 LeRobot 0.3.4 读取 v2.1。按 [split_ids.json](run/CGXi_right_plush_100/split_ids.json) 指定轨迹编号，90 条训练、10 条验证。默认全量索引用于浏览。单目录训练时若省略 episodes 会读入验证集。

```python
import json
from pathlib import Path
from lerobot.datasets.lerobot_dataset import LeRobotDataset
root = Path("CGXi_right_plush_100").resolve()
ids = json.loads((root / "split_ids.json").read_text())
train = LeRobotDataset("local/CGXi_right_plush_100", root=root, episodes=ids["train"])
print(train[0]["task"])
```

## 本机实验

现有的项目内 Python 环境以只读方式使用，新增依赖在 packages，模型在 models，缓存仅在 work。run.sh 使用 bwrap 断网隔离。在本目录执行以下命令。

```bash
./run.sh bench 256 16 head 40
./run.sh audit
./run.sh evaluate
./run.sh gallery
./run.sh restore
```

基座为 [lerobot/smolvla_base](https://huggingface.co/lerobot/smolvla_base)，配用 [SmolVLM2 处理器](https://huggingface.co/HuggingFaceTB/SmolVLM2-500M-Video-Instruct)。使用 PyTorch 2.7.1+cu128、LeRobot 0.3.4、Transformers 4.51.3。训练入口为 `./run.sh train 5`，已有试训权重时拒绝覆盖。试验按每 20 帧随机抽一个起步点的方式遍历训练集 5 次，每次 1,440 个窗口，每个窗口预测 50 个控制点，末尾和未使用的动作维度不计入损失。仅用训练集计算归一化参数。训练视觉投影、状态投影及动作专家，冻结视觉与语言骨干。权重文件仅包含更新模块，需配合基座和归一化参数使用。restore.py 实现重载与 10 条验证轨迹的离线对照。

实际训练指标以固定验证观测和固定初始噪声下的动作块平均绝对误差为准，不代表闭环成功率。采集结果全部来自规划器。首批采集进程曾在写完数据后重复释放相机节点，关闭流程已调整。导出后逐帧核对所有 RGB、关节和开度数据，像素核对见 [image_audit.json](run/image_audit.json)。

## 逐帧正式微调

本轮从基座开始，试训目录保留。90 条训练轨迹各有 301 帧，每一帧都作为预测起点，每轮打乱这 27,090 个起点的顺序。每批 32 个样本，含末尾不足一批的 18 个样本，共 847 次更新。训练 6 轮共 162,540 个窗口，5,082 次参数更新。每个窗口最多 50 组动作。掩码排除轨迹末尾补齐的部分，每个动作仅对真实的 7 维计算损失。

模型总计 450,046,176 个参数，更新其中的 111,677,472 个。冻结视觉和语言骨干，微调视觉投影、状态投影和动作专家。使用 AdamW，视觉投影峰值学习率为 8×10⁻⁶，其余可训练参数为 5×10⁻⁵。前 200 步预热，之后余弦衰减至峰值的 5%。训练时只缓存视觉骨干输出，视觉投影每步参与反向传播。开始更新之前，对同样的 32 个样本固定噪声和时间，核对直接读取 RGB 和使用缓存计算的逐项损失。

每轮用 10 条完整留出的示范，在固定的 160 帧重新读取两路 RGB，固定随机噪声，计算预测动作块与示范的平均绝对误差。以训练集各维标准差归一化后，取 7 个维度平均误差最低的一轮。另存最后一轮。训练完成后重载最佳权重，复核固定样本，再对验证集全部 3,010 帧做离线统计。选模和逐帧复核使用同一组验证轨迹，没有独立测试集。这些指标都不能换算成抓取成功率。

[训练图表](run/formal/report.html) · [训练配置](run/formal/config.json) · [进度](run/formal/progress.json) · [每轮验证](run/formal/history.json) · [汇总](run/formal/summary.json) · [重载复核](run/formal/reloaded.json)

以下命令从零复现本轮实验。已完成的训练目录受覆盖保护。encode 生成的约 20 GiB 临时缓存只供训练使用。中断后如有 resume.pt，可使用同一缓存和 ./run.sh formal resume 从最近一次完整轮次继续。

```bash
(cd run && sha256sum -c --quiet dataset.sha256)
./run.sh encode
./run.sh formal
./run.sh validate_run
./run.sh metrics
```

run/formal/best.safetensors 和 last.safetensors 仅保存参加微调的模块。推理需同时保留 models/base、models/vlm 和 run/formal/normalization.json。项目内的 validate_run.restore("best") 会验证文件摘要，严格合并参数并返回处于评估模式的策略。重载本身不连接 Isaac Sim 或真机。
