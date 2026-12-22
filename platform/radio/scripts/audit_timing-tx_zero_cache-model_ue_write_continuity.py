"""Local integer model of nr-ue.c RX cursor / TX timestamp / TA compensation."""
from pathlib import Path
import json
import random
import re

ROOT=Path(__file__).resolve().parents[2]
OUT=Path(__file__).resolve().parent


def run(seed, pipeline, count, varied_lengths=False):
    rng=random.Random(seed)
    sizes=[61440]*20 if not varied_lengths else [61440+(64 if i%5==0 else -16) for i in range(20)]
    # Separate first-symbol prefetch is explicitly added at the frame boundary.
    first=[4448 if i%2==0 else 4384 for i in range(20)]
    old_ta=0
    old_offset=0
    rx_cursor=first[0]
    previous_end=None
    previous_zero=None
    continuity_checks=large_ta_jumps=zero_length=split_blocks=0
    max_residual=0
    max_jump=0
    for absolute in range(count):
        slot=absolute%20
        next_slot=(slot+1)%20
        tx_slot=(slot+pipeline)%20
        shift=rng.randint(-288,288) if slot==19 else 0
        timestamp=rx_cursor+sum(sizes[(slot+j)%20] for j in range(pipeline))-first[slot]-old_offset-old_ta
        if previous_end is not None:
            residual=timestamp-previous_end
            max_residual=max(max_residual,abs(residual))
            assert residual==0, (absolute,residual,previous_zero)
            continuity_checks+=1
        # Arbitrary +/− updates, including 100+ samples and larger-than-slot TA.
        desired_ta=old_ta+rng.choice([0,0,0,-200000,-3200,-128,-100,-99,99,100,128,3200,200000])
        new_offset=rng.choice([0,1600,25600]) if absolute%113==0 else old_offset
        jump=desired_ta-old_ta
        large_ta_jumps+=abs(jump)>100
        max_jump=max(max_jump,abs(jump))
        nsamps=sizes[tx_slot]-shift-(desired_ta-old_ta)-(new_offset-old_offset)
        new_ta=desired_ta
        if nsamps<0:
            new_ta+=nsamps
            nsamps=0
            zero_length+=1
        if nsamps>sizes[tx_slot]:
            # RU_write splits into dummy blocks; their total remains nsamps.
            remainder=nsamps
            current=timestamp
            while remainder>sizes[tx_slot]:
                block=min(remainder-sizes[tx_slot],sizes[tx_slot])
                current+=block
                remainder-=block
                split_blocks+=1
            assert current+remainder==timestamp+nsamps
        previous_end=timestamp+nsamps
        previous_zero=nsamps==0
        old_ta=new_ta
        old_offset=new_offset
        read_block=sizes[slot]-first[slot]-shift
        if slot<19:
            read_block+=first[next_slot]
        else:
            # Special next-frame first-symbol read, nr-ue.c:972-977.
            read_block+=first[0]
        rx_cursor+=read_block
    return dict(pipeline=pipeline, varied_slot_lengths=varied_lengths,
                slots=count,continuity_checks=continuity_checks,max_gap_samples=max_residual,
                ta_changes_over_100_samples=large_ta_jumps,max_ta_jump_samples=max_jump,
                clamped_zero_length_slots=zero_length,dummy_split_blocks=split_blocks)


def summarize_log(case):
    path=ROOT/f"private_snapshots/recent/{case}/ue/radio.log"
    lines=path.read_text(encoding="utf-8",errors="replace").splitlines()
    phrases={"ta_rar":"received TA command", "connected_mac_ta_nonzero":"Received TA_COMMAND", "nta_offset_change":"N_TA_offset changed",
             "zero_size_clamp":"writeBlockSize is", "resync":"received write reorder clear context",
             "failed_write":"Failed to write to RF", "queue_full":"Write queue full",
             "ul_inconsistent":"Error in ul config consistency"}
    return {key:{"count":sum(phrase in s for s in lines),
                 "first_last_records":[[i+1,s] for i,s in enumerate(lines) if phrase in s][:2]+
                    ([[i+1,s] for i,s in enumerate(lines) if phrase in s][-1:] if sum(phrase in s for s in lines)>2 else [])}
            for key,phrase in phrases.items()}


if __name__=="__main__":
    runs=[run(seed=42+p+int(varied),pipeline=p,count=20000,varied_lengths=varied)
          for p in [3,5] for varied in [False,True]]
    report={"outcome":"PASS", "runs":runs,
        "derivation":[
            "Let R[n] be the returned RX timestamp after the first-symbol prefetch, S[n] slot length, f[n] first-symbol length, q[n] applied frame-end shift, A[n] previously saved TA and O[n] saved N_TA_offset.",
            "T[n]=R[n]+sum(S[n:n+pipeline])-f[n]-A[n]-O[n].",
            "RX cursor advances R[n+1]-R[n]=S[n]-f[n]+f[n+1]-q[n], including the extra frame-end prefetch.",
            "L[n]=S[n+pipeline]-q[n]-(A[n+1]-A[n])-(O[n+1]-O[n]); hence T[n+1]-(T[n]+L[n])=0.",
            "If L<0, source adds L to saved TA then clamps L=0, preserving the same identity. RU_write returns early for L=0; the following T remains equal to the prior end. A negative TA jump extends L and RU_write dummy-splits without changing its total.",
            "Thus legitimate TA or N_TA_offset jumps over 100 samples, or ordinary frame-end drift correction, do not by themselves exceed reorder MAX_GAP. A lost slot, inconsistent RX timestamp, stale/corrupt per-job nsamps or out-of-band timing change could break the identity; none is identified in 165's sparse evidence.",
        ],
        "logs":{c:summarize_log(c) for c in ["cacheon165","cacheoff164","software159"]},
        "limits":[
            "Exact integer arithmetic check of source formulas, not a proof of concurrent runtime data ownership or RX timestamp continuity.",
            "PHY application of TA uses LOG_D; ordinary MAC CE receipt uses LOG_I for a command other than 31 and LOG_D for 31. No non31 MAC CE is logged in 165/164; this is evidence against a logged commanded TA jump, not a concurrent-memory proof.",
            "NTN-specific late apply_ntn_config timing/pipeline changes are outside this terrestrial test; not generalized to NTN.",
            "The model does not justify raising MAX_GAP or removing the queue assertion."]}
    (OUT/"ue-write-continuity-model.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8",newline="\n")
    print(json.dumps({"runs":runs,"log_counts":{c:{k:v['count'] for k,v in q.items()} for c,q in report['logs'].items()}},indent=2))
