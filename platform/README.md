# CGXi 接入 5G 前的源码快照

2026 年 12 月 22 日。根目录是 5060 Ti 工位 CGxi 当前源文件，包括工作区未提交的版本、演示存档与腕部标定。基线为 eaebf5e58c471740b515bf511358c4d4ee14e990。请在快照提交的干净检出目录中执行 `sha256sum -c platform/SHA256SUMS`。校验表本身不计入。

- [工位真机入口](../fast_rua_c6/console.py) 和 [任务会话](../fast_rua_c6/general_task.py) 配合 [工位的 Fast-RUA 源码](workcell/.isaacsim-local/fast-rua/upstream/) 使用。将 workcell 下的隐藏目录合入工位同名目录。真实设备、SDK、Isaac Sim 与离线权重沿用实验室环境。
- [PRO 6000](pro6000/) 对应 /home/data/yuzhuo/CGxi，含 27B 服务、DFlash、配置、依赖清单和权重校验表。需另行准备模型文件、词表和 Python 环境。
- [无线平台](radio/) 来自 ORANLab 662690dca05ea0b43ca6d3c800d325b2e76a4d4b。包含实验代码、脚本、基站配置、驱动和构建校验状态。当前入口是 [dual_cots](radio/experiments/dual_cots_20261221/gnb_dual.sh)。[OAI 工作树压缩包](radio/ran-source.tar.gz) 对应 59eb34a5f11ddb1c9f8d650b147f15ce2631cc5d 加 13 项现场变更，解压到 radio/ran 空目录。[现场差异文件](radio/ran-modified/) 供逐文件查看。FlexRIC 外部子模块为 ef6d722f22191eea74089966983da1f5ec1fedd4。编译产物和 DPDK 20.11.10 依赖单独准备。
- [核心网](core/) 为实际 Docker Compose、启动脚本和配置模板，Open5GS 基于 32d140e9a53cd0d93b81016758d67cfff42663c3。运行镜像 gradiant/open5gs@sha256:d40e37c2f7d74eebf7f124031c47fe9163e82a829fba75126942cd184b118e4d。SIM 配置与相关示例已脱敏，订阅模板默认禁止运行。恢复需现场安全注入原有订阅信息与证书。
- [既有 C6 边缘程序](cgxi_5g/) 和 [管理端程序](management/) 保留原始 ACT 实验，可独立复核。管理机登录文件、密钥、签约库、私有运行目录、录像数据集、外部供应商安装包和模型大文件不入库。上游代码保留原许可。
