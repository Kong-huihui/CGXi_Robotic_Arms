# SO101 UE 启动溢出修复，2026-11-19

用户案例 `demo_1119_210025_1366_s` 在启动校验退出，尚未启动模型或机械臂：第一批同步私有 IQ 输入峰值 13468，固定 x4 导致 1799 个分量饱和。后续弱信号批次没有饱和，不能据此忽略第一批错误。

候选修复先扫描整个同步私有缓冲区，再统一选择不超过所请求倍率的 x4/x2/x1；不逐点裁剪、不丢弃批次。峰值超过 8191 时 x4 降为 x2，超过 16383 时降为 x1。符号不变，业务输入和射频增益不变；信号与噪声同时缩放，不提高物理 SNR。PSS/SSS 判决门限、PBCH CRC、TDD、功率和机器人超时保护均未改。

独立构建先确认旧程序重链接逐字节一致，再仅替换 `nr_initial_sync.c.o`。16 项绑定事务包含源码、主程序、注册表及相关校验脚本，原文件在 UE 私有目录 `private/sync-headroom-20261119/installed-before` 保留。安装前不会启动 RF。新 profile 为 `sync4_headroom`，不能与历史 `sync4` 性能记录混用。

回退须先由当前控制器正常停止会话并确认 RF/应用均退出，然后在 UE 使用 `sudo -n python3 /home/kong/fix_oran/hardware_migration_20261113/private/sync-headroom-20261119/install.py --plan-sha <install-plan.json 的 SHA256> --restore --execute`；同时两端应用恢复到 f83a0fbf 对应的旧入口/组件锁。仅回退主程序或单个校验脚本会被身份检查拒绝。不要在活动会话中回退。

此修复不构成机器人任务成功、长稳、吞吐或完整 3GPP 一致性认证的证明。所有物理运动仍需新一轮现场确认。
