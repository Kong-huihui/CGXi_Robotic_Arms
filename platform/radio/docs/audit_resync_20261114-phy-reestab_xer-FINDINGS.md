# service231 重建立完成消息的 XER 类型错配

`service231` 的 1800 秒业务验收失败，不能把接收端中断统计的 48.8767 Mbps 写成稳定长测结果。UE 监督器记录 `exit=-11`，最后处理的是实际 `RRCReestablishment`，而不是此前计划中断实验中的新 `RRCSetup` 回退。三次计划恢复成功不能覆盖这个不同分支。

实际 UE 源码 `openair2/RRC/NR/MESSAGES/asn1_msg.c:1121` 在 `do_RRCReestablishmentComplete` 中构造 `NR_UL_DCCH_Message_t`，却把它交给 `asn_DEF_NR_UL_CCCH_Message` 的 XER 日志编码器。其后的 UPER 业务编码和释放均已经使用正确的 DCCH descriptor。实际运行 ELF 的 `0x44c767` 装入错误 CCCH descriptor，`0x44c774` 调用 `xer_fprint`，和源代码一致。

内核记录的故障 IP 映射到 `BIT_STRING_encode_xer+0x4f`（`0x4b012f`），指令读取 `(%rdx)`，故障地址为 `1`。本轮重建立的 transaction identifier 也是 `1`。日志在 `Received RRCReestablishment` 后终止，而 `Generating RRCReestablishmentComplete` 要等此编码函数返回才打印。实际 ASN 库子进程已经独立复现 identifier 1 的同一 `BIT_STRING_encode_xer` 故障、同一地址 `0x1`，栈经 `SEQUENCE/CHOICE -> xer_fprint -> legacy_complete`；这使现场源码、实际 ELF 和独立复现相互吻合。现场没有完整 core/backtrace，不能声称已取得现场完整调用栈。

最小候选只将这一个日志调用的 `UL_CCCH` 改为 `UL_DCCH`，保留 ASN 日志开关、正确的 UPER 业务编码、消息字段和释放逻辑。RRC handler 的密钥派生、SRB1 安全配置和实际完整性校验均不改变；不以关闭重建立或绕过安全校验规避崩溃。

`prepare_candidate.py` 从实际封存源码提取整个函数，生成原函数与一行修正函数的独立 fixture。2026-11-16 09:47 UTC 已在授权的 UE 独立 scratch 中执行 16 个普通子进程和 16 个 ASan/UBSan fixture 子进程，均使用实际生成 ASN 类型及现有 `libasn1_nr_rrc.a`（SHA `c8314e3475d2b2ba3fbd917d3cb5cc90b94d6b3bf4a7a4dc4047527283213276`）。旧日志开启时 identifier 1、2 崩溃；0、3 没崩但打印错误 CCCH 类型。修正版四个 identifier 在日志开/关下均正确，真实 decoder 复核通过；UPER 字节与旧版日志关闭完全相同，依次为 `1800`、`1a00`、`1c00`、`1e00`。每个子进程上限 5 秒且禁 core，ASan/UBSan 只插桩 fixture，既有 ASN archive 未插桩。生产源码、主程序、脚本、registry 和库等 58 个受保护文件 SHA、权限及 owner 前后完全一致。收据位于 `execution-20261116T094754Z/`。这验证了最小编码修复，不等于已经实机验证完整重建立或重新通过 1800 秒业务验收。

证据源：`private_snapshots/service231-crash/{asn1_msg.c,rrc_UE.c,reestab-complete-disassembly.json,crash-instruction.json,ip-symbols.json}`；`private_snapshots/recent/service231/ue/{radio.log,session.json}`。私有原始文件不随本文复制到公开报告。
