UL_BLER_SOURCE_FILES={
 str(ROOT/'ran/openair2/GNB_APP/gnb_config.c'):'8532a4eb8c978be6bb7ed814225d46342ad1db70b785523c3ef337b8f94f5f71',
 str(ROOT/'ran/openair2/GNB_APP/MACRLC_nr_paramdef.h'):'2480d1c4aac0019c9ccb6241155012a9e1b6eefeeb4420a4b106b2c9bbe76754',
 str(ROOT/'ran/openair2/LAYER2/NR_MAC_gNB/gNB_scheduler_ulsch_default_policies.c'):'c95961a0819d006c06d51c907aedad9039d411c874b65017dfe66a3bad995307'}

def _ul_mac_block(text):
    clean=re.sub(r'"(?:\\.|[^"\\])*"|/\*.*?\*/|//[^\n]*|\#[^\n]*',
                 lambda m:''.join('\n' if c=='\n' else ' ' for c in m[0]),text,flags=re.S)
    found=list(re.finditer(r'\bMACRLCs\s*=\s*\(\s*\{',clean))
    assert len(found)==1,'Exactly one MACRLCs list is required'
    match=found[0];opening=clean.rfind('{',match.start(),match.end());closing=clean.find('}',opening+1)
    assert closing>opening and '{' not in clean[opening+1:closing],'Nested MAC blocks unsupported'
    assert re.match(r'\s*\)\s*;',clean[closing+1:]),'Exactly one MAC instance is required'
    assert clean[:match.start()].count('{')==clean[:match.start()].count('}'),'MACRLCs must be top-level'
    assert re.findall(r'\bnum_cc\s*=\s*([0-9]+)\s*;',clean[opening+1:closing])==['1'],'Unexpected MAC carrier count'
    assert not re.search(r'\bdisable_harq\b',clean),'Refusing independent HARQ disabling config'
    return clean,opening,closing

def _ul_key(clean,opening,closing,key,required=True):
    matches=list(re.finditer(r'\b'+re.escape(key)+r'\b',clean))
    if not matches and not required:return None
    assert len(matches)==1 and opening<matches[0].start()<closing,'Missing, duplicate or misplaced '+key
    values=re.findall(r'\b'+re.escape(key)+r'\s*=\s*([0-9]+(?:\.[0-9]+)?)\s*;',clean[opening+1:closing])
    assert len(values)==1,'Malformed '+key
    return values[0]

def ul_bler_config_values(text):
    clean,opening,closing=_ul_mac_block(text)
    keys=('ul_bler_target_lower','ul_bler_target_upper','ul_min_mcs','ul_max_mcs','ul_harq_round_max')
    raw={key:_ul_key(clean,opening,closing,key) for key in keys}
    assert raw['ul_bler_target_lower'] in ('0.05','0.11') and raw['ul_bler_target_upper']=='0.15','Unexpected UL BLER thresholds'
    assert raw['ul_min_mcs']=='0' and raw['ul_max_mcs']=='28' and raw['ul_harq_round_max']=='4','Unexpected UL MCS/HARQ limits'
    return {k:(float(v) if 'bler' in k else int(v)) for k,v in raw.items()}

def configure_ul_bler_target_lower(text,value):
    if value is None:return text
    assert type(value) is float and value in (0.05,0.11),'Unsupported UL BLER lower threshold'
    clean,opening,closing=_ul_mac_block(text)
    assert _ul_key(clean,opening,closing,'ul_max_mcs')=='28','Expected existing UL max28'
    for key in ('ul_bler_target_lower','ul_bler_target_upper','ul_min_mcs','ul_harq_round_max'):
        assert _ul_key(clean,opening,closing,key,False) is None,'Expected reviewed implicit default for '+key
    addition='\n  ul_bler_target_lower = '+format(value,'.2f')+';\n  ul_bler_target_upper = 0.15;\n  ul_min_mcs = 0;\n  ul_harq_round_max = 4;'
    changed=text[:opening+1]+addition+text[opening+1:]
    assert changed[:opening+1]+changed[opening+1+len(addition):]==text,'Unexpected config changes'
    assert ul_bler_config_values(changed)['ul_bler_target_lower']==value
    return changed

def bind_ul_bler_target_lower(manifest,config,value):
    assert type(value) is float and value in (0.05,0.11) and manifest['role']=='gnb'
    assert manifest['experiment_options'].get('gnb_ul_outcome_diag') is True,'UL BLER comparison needs registered diagnostic'
    config=Path(config);work=config.parent
    assert config.name=='run.conf' and work.parent==ROOT/'private' and re.fullmatch('[A-Za-z0-9_-]+',work.name)
    assert not config.is_symlink() and config.resolve()==config
    command=manifest['command']
    assert command[:2]==['taskset','-c'] and command[3]==str(MAIN)
    assert command.count('-O')==1 and command[command.index('-O')+1]==str(config),'Wrong effective config path'
    forbidden=('ul_bler','ul-bler','ul_min_mcs','ul_max_mcs','ul_harq_round_max','disable-harq','disable_harq','--MACRLCs','--phy-test')
    assert not any(any(k in a for k in forbidden) for a in command),'Conflicting native UL override'
    raw=config.read_bytes();digest=hashlib.sha256(raw).hexdigest()
    assert manifest['files'][str(config)]==digest and manifest['files'][str(MAIN)]==EXPECTED_MAIN_SHA256
    values=ul_bler_config_values(raw.decode());assert values['ul_bler_target_lower']==value
    for name,expected in UL_BLER_SOURCE_FILES.items():
        p=Path(name);assert p.resolve()==p and not p.is_symlink() and sha(p)==expected,'Native configuration loader changed'
    binding={'schema':1,'case':work.name,'config_path':str(config),'config_sha256':digest,'MACRLC_index':0,
             'effective_config':values,'main_sha256':EXPECTED_MAIN_SHA256,'native_parser_files':dict(UL_BLER_SOURCE_FILES),
             'mcs_limit_scope':'Configured maximum28; the native modulation-table maximum can be lower (current table1 caps at27)',
             'proof':'Registered native main, exact single-MAC config and standard TYPE_DOUBLE loader; real CRC and HARQ unchanged'}
    manifest['experiment_options']['ul_bler_target_lower']=value
    manifest['ul_bler_target_diagnostic']=binding
    return binding

def verify_ul_bler_config(root,work,manifest,actual_argv,prior):
    value=manifest.get('experiment_options',{}).get('ul_bler_target_lower')
    if value is None:return None
    assert Path(root)==ROOT and prior['state_verified'] is True and prior['executable_sha256']==EXPECTED_MAIN_SHA256
    assert actual_argv==manifest['command'][3:],'Actual UL config-loading argv mismatch'
    expected=manifest['ul_bler_target_diagnostic']
    shadow={**manifest,'experiment_options':dict(manifest['experiment_options'])}
    observed=bind_ul_bler_target_lower(shadow,Path(work)/'run.conf',value)
    assert observed==expected,'UL BLER configuration changed after launch'
    return {'state_verified':True,'requested':value,'observed_config':observed,
            'proof':'Strict process/argv identity plus native parser provenance and SHA-bound run.conf; no invented BLER measurement'}
