"""Replay recorded simulation inputs, without executing any generated action."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import re
import secrets
import time

from rua_harness.runtime.conversation import Conversation, Picture
from block_tasks import PROMPTS, goal_of
from harness_sim import C6, DFlashClient


class ReplayClient(DFlashClient):
    """Reuse prefixes within the replay but never reuse the preceding benchmark's KV state."""
    def __init__(self,port):
        super().__init__(port)
        self.salt = secrets.token_hex(24)

    def body(self,messages,tools):
        return dict(super().body(messages,tools),cache_salt=self.salt)


def inputs(folder):
    """Restore JPEGs that were evicted before the final transcript was saved."""
    history = json.loads((folder/"transcript.json").read_text())
    conv = Conversation(history[0]["content"],images_max=8,images_low=6)
    for msg in history[1:]:
        if msg["role"]=="assistant":
            conv.trim()
            yield conv.wire()
        content = msg.get("content")
        if isinstance(content,list):
            pics = []
            for part in content[1:]:
                match = re.fullmatch(r"\[picture (\d+): (.*)\]",part.get("text",""),re.S)
                if match:
                    number = int(match[1])
                    file, = (folder/"pictures").glob(f"{number:03}_*.jpg")
                    pic = Picture(number,match[2],file.read_bytes(),pinned=number<=2,
                                  file="pictures/"+file.name)
                    conv.pictures[number] = pic
                    pics.append(pic)
            conv.user(content[0]["text"],pics)
        else:
            conv.messages.append(msg)
    assert conv.for_record()==history, folder


def benchmark(root,port):
    tools = C6.__new__(C6).tools()
    with closing(ReplayClient(port)) as gateway:
        for text in PROMPTS:
            key = goal_of(text).key
            case = root/("fast-rua-27b-rl-"+key)
            old = json.loads((case/"episode.json").read_text())["lanes"][0]["turns"]
            for i,(messages,prior) in enumerate(zip(inputs(case),old,strict=True),1):
                # Use the same request format, without a live episode or a tool executor.
                reply = gateway.ask(messages,tools,deadline=time.monotonic()+180)
                print(json.dumps(dict(case=key,turn=i,baseline_s=prior["seconds"],
                      baseline_prompt=prior["prompt_tokens"],baseline_completion=prior["tokens"],
                      elapsed_s=reply.seconds,**reply.usage)),flush=True)


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root",type=Path)
    p.add_argument("--port",type=int,required=True)
    args = p.parse_args()
    benchmark(args.root,args.port)
