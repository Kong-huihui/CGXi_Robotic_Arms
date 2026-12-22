"""Update the dated experiment record from measured traces."""
import json
from pathlib import Path
from result import HERE,APP,WORK
from datetime import datetime

def main():
    data=json.loads((HERE/'live-results.json').read_bytes())
    rows=data['runs']
    title='## 2026-11-20 在线盲搜与 SO101 时延'
    data_rows=[]
    for r in [data['baseline'],*rows]:
        t=r.get('accepted_e2e_ms') or {}
        fmt=lambda k: f"{t[k]:.1f}" if k in t else '—'
        n=r.get('jpeg_pair_bytes') or {}
        size=f"{n['mean']/1024:.1f}" if n else '—'
        source=r.get('mode','搜网')
        if r.get('idle_grant_frames_override')==1:source+='，1 帧空闲授权'
        if r.get('announced_candidates_config')==[0,0,0,2,0]:source+='，AL8×2'
        if r.get('recorded_fixture'):source+=' 开灯存档'
        if r.get('image_reader_feedback_ms')==80:source+='，80 ms 分片反馈'
        if r.get('image_tcp')=='bbr':source+='，UE TCP BBR'
        seconds=f"{r['seconds']:.1f}" if 'seconds' in r else '—'
        data_rows.append(f"| {r['case']} | {source} | {seconds} | {r.get('accepted',0)}/{r.get('requests',0)} | {size} | {fmt('mean')} | {fmt('p95')} | {fmt('max')} | {r.get('gaps_over_250ms','—')} |")
    text=title+'\n\n'
    final=next((r for name in ('blind55_al8_guard','blind51_lit_idle1') for r in rows
                if r['case']==name and r.get('status')=='complete' and r.get('seconds',0)>=1200),None)
    if final:
        old=data['baseline']['accepted_e2e_ms'];new=final['accepted_e2e_ms']
        aggregation='AL8×2' if final.get('announced_candidates_config')==[0,0,0,2,0] else 'AL4×4'
        text+=(f"**20 分钟大双图实测（{aggregation}）。** 同一套 ACT060000/50，开灯存档 {final['jpeg_pair_bytes']['mean']/1024:.1f} KiB 双图经真实 5G 收到 {final['accepted']}/{final['requests']} 个动作块。"
               f"新底座平均 {new['mean']:.1f} ms、P95 {new['p95']:.1f} ms，和旧 X310 现场 30 秒的均值差 {new['mean']-old['mean']:+.1f} ms、P95 差 {new['p95']-old['p95']:+.1f} ms。"
               f"最长动作输出间隔 {final['output_gap_ms']['max']:.1f} ms，超过 250 ms 共 {final['gaps_over_250ms']} 次。"
               f"按完整 30 秒分段，{final['episode_windows']['full_30_second_windows']} 段中有 {final['episode_windows']['without_output_gap_above_250ms']} 段所有输出间隔均在 250 ms 内。"
               "本轮重复使用同一组现场双图和关节观测，每次重新编码、经 5G 上传并在基站推理。回放省去了实时相机采集。旧 X310 的 12 次请求中，采集阶段平均 1.34 ms。各轮原始 UE 单调时钟日志有独立摘要和文件指纹。\n\n")
        text+=f"20 Hz 是块内动作输出频率。本轮图像推理请求的实测频率为 {final['requests']/final['seconds']:.3f} 次/秒，每次观测上传两幅图像，返回 50 步动作。\n\n"
    text+=('UE 在线初始搜网现在对 PSS、SSS 和 PBCH 导频候选进行盲搜，仍由 OAI 的 PBCH 极化译码和 CRC 接受 MIB。'
           '离线曾解出的漏检样本帧号 632 已由原生 C 实现复现。下表保留每轮失败请求。'
           '所有新增业务轮次使用 ACT060000、每块 50 步、JPEG90、20 Hz、500 ms 响应期限和 250 ms 实物输出间隔保护。\n\n'
           '| 实验 | 观测来源 | 实际秒数 | 收到/请求 | 双图均值 KiB | 平均 ms | 线性 P95 ms | 最慢成功 ms | 间隔超 250 ms 次数 |\n'
           '|---|---|---:|---:|---:|---:|---:|---:|---:|\n')
    text+='\n'.join(data_rows)+'\n\n'
    cold=data.get('al8_cold_starts',[])
    if cold:
        text+=f"纳入对照的当前配置完整启动共 {len(cold)} 次，UE 日志记录 PDU 接受 {sum(r['pdu_accepted'] for r in cold)} 次。其余启动没有建立会话。统计包含应用和专门断链试验的启动，排除了中断进程取原始采样的诊断轮次。样本来自调试过程。各轮编号和日志摘要见 live-results.json。\n\n"
    al8=[r for r in rows if r.get('announced_candidates_config')==[0,0,0,2,0]]
    if al8:
        text+='AL8 对照在相同空闲授权间隔下，将 UE 专用搜索空间的四个 AL4 改为两个 AL8 候选。两组各占最多 16 个 UE 专用候选 CCE。每次运行实际接收的 RRC SearchSpace 和 PBCH CRC 记录在 live-results.json。更大的聚合等级为每条控制信息分配更多 CCE，同时减少候选数量。该配置可在 TS 38.331 SearchSpace 中表达。\n\n'
        for r in al8:
            if r.get('status')!='complete':continue
            v=r['accepted_e2e_ms']
            text+=f"- {r['case']} 实测 {r['seconds']:.0f} 秒，{r['accepted']}/{r['requests']}，均值 {v['mean']:.1f} ms、P95 {v['p95']:.1f} ms，最长输出间隔 {r['output_gap_ms']['max']:.1f} ms。\n"
        text+='\n'
    if (HERE/'guard-stop-54.json').is_file():
        text+='第 54 轮在第 235 个请求前，基站保护心跳过期，基站应用先行停止。此前 234 个有效响应均值 143.8 ms、P95 175.4 ms，最后一次请求 503.4 ms 超时。UE 的 T310 到期发生在该超时后约 3.1 秒。改版将保护心跳的热写入移至 tmpfs，并在退出时保存终态；超时判定仍为 500 ms，电机输出间隔仍为 250 ms。跨用户可读性、心跳过期拒绝、日志轮换及重新搜网停止均有 Linux 测试。\n\n'
    for manual in sorted(HERE.glob('manual-shadow-*.json')):
        shell=json.loads(manual.read_bytes())
        result=next(r for r in rows if r['case']==shell['case'])
        if result.get('accepted_e2e_ms'):
            times=result['accepted_e2e_ms']
            text+=f"UE 普通终端入口的实时相机 shadow 为 {shell['case']}，{result['accepted']}/{result['requests']} 次，均值 {times['mean']:.1f} ms、P95 {times['p95']:.1f} ms，电机写入 {result['motors']}。图像可见性检查{'通过' if shell.get('visible') else '未通过'}。\n\n"
        elif 'No UE PDU session' in str(result.get('radio_failure')):
            text+=f"UE 终端运行 {shell['case']} 在无线冷启动窗口内未建立 PDU 会话，应用尚未启动，此轮没有图像时延样本。\n\n"
    if (HERE/'iq56-frequency.json').is_file():
        check=json.loads((HERE/'iq56-frequency.json').read_bytes())['cases']
        crc={case:[c['sfn_if_crc_pass'] for offset in sample['offsets'] for c in offset['best_candidates'] if c['crc_pass']] for case,sample in check.items()}
        text+=f"冷启动失败时，从正在搜网的 UE 截取了连续 20 ms 接收采样。独立解码器在 0、±15、±30 kHz 五个频偏假设下收到 {len(crc['lat56_onlinebuf'])} 个 CRC 有效的本小区广播块。相同方法在历史阳性样本解出帧号 {', '.join(map(str,crc['lat38_onlinebuf']))}，在基站关闭的非恒定背景样本中收到 {len(crc['lat32_post_background'])} 个有效广播块。单次采样不足以定位具体射频部件。\n\n"
    old=json.loads((APP/'latency_review/matched-latency.json').read_bytes())['cases']
    camera=next(r for r in old if r['case']=='lat20_x310match')
    text+=f"11 月 19 日新底座另有一次正常照明的实时相机 shadow，早于本次 UE 搜网修改。匹配 060000/50 的 {camera['seconds']:.0f} 秒内，{camera['accepted']}/{camera['requests']} 次响应，双图均值 {camera['jpeg_pair_bytes']['mean']/1024:.1f} KiB，端到端均值 {camera['accepted_e2e_ms']['mean']:.1f} ms、P95 {camera['accepted_e2e_ms']['p95']:.1f} ms，输出间隔超过 250 ms 共 {camera['gaps_over_250ms']} 次。\n\n"
    frag=sorted(HERE.glob('blind*-feedback.json'))
    if frag:
        text+='TCP 用户面抓包按每次 UE 观测的时窗检查可见的 DDS 分片反馈。\n\n'
        for p in frag:
            f=json.loads(p.read_bytes());c=f['counts']
            text+=f"- {f['case']} 共 {c['requests']} 个请求，{c.get('visible_nack_frag',0)} 次看到 NACK_FRAG，{c.get('later_visible_data_frag',0)} 次随后又看到 UE 发送 DATA_FRAG。\n"
        text+='\n抓包只保留包头，计数为可直接辨认的下界。对 blind47 的 463 次请求，基站用户面同机时钟测得相当于原始 JPEG 字节数的流前缀平均用 85.90 ms 到齐。全轮唯一超过 250 ms 的第 324 号响应中，基站推理 90.27 ms，全轮推理均值 9.02 ms。\n\n'
    text+=('同一 UE 单调时钟从观测开始计到动作块返回。replay 使用保存的双图和关节观测，包含实际 JPEG90 编码、5G 上传、基站推理和动作返回，省去相机采集。'
           'shadow 包含相机和关节读取。blind39 的两路图像接近全黑。各轮用户面路由、管理口包数、冷启动 PBCH CRC、实物保护超限次数和失败请求年龄见 live-results.json。'
           '本次所有新业务样本的电机命令数均为零。冷启动、业务时延和故障后恢复分别验收。\n\n'
           '旧底座另有一次相同 93,811 字节双图的真实 5G 回放，使用早期模型、10 步动作块和另一 TCP 端口。'
           '该次持续 612.18 秒，1052 个请求中收到 1051 个，成功响应均值 131.08 ms、P95 164.35 ms，最后一次 502.66 ms 超时。'
           '这组历史数据用于核对相同图像载荷下的量级。主对照使用模型及块长都匹配的 X310 现场演示。\n\n'
           '旧演示保存的 frame_000 双图编码后共 93,811 字节。另有 11 月 19 日开灯后现场同时采集的双相机原始像素和关节状态，'
           '输入文件 SHA-256 为 `9fc47c38e22a1f65d98cd1b9529cb778b4b1ba651a5cf21d040a936fd6b0de0d`，'
           '同一 JPEG90 编码器输出合计 125,557 字节。若使用此帧，结果单独标记为 recorded_fixture。'
           '11 月 20 日 20 ms 曝光相机复核，两图合计 11,036 字节，与两路光照不足的 shadow 一致。\n\n'
           '盲搜 UE 可执行文件 SHA-256 为 `5199439e09ed58c4097b56d35722c3c56c80fb358e8c7100605271da0fd4391d`，'
           '基站可执行文件为 `6190e36c59956c472e56f4e9b9c7b01c0dd3bae3e7e0327cf8a4302f5c4e56d7`。'
           'AL4 使用 OAI 原生 UE 专用搜索空间，在 RRC 信令上公布四个聚合等级 4 候选。'
           '上行 6–18 配置仍由链路自适应选择 MCS。完整射频一致性认证需另行测试。'
           '[TS 38.213 第 10 章](https://www.etsi.org/deliver/etsi_ts/138200_138299/138213/17.04.00_60/ts_138213v170400p.pdf) '
           '[TS 38.331 SearchSpace](https://www.etsi.org/deliver/etsi_ts/138300_138399/138331/18.01.00_60/ts_138331v180100p.pdf)\n\n'
           '在 UE 下用 `bash /home/kong/so101/on_dpdkrf_20261119/so101_5g.sh 060000 50` 启动默认 30 秒无运动 shadow。'
           '加 `--shadow-seconds 1200` 可运行 20 分钟。使用 Ctrl+C 停止本轮，控制器清理自己持有的应用与无线进程。\n\n'
           '需要回退时，先让本轮控制器正常退出，两台主机应用检出迁移前提交 `3b95c86c4f22e83277e779a7a97df98098b26d64`。'
           '在 UE 运行 `sudo -n python3 /home/kong/fix_oran/hardware_migration_20261113/private/so101-online-ssb-20261119-v2/install.py --plan-sha f8a12f7942195221c331e9e88cb09a2b914f34a683faad4dd2f8888179ef6b93 --execute --restore`。'
           '基站旧配置仍可选择。恢复旧启动器可在本机项目中运行 `python so101_migration_20261119/online_search/pdcch_config.py --restore`。\n')
    if (HERE/'recovery-proof.json').exists():
        proof=json.loads((HERE/'recovery-proof.json').read_bytes())['cases']
        text+='\n### 同小区断链与恢复\n\n'
        for r in proof:
            if r.get('outage_performed') is False:
                if r.get('phase')=='initial_attach':
                    text+=f"- {r['case']} 冷启动窗口内 PBCH CRC 通过 {r['cold_crc_count']} 次、PDU 会话接受 {r['pdu_accepts']} 次。未进入制造断链阶段。\n"
                else:text+=f"- {r['case']} 停发前连通性检查收到 {r['ping_received_before']} 个回包，试验按保护结束，未制造断链。\n"
                continue
            value=f"{r['seconds_from_restart_to_data']:.1f} 秒恢复用户面" if r['passed'] else '180 秒内未恢复用户面'
            profile='（当前两个 AL8 候选）' if r.get('ue_search_space_candidates')==[0,0,0,2,0] else ''
            text+=f"- {r['case']}{profile} 停发 {r['actual_off_seconds']:.1f} 秒，基站重启后{value}。\n"
        text+='\n11 月 20 日实际安装的 UE 二进制 SHA-256 为 `ee64cf51af3c9f515ab1385e96687b0a387b50e1cd5b44a726a67a401545febe`。已知 PCI 的重搜分支按原生 PBCH CRC 解码并检查目标 PCI，保留传统搜索回退。恢复期间沿用原 UE 进程，基站丢失旧上下文后重新完成 RRCSetup、安全和 DRB 配置。此次断链试验单独进行，没有启动机器人应用。恢复到前一冷启动版本时，先结束控制器，运行 `sudo -n python3 /home/kong/fix_oran/hardware_migration_20261113/private/so101-targeted-ssb-20261120/install.py --plan-sha 65d8bee0b2614d62259ad442181ed7b184d4ca4f8156b533a233d596599e8daf --execute --restore`，再配对两端先前应用版本 `bd1e60e9d976201b987c6cf8abb5c58179792f39`。若要进一步回退冷启动盲搜，按上一段执行。\n'
    text+='\n### 上行图像时延对照\n\n'
    text+='将单个 DDS 读端的分片反馈从 5 ms 延到 80 ms 后，51 次请求均值 272.5 ms、P95 342.5 ms。使用 BBR 的另一次冷启动中，真实 UE 套接字核实使用 BBR，26 次均值 262.0 ms、P95 300.1 ms，约 69 秒时 UE 开始重搜，保护终止了应用。两种设置均未纳入默认值。BBR 路由在应用退出时已复原。不同冷启动的无线状态会影响上述数值。\n\n'
    text+='OAI 原生调度器的 `ulsch_max_frame_inactivity` 决定空闲 UE 周期授权的间隔。实验分支将其从 0 对应的一个 TDD 周期（5 ms）改为 1 个无线帧（10 ms）。有待发数据或调度请求时仍可在下一可用时隙分配常规上行资源。该参数属于基站本地调度策略，空口上的 SR、BSR、HARQ 机制照常工作。[3GPP TS 38.321 §5.4.4–5.4.5](https://www.etsi.org/deliver/etsi_ts/138300_138399/138321/17.03.00_60/ts_138321v170300p.pdf) [OAI 上行空闲调度记录](https://gitlab.eurecom.fr/oai/openairinterface5g/-/merge_requests/2589)\n'
    text+='\n**运行配置及回退。** 单 UE、n78、30 kHz 子载波间隔、273 PRB，5 ms 周期含 5 个下行时隙、4 个上行时隙，混合时隙为 6 个下行、4 个灵活、4 个上行符号。实验调度器在上行启用低频侧资源掩码，UL MCS 在 6–18 间自适应。固定和腕部相机各 640×480，JPEG90，20 Hz，模型每次返回 50 步。需要对照 AL4 原配置时，使用同一 UE 命令并加 `--radio-profile so101_targeted_al4_ul6`。如需把基站启动器文件也彻底复原，先结束所有无线会话，在本机依次运行 `python so101_migration_20261119/online_recovery/idle_grants.py --control-al8 --restore`、`python so101_migration_20261119/online_recovery/idle_grants.py --restore`，再按前述冷启动回退步骤操作。单独回退应用时，两端使用同一配对提交。\n'
    report=HERE/'README.md';report.write_text(text,encoding='utf-8',newline='\n')
    marker='<!-- END SO101 ONLINE RESULTS -->'
    for path in (WORK/'MIGRATION_STATUS.md',WORK/'RADIO_RUNBOOK.md',APP/'overrides/MIGRATION_STATUS.md',APP/'latency_review/RESULTS_20261119.md'):
        old=path.read_text(encoding='utf-8')
        if old.startswith(title) and marker in old:old=old.split(marker,1)[1].lstrip('\n')
        path.write_text(text+'\n'+marker+'\n\n'+old,encoding='utf-8',newline='\n')
    path=WORK/'audit_resync_20261114/ACTIVE_STATE.json'
    state=json.loads(path.read_bytes());state.update(task='SO101 online blind UE acquisition and protected latency validation',
        ue_main_sha256='ee64cf51af3c9f515ab1385e96687b0a387b50e1cd5b44a726a67a401545febe',
        current_acceptance='Native online blind PBCH CRC, registration and real user plane verified. See case-specific workload, latency and gaps in online_search/live-results.json.',
        online_search_cases=[r['case'] for r in rows],next='Validate the representative illuminated camera and action gap before any later attended trial.')
    if (HERE/'recovery-proof.json').is_file():state['same_cell_recovery']=[{'case':r['case'],'passed':r['passed'],'recovery_seconds':r['seconds_from_restart_to_data']} for r in proof]
    if final:
        state['so101_long_run']={k:final[k] for k in ['case','seconds','accepted','requests','profile','recorded_fixture','jpeg_pair_bytes','accepted_e2e_ms','output_gap_ms','gaps_over_250ms','capture_audit','guards']}
        state['current_acceptance']='Online acquisition and a protected 20-minute image replay were demonstrated. Independent cold starts also failed before a PDU. See per-profile outage cases. Illuminated live-camera long-run acceptance remains pending. No robot actuation in this series.'
    path.write_text(json.dumps(state,indent=2)+'\n',newline='\n')
if __name__=='__main__':main()
