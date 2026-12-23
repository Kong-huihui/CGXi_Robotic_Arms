"""Run identical decoding, restoring the selected continuation in the offline worker."""
import contextlib,sys
from design import DEST
import policy6,finetune
if __name__=='__main__':
    policy6.DEST=DEST
    policy6.restore=finetune.restore
    out=sys.stdout.buffer
    with contextlib.redirect_stdout(sys.stderr):
        policy6.serve(sys.stdin.buffer,out)
