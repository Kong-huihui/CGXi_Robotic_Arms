from pathlib import Path
import json, subprocess
r=Path.home()/'fix_oran/hardware_migration_20261113'
def git(p,*args):
 return subprocess.check_output(['git','-C',str(p),*args],text=True).strip()
roots={
 'own_gnb':Path('/home/yuzhuo/fix_oran/paper_platform_20261108/gnb/ran'),
 'so101':Path('/home/yuzhuo/fix_oran/so101_demo_60k_20261109'),
 'vendor_gnb':Path('/home/yuzhuo/fix_oran/wang_gnb/ran'),
 'vendor_ue':Path('/home/yuzhuo/fix_oran/wang_ue/ran'),
 'ros2':Path('/home/yuzhuo/ros2'),
 'orchestration':Path('/home/yuzhuo/oranLab')}
manifest={k:{'path':str(v),'head':git(v,'rev-parse','HEAD'),'branch':git(v,'branch','--show-current'),'status':git(v,'status','--short')} for k,v in roots.items()}
(r/'evidence/baseline_manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
(r/'docs/ARCHITECTURE.md').write_text('''# 本机接管与 DPDKRF 迁移，2026-11-13

## 控制入口
Windows 本机直接 SSH 到四台设备。管理网用于编排；吞吐测试必须绑定 5G 用户面地址。
自己的基站为 yuzhuo@10.249.26.199，UE 为 kong@10.249.26.215。
供应商参考机为 10.249.26.204、10.249.26.205；本轮仅只读参考。
账号密码、SIM 配置、原始鉴权日志不得提交。

## 当前可复现应用
SO101: UE 双摄像头/关节 → LeRobot/Unix socket → ROS2 Fast DDS TCP22660/domain61
→ oaitun_ue1 → nrUE/RF → gNB/UPF/ogstun → ROS2/Unix socket → 基站 ACT060000
→ 50步×6关节动作原路返回。模型不在 UE；控制串口只在 UE。
源代码: /home/yuzhuo/fix_oran/so101_demo_60k_20261109 (UE: /home/kong/so101/demo_60k_20261109)。
af40b82 是当前演示检查点，GitHub 已核对完整 SHA。
无线依赖: 两端 fix_oran/paper_platform_20261108；当前 E2_AGENT=OFF。
旧启动器含 RIO0，不能对 DPDKRF 设备直接运行。当前任务不启动机械臂。

## 历史功能导航
- ROS2动态QoS/reader切换: /home/yuzhuo/ros2，分支 agent/dynamic-qos-udp-hot-switch；86e037a、5dbb4eee。
- 5G-only ROS2: ORANLab c166bb9/de94e34/4da7f0e。
- 多QoS/QFI/DRB/LCID和xApp Action3: ORAN 6bf5661、gNB 75e62c5、UE dda427b、ROS86b195f。
- 同Sample RTPS分片及Action4总UL grant: ORAN98e6daa、gNB2c162d7、UEa460c2f、ROSdcec308。
- 语义路由/Base-ready: ORANed5f589、ROS189f645/4e39b4c、DDS0f80bae/fd687a8；必须成套锁定ABI。
- Isaac/GR00T闭环: ORANf0823c8、ROSde95b37；paper_platform_20261108/applications，UE isaac_stack。
- 旧研究、失败记录和模块组合入口: /home/yuzhuo/oran_audit_20261020/{platform_milestones.csv,branch_guide.csv}。
- 当前SO101未联合启用上述多QoS/xApp/语义RTPS，不能把历史功能视为同一版本已验收。

## 迁移基线与硬件
自己的源码: gNB b147de6，UE c89068c，上游09c9bb9；保留流水线、NEA2 SDAP修复等。
供应商: gNB fb609906d7、UE cac483cf60，上游af4b0d53e9。参考副本wang_gnb/wang_ue不修改。
供应商依赖 linux_drv/OAI_IF 才是OAI专用libdpdkrf构建入口；两端gain函数ABI不同，不能混库。
实际安装库SHA: gNB c8cf92c880b7cf0409b92ec4579ac916bd0a6b6dec94249bcbfb79e2a030213e；
UE 15e8471110c7dc8b7683308157ecaff61c36bc0c3457af0ec50c3dbdbbcc1389。
基站: ConnectX-5 Ex 0000:05:00.0/1，enp5s0f0np0，40Gbps，DAC，PCIe16GT/s×4。
UE: Intel82599ES 0000:06:00.0/1，双10Gbps，DAC，PCIe5GT/s×4。
管理网分别enp4s0/enp5s0，绝不绑定DPDK。mlx5保留内核驱动；ixgbe数据口单独绑定vfio。
本轮初始两端HugePages_Total=0。硬件外壳/固件/天线连接待现场补充。
基站另有其他用户训练任务，保留并记录负载；不能将受负载影响的结果当空闲独占测试。

## 验收口径
历史供应商仅证明约30秒TCP下行194.089/200.976Mbps、上行约20Mbps。
本轮目标: 真空口接入、完整窗口接收端TCP DL>=200Mbps，三次独立接入复测及较长窗口；同时报告UL。
NEA0与NEA2分别记录，CRC/HARQ/认证不关闭；单流/多流分别披露。
短时吞吐和20分钟连续稳定性分开；失败与低于目标的轮次保留，不能拼接自动重启片段。
实现和测量尚在进行，此审计检查点不代表适配或速率已完成。

## 备份和回退
迁移目录 hardware_migration_20261113，独立clone及build目录，旧成功应用和源码不变。
baseline manifest记录本地提交和脏状态；baseline bundles保存在两端backup/，不含模型环境。
审计/脚本/脱敏测量推送 ORANLab 的 experiment/dpdkrf-migration-20261113 分支。
源码修改另推送专用分支/patch，运行时需核对主程序和实际加载库SHA。
''',encoding='utf-8')
