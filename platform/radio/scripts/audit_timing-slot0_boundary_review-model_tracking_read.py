"""Pure sample-index geometry of current UE frame-end read/correction path."""
from pathlib import Path
import json

F, S, FIRST = 1228800, 61440, 4448
checks = 0
for shift in range(-288,289):
    # Before slot19, its first symbol was already prefetched during slot18.
    cursor = 19*S + FIRST
    last_read = S-FIRST-shift
    assert last_read > 0
    cursor += last_read
    next_first_begin = cursor
    cursor += FIRST
    # Slot0's main read begins exactly after its separately read first symbol.
    slot0_remainder_begin = cursor
    assert next_first_begin == F-shift
    assert slot0_remainder_begin-next_first_begin == FIRST
    # Its ordinary read includes the rest ofslot0 plus first symbol ofslot1.
    cursor += S
    slot1_remainder_begin=cursor
    assert slot1_remainder_begin == F-shift+S+FIRST
    # The corrected physical phase is consistent through every DL symbol,
    # rather than firstsymbol0 using one phase and its remainder another.
    for symbol_start in [0,FIRST,FIRST+4384, S-4384]:
        assert (F-shift+symbol_start)-(F+symbol_start)==-shift
        checks += 1

report={
 'shift_range_tested':[-288,288], 'first_symbol_remainder_contiguity_cases':577,
 'per_symbol_phase_checks':checks,
 'outcome':'PASS',
 'mechanism':["With P=.5/I=0 and a20ms SSB in evenframes, a PBCH timing estimate is held to evenframe slot19, so oddframe slot0 is the first slot after its P correction.",
              "get_readBlockSize(slot19)=61440-4448, then subtract iq_shift; a separate4448sample read fills nextframe symbol0. The following slot0 read begins after exactly those4448samples. No sample gap/duplicate/discontinuous firstsymbol is implied by this geometry.",
              "The correction changes the physical phase of the entire nextframe until another correction. Therefore wrong timing alone needs an additional transient/estimator interaction to explain only slot0CRCfail while equalTBS later slots pass."],
 'scope_limits':["Source-level integer-index model only; not a live IQ capture, memory ownership proof, RF deadline measurement, or validation of a bad timing estimate.",
                 "NR initialization normally reserves two frames for initialsync, but this model does not prove buffer capacity for negative endshift. The selected DLslot0 interval is nevertheless contiguous by formula.",
                 "Current own estimator source was fetched from own gNB mirror; actual ownUE source hash should be checked once RF is off before claiming byte-identical deployed function. Supplier estimator's arithmetic is identical; only signature/type/header differences observed."],
 'next_observation':["Record preceding successful PBCH estimate frame, maxpos, filtereddiff, returnedshift; at slot19 record appliedshift and two readtimestamps/sizes, and join to next oddslot0 CRC. Use a bounded nonblocking collector, not LOG_D acrossall PHY.",
                     "Compare failing/successful oddslot0 with shift0 vs nonzero and shiftmagnitude, controllingMCS/TBS and nearby quality. If shift0 also fails at equalrate, that weakens the correction-transition hypothesis.",
                     "Do not blindly disable tracking during a long run: it may trade a brief boundary effect for accumulated clockdrift and synchronization loss."]
}
p=Path(__file__).with_name('tracking-read-model.json');p.write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps({'output':str(p),'cases':577,'checks':checks,'outcome':'PASS'}))
