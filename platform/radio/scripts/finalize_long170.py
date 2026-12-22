"""Finalize the report only from a complete long run and passed postflight."""
from pathlib import Path
import hashlib
import json
import runpy

def read(path):return json.loads(Path(path).read_text(encoding='utf-8'))
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()

base=Path('evidence/long170-tcp')
d=read(base/'result.json');w=read(base/'receiver-windows.json')
outcome=read('evidence/long170-control/outcome.json')
post=read('audit_timing/final_postflight/long170-result.json')
assert d['name']=='long170-tcp' and d['direction']=='dl' and d['protocol']=='TCP'
assert d['congestion']=='bbr' and d['streams']==1 and d['requested_seconds']==1200
assert d['full_window'] is True and d['error'] is None and d['client_exit']==0
assert outcome['cleanup']=='owned_supervisors_exited' and outcome['upf_buffer']=='restored_original_getter'
assert post['status']=='passed' and post['case']=='long170'
assert w['case']=='long170' and w['source_sha256']==sha(base/'client.json')
private=Path('private_snapshots/recent/long170')
gm=read(private/'gnb/manifest.json');um=read(private/'ue/manifest.json')
rlc=read(private/'gnb/rlc-poll-verification.json')
pdcp=read(private/'ue/pdcp-verification.json')
control=read(private/'ue/control-verification.json')
assert gm['experiment_options']['dl_max_mcs']==19 and gm['experiment_options']['gnb_rlc_poll_highest'] is True
assert gm['env']['OAI_RLC_POLL_HIGHEST_SN']=='1'
assert rlc['case']=='long170' and rlc['state_verified'] is True and rlc['expected']['selection']=='highest_wait_sn'
assert pdcp['case']=='long170' and pdcp['state_verified'] is True and pdcp['observed_ms']==100
assert pdcp['pid']==um['pdcp_verification']['pid'] and pdcp['start_ticks']==um['pdcp_verification']['start_ticks']
assert control['case']=='long170' and control['state_verified'] is True and control['mode']=='software-FO1-fixedRX1'
assert control['observed_rx_shifts']==[1] and control['software_fo_launch_verification']['actual_argv_and_environment_verified'] is True
minutes=w['successive_60_interval_windows'];assert len(minutes)==20
assert all(59.5<=x['seconds']<=60.5 for x in minutes)
above=sum(x['receiver_mbps']>100 for x in minutes)
rolling=w['minimum_rolling_60_interval_window']['receiver_mbps']
record={'case':'long170','receiver_mbps':d['receiver_mbps'],'seconds':d['receiver']['seconds'],
        'full_window':True,'direction':'dl','streams':1,'congestion':'bbr',
        'tcp_retransmits':d['sender']['retransmits'],'minutes_above_100':above,'minute_count':20,
        'minimum_nonoverlap_minute_mbps':min(x['receiver_mbps'] for x in minutes),
        'minimum_rolling_60_mbps':rolling,'average_above_100':d['receiver_mbps']>100,
        'final_minus_interval_bytes':w['final_minus_interval_bytes'],
        'profile_verified':{'software_fo':1,'fixed_rx_shift':1,'dl_max_mcs':19,'pdcp_reordering_ms':100,'rlc_highest_wait_sn':True},
        'postflight_passed':True,'no_radio_restart':True,
        'source_sha256':{str(p):sha(p) for p in [base/'result.json',base/'client.json',base/'receiver-windows.json',Path('audit_timing/final_postflight/long170-result.json'),private/'gnb/manifest.json',private/'ue/manifest.json',private/'gnb/rlc-poll-verification.json',private/'ue/pdcp-verification.json',private/'ue/control-verification.json']}}
Path('evidence/FINAL_VALIDATION.json').write_text(json.dumps(record,indent=2)+'\n',encoding='utf-8')
note=(f"最终long170以明确PDCP100、MCS19、RLC最高等待SN和单流BBR，完成{d['receiver']['seconds']:.6f}秒连续真实空口下行，"
      f"平均{d['receiver_mbps']:.6f}Mbps，TCP重传{d['sender']['retransmits']}次。20个一分钟窗口中{above}个超过100Mbps，"
      f"最低不重叠一分钟{record['minimum_nonoverlap_minute_mbps']:.6f}Mbps，最低滚动60秒{rolling:.6f}Mbps。"
      "本轮没有重启拼接。只读收尾核验通过：两端无线及监督进程已结束，RT预算与记录的governor恢复，UPF同一socket接收缓冲getter恢复212992，主程序/adapter/lower哈希匹配。"
      "此为二十分钟验收证据，不是长期无人值守或自动重同步可用性保证。")
p=Path('MIGRATION_STATUS.md');s=p.read_text(encoding='utf-8');lines=s.splitlines()
lines[0]='# 2026-11-13 光口射频迁移进度（最终二十分钟实测完成）'
s='\n'.join(lines)+'\n'
if note not in s:s=s.replace('\n\n','\n\n'+note+'\n\n',1)
p.write_text(s,encoding='utf-8',newline='\n')
runpy.run_path('make_final_report.py',run_name='__main__')
p=Path('EIGHT_HOUR_REPORT.md');s=p.read_text(encoding='utf-8')
s=s.replace('\n\n','\n\n'+note+'\n\n',1)
s+='\n重同步限制：失败172在PDCP配置生效前经历PBCH失败、T310/IDLE及零PointA派生的49.14MHz错误请求，随后有界退出。该路径缺陷已定位并保全证据，未在最终验收二进制中临时修改；不能声称无人值守自动恢复已经通过。\n'
p.write_text(s,encoding='utf-8',newline='\n')
p=Path('ACTIVE_EXPERIMENT_STATE.json');state=read(p)
state.update(radio_current='long170 complete; ownedradios/supervisorsabsent; postflightpassed',
             last_result=record,next='Final Git checkpoint and handoff; no further RF experiments in this eight-hour window',
             backup_needed=['final20minute evidence andpostflight'])
p.write_text(json.dumps(state,ensure_ascii=False,indent=2)+'\n',encoding='utf-8',newline='\n')
p=Path('commit_checkpoint_checked.py');s=p.read_text(encoding='utf-8').replace('Record CUBIC and PDCP comparisons with separate uplink result','Record twenty-minute RF validation and verified cleanup')
p.write_text(s,encoding='utf-8',newline='\n')
print(json.dumps(record,ensure_ascii=False))
