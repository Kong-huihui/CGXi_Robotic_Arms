# SmolVLA 第 6 轮后的续训

[续训记录](run/extension/report.html) · [逐轮数据](run/extension/history.json) · [训练摘要](run/extension/summary.json) · [最佳模型复核](run/extension/reloaded.json)

本轮保持单右臂任务、两路图像、五种姿态提示、20 Hz 数据频率和 50 步动作窗口。90 条示范逐帧训练，10 条示范离线验证。位置不写入文本。视觉与语言骨干冻结，视觉投影、状态投影和动作专家持续更新。共 111,677,472 个可训练参数。执行环境断网，训练和验证都不向机械臂或模拟器发送指令。

## 续训与选模

起点是 run/formal/resume.pt 中完成 5,082 次更新的权重、AdamW 状态和 CPU、CUDA 随机数状态。加载前校验第 6 轮参数与原始 last.safetensors 逐张量一致，以及训练集、验证集和归一化参数一致。旧 run/formal 目录在续训时只读。新增结果写入 run/extension。

恢复时沿用第 6 轮结束时的学习率。前 300 次更新将视觉投影学习率从 4×10⁻⁷ 提高到 2.4×10⁻⁶，将其余可训练模块从 2.5×10⁻⁶ 提高到 1.5×10⁻⁵。随后按余弦曲线衰减，到第 20 轮末回到起始值。每轮按固定种子重新打乱 27,090 个起点，批量为 32，每轮 847 步。

对第 6 轮与后续每一轮，都在 160 个固定验证起点上使用相同的 8 组初始噪声。每组分别计算关节角、夹爪开度和按训练集标准差归一化的七维平均绝对误差。平均误差最低的轮次入选，包括原始第 6 轮。每当八组的平均归一化误差比上次显著改善时再下降至少 1%，重置等待轮数。小于 1% 的新低仍可入选最佳。连续 4 轮未达到上述阈值则停止，最晚第 20 轮结束。不同噪声种子只反映推理波动，验证轨迹数仍为 10 条。

完成后从磁盘重新加载最佳微调模块并复核所有固定种子，再按与第 6 轮相同的噪声种子和顺序，逐帧评估全部 3,010 个验证起点。重叠的窗口共享观测和动作。验证集参与了模型选择，不能据此推断独立任务的成功率。

## 项目目录内使用

在当前目录执行。已有完成记录时脚本会拒绝覆盖。特征缓存仅供训练使用，中断后如果缓存已清理，可以重新运行 encode 并用 ./extend.sh resume 续接最近一次保存的轮次。

```bash
(cd run && sha256sum --quiet -c dataset.sha256)
./run.sh encode
./extend.sh train
./extend.sh verify
python3 -B extension_report.py
```

使用 extend.restore("best") 加载策略。best.safetensors 和 last.safetensors 仅包含微调模块，需要对应的 models/base、models/vlm 和 normalization.json。resume.pt 记录最后一轮的优化器状态。只对比此前最优值更低的轮次另存 epoch_NN.safetensors。
