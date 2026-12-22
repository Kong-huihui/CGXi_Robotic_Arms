from pathlib import Path
import json
ROOT=Path(__file__).resolve().parent
comparison=json.loads((ROOT/'reuse153-154-timing.json').read_text())
irq=json.loads((ROOT/'after-fixed155-irq-thermal.json').read_text())['result']
cap=json.loads((ROOT/'gnb-queue-capability-readonly.json').read_text())
review={
 'scope':'Local154 logs/telemetry/source plus short authorized RF-off gNB readonly IRQ/thermal capture and readonly queue-source/capability fetch; no UE SSH, RF, production changes or training changes.',
 'comparison':{k:{n:v[n] for n in ['receiver_mbps','transport','cluster_count','bound_count','tx_short_logs','allocation_failure_logs']} for k,v in comparison.items()},
 'reuse154_conclusions':[
  'No RX pool exhaustion evidence: loaded rx_nombuf0, TX short logs0, allocation-failure logs0, accepted RX/TXpacket deltas both87148773.',
  'Poll CPU181.744644s of181.750983s (99.9965%), runnable delay73.327us across8schedule-ins. This does not support20seconds of poll descheduling or lock-sleep; brief memory/hardware pauses remain possible.',
  'Visible RX SN losses occur in short85-170ms bursts; around TCPtrough entry there is hardware97.003-97.088s cluster, with additional106/114s clusters. SN detail is rate-limited and stdio/HARQcollector ordering is not a precise wall-clock mapping.',
  'PHYagent independently found low-trough MAC pending0, lownewPDSCH and largelysuccessful sampledCRC; sender cwnd4MSS, RTT ramps0.6→19.46s and instantly recovers. The20second TCP trough is not evidence of20second mbuf or RF DMA stoppage.',
  'Ownership source re-review found no new alloc/free/accepted-prefix leak, shared RX mutation, or pool-ref mismatch. Original TXcompletion returns reused buffers by mbuf->pool. Current firstDATA eligible1 proven, not every subsequentpacket.',
  'One60sOFF versus180sON run does not isolate thermal/traffic variability. Keep reuseOFF as root requested; no proven gain or causal new defect.'
 ],
 'IRQ_thermal':{
  'observed_status':irq['status'],'turbostat':irq['turbostat'],
  'effective_CPU4_device_IRQs':[x for x in irq['irq_affinity'] if x['effective']=='4'],
  'CPU0_4_5_thermal_throttle_all_zero':all(v=='0' for k,v in irq['sysfs'].items() if 'thermal_throttle' in k),
  'limits':'Idle2-second window is not loaded proof; thermal counters do not count every power-limit frequency reduction. No loadedSMI/IMC attribution was measured.'
 },
 'queue_memory_PCIe':{
  'current_rx_descriptors':4096,'current_tx_descriptors':4096,'mbufs_per_pool':40960,'cache_per_lcore':512,
  'mbuf_room_bytes':9874,'payload_bytes_per_packet':8192,'packet_bytes':8256,
  'expected_packet_rate_pps':480000,'per_direction_packet_data_GBps':480000*8256/1e9,
  'average_service_budget_us':1e6/480000,'burst64_wire_time_us':64/480000*1e6,
  'current_RX_capacity_ms':4096/480000*1000,'proposed8192_capacity_ms':8192/480000*1000,
  'host_packet_lead_samples':64/8*2048,'host_packet_lead_us':64/480000*1e6,
  'RXdesc_recommendation':'Do not increase currently: existing8.53ms capacity already far exceeds133us host packet lead; loweringimissed can hide later TXdelivery without meetingRFtime. RX/TXqueue setup return checks would be useful hardening but no candidate deployed.',
  'pool_recommendation':'No pool expansion: rx_nombuf0. Currentreserved ring+TXoutstanding+cache+640startup+batch budget leavesabout31552RXobjects evenwithreuse.',
  'numa_iommu':cap['files'],'iommu_group':cap['iommu_group'],
  'PCIe_evidence':'evidence/pcie-link-check.json: Gen4x4 endpoint05:00.0 viaPCH00:1d.0,MPS256,MRRS512. Nominal7.877GB/s/direction beforeTLPoverhead versus3.963GB/s packetdata/direction. SharedPCH/DMI andmemorycontention unmeasured; no registerchanges.',
  'single_NUMA':'Onlynode0; NICnuma=-1 isunknownlocality, not a remoteNUMAnode. Pools allocateonnode0; no remoteNUMAplacement evidence.',
  'replacement_candidate':'audit_timing/tx_zero_cache reduces redundant7inactivebank zeros instead of expanding buffering; separate defaultoff review-ready candidate.'
 },
 'artifacts':['reuse153-154-timing.json','after-fixed155-irq-thermal.json','gnb-queue-capability-readonly.json','mlx5_ethdev-current.c'],
 'limitations':['No new production patch duringthisaudit.','Packet lead is configured host/softwarepipeline budget, not directly measured FPGAdeadline.','SNvisiblegap counts andimissed cannot be equated; droppedpackets and loggedjump events differ.']}
(ROOT/'reuse154-review.json').write_text(json.dumps(review,indent=2)+'\n')
evaluation=json.loads((ROOT/'evaluation.json').read_text())
evaluation['RF_test_update']={'OFF':'reuse15360s116.58Mbps0TCPretx0imissed','ON':'reuse154180s96.964Mbps405TCPretx92683imissed;20sTCPtrough','interpretation':'No isolated sustained benefit; root keepsreuseOFF. No pool-exhaustion/ownership defect found.','details':'reuse154-review.json'}
(ROOT/'evaluation.json').write_text(json.dumps(evaluation,indent=2)+'\n')
print('Saved reuse154 and queue/IRQ review')
