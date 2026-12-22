# Preserve DL DCI templates until the indication ends

`nr_ue_dci_configuration.c` fills `mac->def_dci_pdu_rel15[slot][format]` while preparing PDCCH monitoring. `nr_ue_dl_processing()` consumes the resulting candidate list under `if_mutex`. The existing loop clears an accepted DL format before the next candidate is handled, even when the next candidate needs the same field widths. Case 322 reached the DCI 1_1 SRS-width assertion after attach. Its logs omit the candidate count and field widths at the failure, so they do not establish which path cleared the template.

The patch records which DL formats succeeded and clears those formats for the indicated slot once processing finishes. Each candidate follows the existing polar CRC check, CCE deduplication, DCI validation and scheduling path. In the recorded configuration DCI 1_1 has a two-bit SRS request field, which the existing assertion enforces. [TS 38.212 §7.3.1.2.2](https://www.etsi.org/deliver/etsi_ts/138200_138299/138212/17.10.00_60/ts_138212v171000p.pdf)

The patch targets `openair2/NR_UE_PHY_INTERFACE/NR_IF_Module.c` with SHA-256 `a4f6e4f7b062b2bb224f3f99a038b938aee98a7adeeb2b90dd379c1c78071509`, matching the archived deployed manifest. Confirm the live preimage against this hash before use.

Run the offline checks from the workspace root.

```sh
python uplink_capacity_20261123/ue_dci/test_batch_lifetime.py -v
```

The checks apply the patch to a temporary copy, verify the source hashes and model two accepted, same-format DCI candidates on distinct CCEs. The model confirms that only accepted DL templates for the current slot are cleared, once the batch ends. A full OAI build and over-the-air trial remain pending. If the assertion recurs, capture the candidate count, CCE, format, payload length and SRS field width.
