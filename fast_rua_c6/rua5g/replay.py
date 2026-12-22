"""Send recorded C6 images with recorded observations. Never execute any returned code."""
import json,os,time,sys
from pathlib import Path
import cv2
import general_task as g
from transport import LOCAL_PORT,MODEL

def main():
    if int(os.environ["RUA_PORT"])!=LOCAL_PORT:raise ValueError('Wrong inference path')
    client=g.DFlashClient(LOCAL_PORT,model=MODEL)
    d=g.ROOT/'.isaacsim-local/check/rua-primitive.ng81w4y5'
    rows=[json.loads(t) for t in (d/'agent-events.jsonl').read_text().splitlines()]
    frames=[json.loads(t) for t in (d/'camera-times.jsonl').read_text().splitlines() if t]
    video=cv2.VideoCapture(str(d/'dual-rgb.mp4'))
    prompt=rows[0]['prompt']
    messages=[dict(role='system',content=g.system_with_grasp_skill(track_cubes=True)),dict(role='user',content='Task: '+prompt)]
    n=0
    try:
        for row in rows:
            if row['event']=='tool_result':
                messages.append(dict(role='tool',tool_call_id=row['call_id'],content=row['text'][:4500] or '(empty)'))
            if row['event']!='decision':continue
            t=row['time']-row['seconds']
            idx=max(f['frame'] for f in frames if not f['repeated'] and max(f['beam_time'],f['wrist_time'])<=t)
            video.set(cv2.CAP_PROP_POS_FRAMES,idx)
            ok,im=video.read()
            if not ok:raise RuntimeError('Cannot read archive')
            content=[dict(type='text',text="User goal: "+prompt)]
            for name,x in [('over_shoulder',im[:,:848]),('wrist',im[:,848:])]:
                content.extend(g.image_part(name,cv2.cvtColor(x,cv2.COLOR_BGR2RGB)))
            query=g.compact_conversation(messages)+[dict(role='user',content=content)]
            reply=client.ask(query,g.TOOLS,deadline=time.monotonic()+75)
            calls=g.decode_tool_turn(reply)
            if not calls:raise ValueError('No tool in reply')
            print(json.dumps(dict(archive_frame=idx,tools=[x[1] for x in calls],attempts=reply.attempts,
                seconds=round(reply.seconds,3),executed=False)),flush=True)
            # Always condition on the recorded tool results, never feed model code to the robot.
            messages.append(dict(role='assistant',content=None,tool_calls=row['message']['tool_calls']))
            n+=1
            if n>=3:break
        if n!=3:raise ValueError('Incomplete replay')
    finally:
        client.close();video.release()
if __name__=='__main__':main()
