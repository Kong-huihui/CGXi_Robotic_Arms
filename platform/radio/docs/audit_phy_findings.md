# PHY / capability / transport audit, 2026-11-13–14

This is an independent read-only audit. RF sessions and deployment are coordinated by the main agent. The observations below do not establish a final root cause or satisfy throughput acceptance.

## Latest reliable bank and noise comparison

The main agent ran the new sequential-bank helper as `banks91` (broadcast) and `quiet92` (gNB zero IQ). Both confirmed LO 3349380000 Hz, rate 1, RX gain 30 on all four channels, PA/LNA enabled. Each bank's active NIC had zero missed/error/no-mbuf increments; inactive-port misses are expected and must not be mixed with active-port statistics. Exact 960-sample packet comparison against the previous 10 ms found zero reused packets in all eight channel/capture combinations. The two banks are sampled sequentially, not simultaneously.

Only channel 0 has a strong periodic PCI 0 signal. Its two PSS RMS values are 201.4 and 207.5, flat-channel coherence 0.947 and 0.945; SSS channel-compensated coherence is 0.899 and 0.876. Channels 1–3 provide no stronger usable bank.

Two independent SNR estimates agree: known-sequence smooth-channel fitting gives PSS 12.3–12.8 dB and SSS 11.6–12.5 dB; measured zero-IQ reference noise gives 12.4–12.8 dB. These are effective digital signal-to-residual/noise estimates, not calibrated antenna-input power. They establish usable broadcast quality at this later time, without establishing PDSCH quality under traffic. Aggregates and validation logs are in `evidence/banks91/`, `evidence/quiet92/`; the detailed comparison is `evidence/banks91/quiet92-comparison.json`.

The earlier simultaneous four-channel `iq89`/`quiet90` probes exceeded the two-port transport capacity: each active port missed approximately 15% of packets. The raw captures themselves contain 587–588 and 567–568 exact previous-ring packets per 3840 comparisons. PSS/SSS symbols intersect these stale packets, so their coherence values cannot be interpreted as RF quality. These failures are preserved in `evidence/iq89/`, `evidence/quiet90/` and `audit_phy_packet_reuse_results.json`. This does **not** establish a SISO PCIe throughput limitation: sequential active-port captures show zero loss.

IQ80 has no exact reused packets in the tested interval, but its control queue received no ACK, so that capture's requested gain/LO settings were not confirmed in that run. Later captures' stronger signal must not automatically be attributed to a PHY code change.

## Evidence-backed differences

1. **Historical UE capability differs from the present explicit XML.** The successful supplier launch ran from a temporary `/dev/shm/wangcheck-ue-*` directory without `uecap_ports1.xml`. The supplier UE defaults to the relative name `./uecap_ports1.xml` (`executables/nr-uesoftmodem.h:51`) and its RRC code silently falls back when the file cannot be opened. Historical successful gNB logs report DL MCS table 0; current explicit XML advertises DL/UL 256-QAM and current sessions report table 1. The minimal own-gNB switches are `gNBs.[0].force_256qam_off = 1` and `gNBs.[0].force_UL256qam_off = 1`. These are real parser options in `openair2/GNB_APP/gnb_paramdef.h` and `gnb_config.c`, and influence `nr_radio_config.c`. The parent tested DL table 0 alone (qam83): 5.697 Mbps / 30 s, versus baseline82 5.767 Mbps / 60 s. That test did not solve the problem. Equal MCS indices in tables 0 and 1 must not be treated as equal modulation/coding.

2. **UE AMP_SHIFT changes real PUCCH power.** In both source trees, `openair1/SCHED_NR_UE/pucch_uci_ue_nr.c` comments out the computed-power branch and uses `tx_amp = AMP` before calling every PUCCH format generator. PUSCH DMRS/PTRS also use AMP. Supplier working-tree AMP_SHIFT 11 versus own 9 is a 4x sample-amplitude difference. Earlier AMP11 trials were confounded with the now-reverted ring experiment. The parent's clean original-ring amp84 trial reached 19.643 Mbps / 30 s after qam83 at 5.697 Mbps, so AMP11 should not be dismissed. Repetition and additional PHY observations remain necessary.

