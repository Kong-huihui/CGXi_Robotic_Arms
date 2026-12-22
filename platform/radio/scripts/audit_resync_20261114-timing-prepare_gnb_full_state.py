"""Extract exact gNB control ABI, compute/check offsets, emit GET-only probe assets.

Local only: does not connect, compile production or send control messages.
"""
from pathlib import Path
import ctypes,hashlib,json,re
ROOT=Path(__file__).resolve().parents[2]
OUT=Path(__file__).resolve().parent/'gnb_full_state'
SOURCE=ROOT/'audit_timing/mbuf_reuse/current_source/drv_if.c'
text=SOURCE.read_text(encoding='utf-8');struct=text[text.index('typedef struct'):text.index('} PC_MSG_SET_HW;')+len('} PC_MSG_SET_HW;')]
fields=[]
types={'uint32_t':ctypes.c_uint32,'int32_t':ctypes.c_int32,'uint64_t':ctypes.c_uint64,'int64_t':ctypes.c_int64,'uint8_t':ctypes.c_uint8}
for line in struct.splitlines():
    line=line.split('//')[0].strip()
    if not line or line in ('typedef struct','{','} PC_MSG_SET_HW;'):continue
    m=re.fullmatch(r'(u?int(?:8|32|64)_t)\s+(\w+)(?:\[([0-9 *+]+)\])?;',line);assert m,line
    kind,name,count=m.groups();n=eval(count,{'__builtins__':{}},{}) if count else 1
    fields.append((name,types[kind]*n if count else types[kind]))
class Control(ctypes.Structure):_fields_=fields
size=ctypes.sizeof(Control);offsets={n:getattr(Control,n).offset for n,_ in fields}
assert size<=2048 and offsets['tail']+4==size
OUT.mkdir(exist_ok=True)
checks='\n'.join(f'_Static_assert(offsetof(PC_MSG_SET_HW,{n})=={o},"{n} ABI offset");' for n,o in offsets.items())
header='#ifndef GNB_CONTROL_STATE_ABI_H\n#define GNB_CONTROL_STATE_ABI_H\n#include <stdint.h>\n#include <stddef.h>\n'+struct+'\n'+checks+f'\n_Static_assert(sizeof(PC_MSG_SET_HW)=={size},"gNB control ABI size");\n#endif\n'
(OUT/'gnb_control_state_abi.h').write_text(header,encoding='utf-8',newline='\n')
semantics={
'deviceSleep':'SET encoding high8=51, low16 seconds until device sleep. GET is reported raw; no undocumented residual-timer interpretation.',
'clockMode':'Read-only:31 high-precision,51 broad-range.',
'dataRate':'58=8x,54=4x,52=2x,51=1x; report raw value, do not SET.',
'rfCaliMode':'51 automatic,31 always off,91 always on; source says automatic recalibrates for frequency change >200MHz.',
'oscAutoAdjMode':'SET encoding high8=51,low16 mode:3581 GPS,3582 trigger-in,3583 auto GPS/trigger; other disables automatic correction. Report raw plus low16.',
'trigInMode':'SET encoding high8=51;0 free-running,1 trigger-in,2 GPS.',
'rebootHw':'Only SET magic0x69542918 requests RF-board restart; GET probe always zero.',
'saveDefault':'SET value51 writes configuration to hardware FLASH; GET probe always zero.',
'txFreq/rxFreq':'int64 Hz; values >1MHz effective when write enabled; GET probe always zero.'}
report={'source':str(SOURCE.relative_to(ROOT)),'source_sha256':hashlib.sha256(SOURCE.read_bytes()).hexdigest(),'struct_sha256':hashlib.sha256(struct.encode()).hexdigest(),'size':size,'offsets':offsets,'abi':'Exact fixed-width original struct, x86_64 natural alignment; generated C static_asserts must pass native compilation before use.','semantics':semantics,'limitations':['No named debugMode/normal51/radioKeepAlive/PA/TDD/loopback field exists in this gNB control message.','Reserved words are not interpreted.','A cached getter is not a fresh complete GET.','onCmdSetHw queues exactly one application request but existing DPDK GET callback may retry; timeout is not negative hardware-state proof.'],'restart_review':{'entry':'migration_request_rf_restart','queue_empty_guard':True,'board_guard':'boardId4 and hwVersion82605; wrapper additionally FPGA20260907','body':'zeroed ctrl_msgInit envelope, writeEnable1251, rebootHw magic only; ctrl_msgSend sets ethType2222.','retry':'Callback checks reboot magic and returns NULL instead of retry.','no_persistent_write':True,'no_host_reboot':True,'outcome_limit':'Return0 proves enqueued only. Fresh GET, IQ and ordinary UE/gNB access must validate resulting state; epoch reset is not guaranteed.','probe_invocations':0}}
(OUT/'abi-and-semantics.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8',newline='\n')
print(json.dumps({'size':size,'key_offsets':{k:offsets[k] for k in ('deviceSleep','clockMode','dataRate','rfCaliMode','oscAutoAdjMode','txFreq','tail')},'output':str(OUT),'network':False}))
