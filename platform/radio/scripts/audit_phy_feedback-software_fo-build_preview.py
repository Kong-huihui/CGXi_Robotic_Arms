"""Generate reviewable launcher diffs in this directory. Never edit root launchers."""
import argparse
import difflib
import hashlib
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def replace_once(text, old, new):
    assert text.count(old) == 1, (old, text.count(old))
    return text.replace(old, new, 1)


def transform(name, text):
    if name in ('radio_session.py', 'platform_control.py'):
        text = replace_once(text, "p.add_argument('--cont-fo-comp',type=int,choices=[0,1],default=0)",
            "p.add_argument('--cont-fo-comp',type=int,choices=[0,1],default=0)\n"
            "p.add_argument('--ue-software-fo',action='store_true',help='Controlled own-main software FO1; requires cont-fo-comp1 and fixed RX1')")
        text = replace_once(text, '\nif a.ue_control_reliable:\n',
            "\nif a.ue_software_fo:\n from ue_software_fo import validate_cli\n validate_cli(a,platform="
            + str(name == 'platform_control.py') + ")\nif a.ue_control_reliable:\n")
        matched = re.findall(r'\nif a\.ue_control_reliable:\n([^\n]+)', text)
        assert len(matched) == 1 and matched[0].count('and not a.cont_fo_comp') == 1
        text = replace_once(text, matched[0], matched[0].replace('and not a.cont_fo_comp', 'and (not a.cont_fo_comp or a.ue_software_fo)'))
    if name == 'radio_session.py':
        text = replace_once(text, "if a.ue_ldpc_input_shift is not None:\n manifest['experiment_options']",
            "if a.ue_software_fo:\n from ue_software_fo import launch_binding,process_binding\n"
            " manifest['experiment_options']['ue_software_fo']=True\n"
            " manifest['ue_software_fo']=launch_binding(root,work,manifest)\n"
            "if a.ue_ldpc_input_shift is not None:\n manifest['experiment_options']")
        text = replace_once(text, "  (work/'supervisor.pid').write_text(str(os.getpid()))\n",
            "  (work/'supervisor.pid').write_text(str(os.getpid()))\n"
            "  if a.ue_software_fo:\n"
            "   manifest['ue_software_fo'].update(process_binding(proc.pid,out))\n"
            "   (work/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\\n')\n")
    elif name == 'platform_control.py':
        needle = "   if role=='ue' and a.cont_fo_comp: command=command.replace(' > ',f' --cont-fo-comp {a.cont_fo_comp} > ',1)\n"
        text = replace_once(text, needle, needle + "   if role=='ue' and a.ue_software_fo: command=command.replace(' > ',' --ue-software-fo > ',1)\n")
    elif name == 'verify_ue_control.py':
        text = replace_once(text,
            "    assert '--cont-fo-comp' not in command,'Continuous FO needs its own explicit verification mode'\n"
            "    text=(work/'radio.log').read_text(errors='replace')\n"
            "    result=verify(text,option('--ue-rxgain'),option('--ue-txgain'))\n",
            "    text=(work/'radio.log').read_text(errors='replace')\n"
            "    if manifest.get('experiment_options',{}).get('ue_software_fo'):\n"
            "        from ue_software_fo import verify_live as verify_software_fo_live\n"
            "        result=verify_software_fo_live(root,work,manifest,text,verify)\n"
            "    else:\n"
            "        assert '--cont-fo-comp' not in command,'Continuous FO needs its own explicit verification mode'\n"
            "        result=verify(text,option('--ue-rxgain'),option('--ue-txgain'))\n")
    compile(text, name, 'exec')
    return text


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-directory', type=Path, default=ROOT)
    parser.add_argument('--output-name', default='preview-current')
    args = parser.parse_args()
    assert Path(args.output_name).name == args.output_name
    out = HERE / args.output_name
    out.mkdir(exist_ok=True)
    proof = {}
    for name in ('radio_session.py', 'platform_control.py', 'verify_ue_control.py'):
        path = args.source_directory / name
        old = path.read_text(encoding='utf8')
        new = transform(name, old)
        (out / name).write_text(new, encoding='utf8')
        (out / (name + '.patch')).write_text(''.join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), fromfile=name, tofile=name)), encoding='utf8')
        proof[name] = {'source': str(path.resolve()), 'before_sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                       'after_sha256': hashlib.sha256((out / name).read_bytes()).hexdigest()}
    (out / 'source-hashes.json').write_text(json.dumps(proof, indent=2) + '\n')
    print(json.dumps({'output': str(out), 'changed_root_files': False, 'syntax_passed': list(proof)}))