3. **Adaptive RX headroom is an independent factor.** Own `radio/DPDKRF/dpdkrf_oai.c` selects gain from the maximum component of each read block. A requested shift 2 may become -2 when high samples occur. UL self-leakage can therefore lower digital gain for useful DL samples, and changing gain between reference and data symbols may impair equalization. Fixed shift 0 after sync already failed in fixedrx72; that does not test fixed shift 1. A controlled fixed shift 1 after sync, without headroom and without continuous FO, remains a distinct diagnostic.

4. **Supplier gNB PSS has no observed hidden hardcoded boost.** Both source trees assign `gNB->TX_AMP = 32767 / 10^(backoff_dB/20)` from configuration. Supplier native-binary `nr_common_signal_procedures` loads the signed 16-bit value at gNB offset `0x173ba8` into the PSS amplitude argument (instruction `0x8c7946`), and `nr_generate_pss` multiplies by that argument then shifts by 15. UE AMP_SHIFT therefore does not override gNB TX backoff. The supplied six-library 4096-point FFT comparison is also numerically identical in its tested cases.

5. **TCP loss suppresses the congestion window.** Historical ~201 Mbps single-flow sender results reach ~3.30 MB cwnd, versus cpu65 ~27.45 Mbps sender / ~143 KB maximum cwnd and many retransmissions. Current tunnel fq_codel counters show no shaping/drop indication; TCP maximum buffer settings are not a fixed 143 KB cap. A separately-labelled parallel-flow test and sender-only BBR test can distinguish congestion-control loss sensitivity from PHY capacity. These are diagnostics, not substitutes for reporting stream count or repeated true-tunnel throughput.

## Independent raw-IQ observations

Source: own UE private `iq80/rx-channel-{0,1}.iq16`, collected with no UE protocol stack and zero TX buffers. No raw payload has been copied into Git by this audit.

- Channel 0 component means are about 0.16/0.17; RMS I/Q about 37.8/37.9; maximum component 326; second-moment imbalance ratio about 0.0032. There is no evidence of ADC sample clipping, major DC bias, or gross I/Q imbalance in this capture.
- Main PSS peaks are at samples 1495745 and 3953345, exactly 20 ms apart. Main-channel PSS subcarrier RMS is about 103–104. Channel 1 is appreciably weaker.
- Local frequency smoothing gives approximate 4–6 dB PSS signal-to-residual estimates; these depend on a smooth-channel model and are not calibrated RF SNR.
- CP-derived CFO has low coherence (0.20–0.31), so its +1.0/-1.2 kHz values should not be treated as reliable carrier-offset measurements.
- PSS-to-SSS phase delta includes normal NR symbol rotation: for 3349.38 MHz and 8768 samples at 122.88 Msps, the expected rotation is -1.37445 rad. The measured roughly -1.52/-1.71 rad must not be interpreted as an uncompensated -3.5 kHz CFO.
- Whole-capture PSD has strong energy around +55.1 to +55.4 MHz, outside the nominal 273-PRB occupied bandwidth. A search around a possible adjacent SSB raster did not find reliable periodic same-PCI PSS (coherence only 0.04–0.10). Its source remains unknown. A bounded gNB-muted, UE-receive-only comparison can determine whether it is external or associated with our transmitted chain; no hardware movement is needed.

Later time/frequency analysis found that the high-frequency feature does not follow the target's 20 ms broadcast pattern, and PSS/SSS quality did not worsen when the feature became stronger. Both `quiet90` and the transport-valid `quiet92` retain strong positive-edge energy. In the valid comparison, channel-0 integrated +49.14 to +61.44 MHz power is actually higher with zero gNB IQ (2006 versus 1090 arbitrary digital-power units). Therefore this feature is not specific to target gNB broadcast generation. Its external-RF versus receiver-spur origin remains unverified.

Fs/2 and conjugate-image tests on IQ80 channel 0 found mean bin coherence 0.0015–0.0027 and envelope correlations no greater than 0.10; they do not support a simple sample-doubling or conjugate image explanation. See `audit_phy_timefreq_results.json` and `audit_phy_alias_results.json`.

