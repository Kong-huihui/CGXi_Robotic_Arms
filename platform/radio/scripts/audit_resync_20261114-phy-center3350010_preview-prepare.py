"""Generate a local-only review patch; never write workspace launchers or use SSH."""
from pathlib import Path
import difflib, hashlib, json

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
FILES = ('rf_channel_plan.py', 'verify_ue_control.py', 'run_iq_inspection.py')
NEW = 'n78-100mhz-center3350010-20261116'

def sha(data): return hashlib.sha256(data).hexdigest()
def replace(text, old, new):
    assert text.count(old) == 1, old
    return text.replace(old, new, 1)

def main():
    baseline = HERE / 'baseline'; preview = HERE / 'preview'
    baseline.mkdir(exist_ok=True); preview.mkdir(exist_ok=True)
    patch = ''; records = {}
    for name in FILES:
        raw = (ROOT/name).read_bytes(); original = raw.decode().replace('\r\n', '\n')
        text = original
        if name == 'rf_channel_plan.py':
            text = replace(text, 'Fixed in-band n78/100MHz plan; translate all frequency anchors together.',
                'Reviewed n78 frequency plans; the default translates all anchors together.')
            text = replace(text, 'edge620kHz below n78. A1.44MHz translation keeps relative SSB/PRB geometry.',
                'edge620kHz below n78. The default1.44MHz translation keeps relative geometry.\n'
                'The explicit3350.01MHz alternative keeps SSB fixed and changes that geometry.')
            text = replace(text, "NAMES=(NAME,'n78-80mhz-334938-20261114')",
                "CENTER_3350010='"+NEW+"'\nNAMES=(NAME,'n78-80mhz-334938-20261114',CENTER_3350010)")
            text = replace(text, 'NAMES[1]:(LEGACY_NOMINAL,80000000,217,620688,623232,1152,16499)}',
                'NAMES[1]:(LEGACY_NOMINAL,80000000,217,620688,623232,1152,16499),\n'
                '       CENTER_3350010:(3350010000,100000000,273,620058,623328,1515,1099)}')
            text = replace(text, "    return {'name':name,'band':78", "    result={'name':name,'band':78")
            anchor = "            'scope':'Frequency/resource placement only; RF EVM/ACLR and conformance are not measured'}"
            text = replace(text, anchor, anchor+'''
    if name==CENTER_3350010:
        # TS38.211 4.4.4.2: FR1 offsetToPointA/kSSB use the 15kHz grid.
        # This intentionally changes SSB-relative geometry; it is not a pure LO translation.
        offset_to_point_a=((ssb_arfcn-point_arfcn)//2//12-10)*2
        k_ssb=(ssb_arfcn-point_arfcn)%24
        first_carrier_offset=4096-prbs*12//2
        assert nominal%30000==0 and k_ssb%2==0
        assert (offset_to_point_a,k_ssb,ssb_start)==(252,6,1515)
        assert ssb_start==offset_to_point_a*6+k_ssb//2
        assert 0<=ssb_start and ssb_start+240<=prbs*12
        assert nominal-bw//2<=point-15000 and point+(prbs*12-1)*30000+15000<=nominal+bw//2
        result.update(offset_to_point_a=offset_to_point_a,k_ssb=k_ssb,
            first_carrier_offset=first_carrier_offset,
            ssb_fft_bin=(first_carrier_offset+ssb_start)%4096,
            comparison_scope='SSB stays3349.92MHz; LO/PointA move-810kHz versus current100MHz. SSB covers21PRB; possible left/right PDSCH selection changes. Hardware passband unknown.')
    return result
''')
        elif name == 'verify_ue_control.py':
            text = replace(text, 'nominal_hz in (3349380000,3350820000)',
                'nominal_hz in (3349380000,3350820000,3350010000)')
        else:
            text = replace(text, 'from rf_channel_plan import NAME,NAMES,values',
                'from rf_channel_plan import NAME,values\n\n'
                '# Registered scratch probe binaries support only these two plans.\n'
                '# A new radio plan must not silently expand their CLI or binary proof.\n'
                "IQ_PROBE_PLANS=(NAME,'n78-80mhz-334938-20261114')")
            text = replace(text, "p.add_argument('case');p.add_argument('--rf-plan',choices=NAMES,default=NAME)",
                "p.add_argument('case');p.add_argument('--rf-plan',choices=IQ_PROBE_PLANS,default=NAME)")
        (baseline/name).write_text(original, encoding='utf-8', newline='\n')
        (preview/name).write_text(text, encoding='utf-8', newline='\n')
        patch += ''.join(difflib.unified_diff(original.splitlines(True), text.splitlines(True),
                                            fromfile='a/'+name,tofile='b/'+name))
        records[name]={'root_bytes_sha256':sha(raw),'baseline_lf_sha256':sha(original.encode()),
                       'preview_lf_sha256':sha(text.encode())}
    patchfile=HERE/'center3350010.patch';patchfile.write_text(patch,encoding='utf-8',newline='\n')
    inspected=('radio_session.py','platform_control.py','run_link_trial.py','run_communication_profile.py',
        'run_controlled_case.py','recovery_probe.py','ue_software_fo.py','ue_sync_iq_gain.py',
        'ue_prach_linear_amp.py','ue_fo_phase_continuous.py','verify_gnb_rx_burst.py')
    receipt={'schema':1,'status':'LOCAL_PREVIEW_NOT_APPLIED','plan':NEW,'patch':str(patchfile.relative_to(ROOT)),
        'patch_sha256':sha(patch.encode()),'files':records,
        'inspected_unmodified':{name:sha((ROOT/name).read_bytes()) for name in inspected},
        'defaults_unchanged':True,'wireless_binary_or_registry_hashes_changed':False,
        'helper_hash_note':'rf_channel_plan helper SHA changes if applied; new runs must bind the new helper. Historical manifest hashes must not be rewritten.',
        'scope':'Ordinary owned gNB/UE plan plus existing reliable-control/softwareFO gates. Existing compiled IQ probes explicitly retain their two-plan scope.',
        'limitations':['No RF/SSH/deployment; no hardware passband or regulatory authorization inferred.',
            'SSB relative position changes: old RB124..143, new RB126..146. SSB-only free-block tie can select left126 versus old right129; other VRB occupancy may change allocation.',
            'No claim of improved signal quality, throughput, or complete RF conformance.'],
        'primary_sources':[
            {'title':'TS38.104: 5.2 band; 5.3.2 PRBs; 5.3.3 guards; 5.4.2 ARFCN; 5.4.3 GSCN','url':'https://www.etsi.org/deliver/etsi_TS/138100_138199/138104/17.14.00_60/ts_138104v171400p.pdf'},
            {'title':'TS38.211 4.4.4.2 Point A and FR1 grid','url':'https://www.etsi.org/deliver/etsi_ts/138200_138299/138211/17.10.00_60/ts_138211v171000p.pdf'},
            {'title':'TS38.213 Table13-4 index12: 48RB, 1symbol, offset16','url':'https://www.etsi.org/deliver/etsi_ts/138200_138299/138213/17.09.00_60/ts_138213v170900p.pdf'}]}
    (HERE/'delivery.json').write_text(json.dumps(receipt,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'patch_sha256':receipt['patch_sha256'],'changed_preview_files':list(records)}))

if __name__=='__main__': main()
