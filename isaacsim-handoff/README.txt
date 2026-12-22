G6 + LB80 + AG-105 Isaac Sim 交接
================================

在新电脑的终端连接服务器，然后运行无界面仿真。

  ssh siyu@10.249.26.229
  cd ~/isaacsim-handoff
  ./run.sh 40 20

Isaac Sim 5.1.0 已装在服务器的 ~/isaacsim。run.sh 自动选择服务器上的
NVIDIA L20。新电脑只需要能连接 SSH。仿真在服务器执行，终端返回开度和
力度设定结果。40 是目标位置，20 是力度百分比。空载开度约为 7.095 mm。

运行完整检查。

  ./run.sh --verify

通过后会输出 AG105_VERIFIED。OPENING_OK 检查空载开度，CONTACT_OK
列出夹住 35 mm 测试块时的两指接触力。检查还会验证 LB80 工具侧六维
力和力矩读数。一次通过的输出摘录保存在 verification.txt。

文件说明

  CGXi_G6_LB80_AG105_Driven_IsaacSim.usd
      当前仿真模型，网格和材质已内嵌。有桌面 Isaac Sim 会话时可以直接
      打开该文件并点击 Play。夹爪默认张开。

  isaac_ag105.py
      夹爪控制。自写 Isaac Sim 程序可以调用
      command_gripper(stage, position, force_percent)。
      position 是 0–1000 的整数，force_percent 是 20–100 的整数。

  assembly-overview.png
      机械臂、LB80、两片法兰和 AG-105 的安装示意图。图片来自早期静态
      装配，用于查装配顺序。

  model_source/
      重建驱动版 USD 所需的静态装配基底、AG-105 张开姿态 STEP 与建模脚本。
      运行现成的 USD 不需要这一目录里的依赖。需要重新生成时，在有
      usd-core 25.5、numpy 2.2.6 和 cadquery-ocp-novtk 7.9.3.1.1
      的 Python 3.10 x86-64 环境下运行，例如：

        python3 model_source/build_ag_drive.py --output /tmp/rebuilt-ag105.usd

模型约定

  · 位置换算 P = 0.012 × W² + 5.1 × W + 3.21，W 为两指净距（mm）。
    模型开度下限为 0.05 mm，上限为 145 mm。
  · 单指名义力按 105 N × 力度百分比换算，驱动力矩上限按目标开度的
    力臂折算。采用简化连杆和平行约束。实机指尖夹力仍待测力计校准。
  · 腕部虚拟测力关节为 /World/multipleshapes/joints/LB80_ForceTorqueJoint。
    读 LB80_ToolSide 的传入力/力矩。换算到其他 TCP 时要考虑坐标系
    旋转和测力点到 TCP 的距离。指尖接触力可通过 PhysX 接触事件读取。
  · USD 的关节位置和速度限位沿用 G6 模型。与此前 C6 控制柜记录相比，
    角度限位基本一致，速度上限和末端位置尚未校准。