Machine-readable aggregates: `audit_phy_iq_results.json`, `audit_phy_neighbor_results.json`. Helpers: `audit_phy_iq_analysis.py`, `audit_phy_neighbor_pss.py`.

## Four-channel probe prepared for the main agent

Local `ue_iq_capture4.c` enables four RX channels and keeps TX memory zero. It records 40 ms / 4,915,200 complex samples per channel, two-port packet/byte/error deltas, timestamp discontinuities, and maximum inter-port packet-sequence separation. Files total 78,643,200 bytes (about 75 MiB).

The original driver only waits on port 0 even with `cc=4`. The probe discards one warmup block, learns the expected next timestamp, and then waits for both ports to contain each requested block (960 samples per packet in this exact driver), with a two-second explicit timeout. It does not modify the shared driver. This avoids treating stale channel-2/3 memory as weak RF.

Analysis sequence: `audit_phy_analyze_iq4.py <private_directory>`, then `audit_phy_spectral_iq4.py <private_directory>`. These write only aggregate JSON beside the private capture. Python syntax checks passed; the C helper must still be compiled against the actual isolated driver by the main agent. This audit has not deployed or run it.

The UE NIC negotiates PCIe 2.0 x4. Simultaneous four-channel/two-port IQ approaches the encoded theoretical link rate before PCIe transaction overhead. Interpret any channel comparison together with both port counters and sequence validity; do not infer a wrong RF bank from a capture with transport loss.

## Sequential-bank helper and source validation

`ue_iq_capture_banks.c` uses the current library's existing `gDevCfg[].enable` only within the disposable probe process. It initializes four valid buffer pointers, keeps TX memory zero, and first enables bank 0 only. After confirmed control readback it captures 40 ms on bank 0, disables bank 0, enables bank 1, waits two seconds, then captures 40 ms on bank 1. This leaves shared driver source/files unchanged. It copies receive samples by absolute timestamp modulo the 10 ms ring and rejects a full-ring overrun.

It compiled on the UE with `-Wall -Wextra -Werror`. Its `--self-test` path performs no EAL or RF initialization and passed boundary, wrap and 2^40-sample timestamp checks. Main-agent RF runs subsequently confirmed both active ports' zero-loss operation. `audit_phy_bank_comparison.py` independently checks packet reuse and computes known-sequence and quiet-reference quality estimates.

## Actual binary sample-rate and amplitude audit

- Supplier UE installed `/usr/local/lib/libdpdkrf.so` `setDataRate` matches source: dataRate 1 sets control field 51 and host values 61440 samples/slot, 1228800 samples/10 ms. The installed function writes the rate at message offset 0xa0. Its `setCtrlFreq` writes TX/RX Hz at offsets 0x18/0x20. Current valid control replies report rate 1. The earlier 10-second single-port probe's approximately 128000 packets/s times 960 samples/packet independently supports 122.88 Msps transport.
- Supplier gNB installed library exposes no `setDataRate`; original and current gNB OAI_IF compile that call out and use the fixed 122.88 Msps transport. Its status field `rate=0` must not be interpreted as a verified lower sample rate.
- No host-side analog filter/bandwidth setting was found in these actual control interfaces. This does not verify firmware filter state.
- Actual supplier gNB and UE `liboai_dpdkrfdevif.so` disassembly both show TX `vpsllw $0x4`; no extra native-plugin gain was found.
- A receiver-only LO offset of +6 MHz would be a clean future diagnostic: real RF features should move -6 MHz in baseband modulo Fs, while fixed digital spurs would remain in their original bins. This experiment has not been run.

## TX clipping evidence has been localized

The previously noted approximately 0.5% int16 rail occupancy is specifically **gNB cfo64**, not UE. For example, gNB `TX call=70105 samples=61440 rms=11271.639 peak=32768 near_rail=593` means 593/122880 = 0.483% of I/Q components near a rail. UE cfo64 has no sampled TX record with a nonzero near-rail count. This observation cannot be generalized to later batch88, whose sampled TX RMS/peaks are substantially lower. A controlled current-session gNB backoff 26→30/32/36 comparison can test transmit-linearity sensitivity without changing decoding criteria.
