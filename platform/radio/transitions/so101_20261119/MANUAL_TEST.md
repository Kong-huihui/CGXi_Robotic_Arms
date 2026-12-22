# 手动选择SO101模型和步数

## 在UE电脑直接运行（推荐给现场操作者）

用`kong`账户打开UE终端。无需Windows控制PC，也不用切换conda环境：

```bash
cd /home/kong/so101/on_dpdkrf_20261119
bash so101_5g.sh --check
bash so101_5g.sh --list
bash so101_5g.sh 080000 25 --execute
```

最后一条命令选择080000模型、每次推理执行25步动作，默认一轮30秒。先进行同参数无运动shadow，通过后在本终端输入`RUN`才驱动机械臂。不加`--execute`只做shadow。`--dry-run`只显示计划，不启动无线。Ctrl+C停止本轮；没有自动重试、续跑或回位。

该入口使用`control_ue/`完整控制包，UE侧通过本地进程通道、gNB侧通过RF启动前建立的专用SSH通道控制；无线仍只有一个控制器。不要同时启动Windows入口或其他无线控制器。专用私钥留在UE的`~/.ssh/so101_dpdkrf_ed25519`，不进入Git；不需要复制账户密码。`--check`可检查SSH、sudo、Git版本和是否已有运行中的无线/应用。两端Git必须一致且clean。

UE入口的结果保存在`/home/kong/so101/on_dpdkrf_20261119/control_ue/so101_migration_20261119/evidence/CASE/`；两端原始应用日志和PCAP仍在各自应用目录的`runtime/CASE/`。所有模型、动作龄和超时限制与下方说明相同。

## Windows控制PC入口

在控制PC的PowerShell进入 `C:\Users\11563\Desktop\ORAN_Robotics`。脚本是本目录的 `so101_demo.py`；两端无线由同一个控制器管理，不另开旧无线脚本。

```powershell
# 查看已缓存的训练checkpoint，不启动无线或机器人
python -X utf8 so101_demo.py --list

# 仅查看命令和参数，不启动任何设备
python -X utf8 so101_demo.py --checkpoint 080000 --action-steps 25 --execute --dry-run

# 无运动测试：真实双相机+关节，经5G到基站推理，UE不发送电机目标
python -u -X utf8 so101_demo.py --checkpoint 080000 --action-steps 25

# 手动实物测试：先做同模型/动作块的30秒shadow，通过后等待你输入RUN
python -u -X utf8 so101_demo.py --checkpoint 080000 --action-steps 25 --execute
```

`--checkpoint` 是训练到哪一步的模型，支持020000、040000、060000、080000、100000；也接受80000这类不补零写法。权重从UE原训练归档复制到基站私有缓存，逐文件SHA256核验，原模型与校准不修改。选择某个checkpoint不代表它已通过实物任务验收。

`--action-steps` 是每次推理后连续执行的动作数，目前1–50，默认50。对应旧本地脚本的ACTION_STEPS，但新入口确实经5G传输。两端使用相同动作块长度并校验对应schema哈希；默认50的schema哈希与旧版一致。大于50会被拒绝：原3100ms动作有效期和ROS桥接上限保持不变，不通过延长动作有效期支持100步。减少动作块长度会增加图像上传与推理频率，不保证更快、更准或更稳定。

不传`--steps`时保持原30秒一轮。`--steps`是可选的本轮总动作输出次数，例如另加`--steps 600`时按总次数停止；20Hz下600步的动作时间约30秒，另加请求/推理等待。它不是模型训练步数，也不是动作块长度。正常完成时输出恰好指定步数；超时、通信故障、STOP或Ctrl+C会提前停止，不保证一定执行满。

不加`--execute`始终是shadow。加上后，30秒shadow必须满足原250ms动作间隔、图像可见性和用户面抓包检查，才会出现输入RUN的提示。输入RUN表示你确认现场已复位、照明正常、运动区域无人手/障碍并持续值守；其余输入或Ctrl+C取消。每轮只执行一次，不自动重试、续执行旧动作或回位。

停止使用所属PowerShell终端Ctrl+C，保持终端打开等待清理。也可按MIGRATION_STATUS.md用两端`session_process.py stop CASE`，先UE后gNB。软件停止新目标不自动卸力，不代替硬件急停。

每轮生成唯一case，参数、checkpoint摘要、双方Git版本、请求/响应及停止原因记到本机`so101_migration_20261119/evidence/CASE/`，原始图像和PCAP留在两端私有runtime。schema v2、JPEG90、20Hz、500ms响应、250ms动作间隔、3100ms块龄及校准/动作边界保护保留。不同模型和动作块的shadow互不通用。

最近实物结果：第一次抓起黄色胶带但未叠放成功；第二次在10.695秒、200条目标后记录动作间隔保护停止，用户另报告手动停止且任务未成功。参数脚本不代表这些延迟或任务失败已修复。
