"""Sanitized source audit, not a throughput prediction or radio action."""
from pathlib import Path
import json,re,math

here=Path(__file__).resolve().parent
tables={}
for role in ('gnb','vendor_gnb'):
    source=(here/('link_adaptation_'+role)/'openair2/LAYER2/NR_MAC_COMMON/nr_mac_common.c').read_text(encoding='utf-8')
    raw=re.search(r'Table_51311\[32\]\[2\]\s*=\s*\{(.*?)\};',source,re.S)[1]
    tables[role]=[list(map(int,p)) for p in re.findall(r'\{\s*(\d+)\s*,\s*(\d+)\s*\}',raw)]
assert tables['gnb']==tables['vendor_gnb'] and len(tables['gnb'])==32
report={
 'scope':'Read-only actual own/supplier gNB sources and persistent configurations. Historical supplier temporary launch configuration is not available.',
 'source_manifests':['link_adaptation_gnb/manifest.json','link_adaptation_vendor_gnb/manifest.json'],
 'defaults_both':{'dl_min_mcs':0,'dl_max_mcs':28,'dl_bler_target_lower':0.05,'dl_bler_target_upper':0.15,'dl_harq_round_max':4,'update_interval_frames':10,'minimum_update_interval_ms':100,'ema_old_weight':0.9,'initial_mcs':0,'initial_bler':0.1},
 'actual_configs':{'own_stride139':'Only dl_min_mcs=0 and ul_max_mcs=28 are overridden; DL upper/BLER/HARQ defaults apply.','supplier_persistent':'ul_max_mcs=28; no DL upper/BLER/HARQ overrides.'},
 'algorithm':'Vendor combined get_mcs_from_bler and current update_bler_stats + nr_adapt_mcs_from_bler use equivalent numerical rules for valid min<=max. After >=10 frames with a schedulable new-TB candidate, windowBLER=delta_round1/delta_round0 (or prior if empty), EMA=.9*old+.1*window. Increase one if EMA<.05 and count>3; decrease one if EMA>.15 or count<=3; otherwise hold. Current adds explicit final max clamp. HARQ retransmissions retain original MCS/TBS. This is not an SINR-offset OLLA controller.',
 'structural_difference':'Current scheduler factors default MCS selection into a policy callback (main.c:502 assigns nr_dl_mcs_select_default). Supplier scheduler contains a later optional AI mcs override at dlsch.c:707; historical excerpts do not prove its activation. No evidence that the numeric default BLER rule itself regressed.',
 'config_only_candidate':{'location':'MACRLCs sole list element','setting':'dl_max_mcs = 20;','registry':'MACRLC_nr_paramdef.h:40,106','parser':'gnb_config.c:1719','effective_cap':'gNB_scheduler_dlsch.c:476,555','selection':'gNB_scheduler_dlsch_default_policies.c:145-171','preserve':['dl_min_mcs=0','BLER .05/.15','HARQ4','RF and PHY settings','TCP algorithm','trace stride'], 'verification':'Saved run.conf and manifest option; HARQ trace new RV0 MCS<=20; no forced constant MCS or HARQ disabling.'},
 'mcs_table0':{str(i):{'qm':tables['gnb'][i][0],'target_rate_x10240':tables['gnb'][i][1]} for i in range(17,23)},
 'table0_all32_entries_identical':True,
 'mcs20_to21':'Both 64QAM. Target code rate rises 567/1024 to 616/1024 (+8.64%); no modulation-order transition at 21.',
 'cliff_mechanism_inference':{'example_only':'If prior EMA=.04 and next measured window BLER=1, EMA=.136 remains below upper .15, allowing another bad window; second becomes .2224 and triggers backoff. Slow decay can then lower below20. This is a possible exploration/recovery cost, not a reconstructed exact case timeline.','ema_time_constant_ms_if_updates_every100ms':-100/math.log(.9),'limit':'Actual first retransmissions can cross the 100ms counting windows, and updates occur only with eligible candidates. Do not treat per-MCS sampled CRC rates as exact controller window BLER.'},
 'runtime_evidence_parent':'stride139 MCS21 RV0 104/105 failed; cubic140 115/116 failed. However cap142 max20/8 iterations achieved92.937279Mbps with908TCP retransmissions: cap20 is not a demonstrated stable throughput improvement.',
 'next_validation':'Compare first-RV success and same-MCS/TBS/slot, not total throughput alone. PHY identified disproportionate odd-frame slot0 errors at MCS19/20; a global MCS cap does not fix this separate phase-conditioned failure.',
 'no_changes':'No production code/configuration or radio state changed by this audit.'
}
(here/'link_adaptation_cap20_audit.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
print(json.dumps({'saved':'link_adaptation_cap20_audit.json','all32_table_entries_identical':True,'mcs20':tables['gnb'][20],'mcs21':tables['gnb'][21]}))
