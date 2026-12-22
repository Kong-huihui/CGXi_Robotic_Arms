"""Explain a preserved failed run; never retries or changes execution gates."""
import json
from pathlib import Path

def describe(root,case,returncode):
    folder=Path(root)/'so101_migration_20261119/evidence'/case
    result_file=folder/'application-result.json'
    lines=[f'SO101 本轮未通过（退出码 {returncode}），不会自动重试或执行后续动作。']
    try:
        result=json.loads(result_file.read_text())
        controller=result.get('controller') or {}
        cause=controller.get('error') or (result.get('ue_session') or {}).get('error') or result.get('acceptance_error') or result.get('error') or '未取得详细错误'
        lines.append('具体原因：'+cause)
        if controller and ('TimeoutError: timed out' in cause or 'ROS inference response timed out' in cause):
            lines.append('图像请求未在 500 ms 响应期限内完成；该期限包含传输、排队、解码、推理和动作返回，不只是推理耗时。')
        if controller:
            lines.append(f"阶段：{controller.get('mode','unknown')}；已收响应 {controller.get('responses',0)}/{controller.get('requests',0)}；电机命令 {controller.get('motor_commands_sent','unknown')}。")
            attempts_file=folder/'ue-controller-attempts.json'
            if attempts_file.is_file():
                attempts=json.loads(attempts_file.read_bytes()) or []
                times=[a['e2e_ms'] for a in attempts if a.get('accepted') and isinstance(a.get('e2e_ms'),(int,float))]
                if times:
                    lines.append(f"已收到的 {len(times)} 次响应平均 {sum(times)/len(times):.1f} ms，最慢 {max(times):.1f} ms。")
                if attempts and not attempts[-1].get('accepted'):
                    last=attempts[-1]
                    end=last.get('failed_ns') or last.get('received_ns')
                    if end and last.get('capture_ns'):
                        lines.append(f"最后一次请求从观测开始到报错经过 {(end-last['capture_ns'])/1e6:.1f} ms。")
        if result.get('cleanup')!={'ue':'stopped','gnb':'stopped'}:
            lines.append('应用清理状态未全部确认，请先查看结果文件。')
    except (OSError,ValueError):
        lines.append('应用结果尚未生成，请查看无线控制日志。')
    lines.append('详细结果：'+str(result_file))
    lines.append('无线控制结果：'+str(Path(root)/'evidence'/(case+'-control')/'outcome.json'))
    return '\n'.join(lines)
