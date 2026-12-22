"""Time-boundary, explicit-case and LF parser tests, with completed199 check."""
from pathlib import Path
import copy,json,tempfile,unittest
import main_window_phy as m

class Summary(unittest.TestCase):
 def window(self):return {'definite_window':[100,104],'possible_window':[99,105],
   'host_clock_offsets':{'gnb':0,'ue':0},'clock_half_RTT_uncertainty_seconds':{'gnb':0,'ue':0}}
 def event(self,wall,rv=0,crc=1):
  return {'tag':2,'wall_ns':int(wall*1e9),'mcs':19,'tbs_bits':118896,'segments':15,'rv':rv,'crc':crc,'dl_f':1,'dl_s':0,'done_segments':15}
 def test_crc_boundaries_and_rv_counts(self):
  rows=[self.event(98),self.event(99.5),self.event(101,0,0),self.event(102,2,1),self.event(104.5),self.event(106)]
  out=m.crc_summary(rows,self.window());self.assertEqual(out['window_inclusion'],{'outside':2,'boundary_ambiguous':2,'interior':2})
  self.assertEqual(out['rv0_by_mcs'],[{'mcs':19,'n':1,'crc_fail':1}]);self.assertEqual(out['rv2_total'],{'n':1,'crc_fail':0})
 def test_LF_complete_required_and_duplicate_fields_refused(self):
  line='HARQ_LINK site=UE_CRC seq=1 mono_ns=1 wall_ns=101000000000 tag=2 f=1 s=0'
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'radio.log';p.write_bytes((line+'\n'+line+' tag=2\n'+line).encode())
   rows,_,_,diag=m.parse(p,'ue');self.assertEqual(len(rows),1)
   self.assertEqual(diag['partial_final_line_ignored'],1);self.assertEqual(diag['duplicate_trace_fields_ignored'],1)
 def mac_fixture(self):
  anchors=[];blocks=[]
  for i in range(4):
   # Every MAC header has a real record10ms before and10ms after in radio time.
   f=i*128
   anchors.extend([{'line':i*10+1,'tag':7,'f':(f-1)%1024,'s':0,'wall_ns':int((100+i*1.28-.01)*1e9)},
                   {'line':i*10+5,'tag':7,'f':(f+1)%1024,'s':0,'wall_ns':int((100+i*1.28+.01)*1e9)}])
   blocks.append({'frame':f,'slot':0,'line':i*10+3,'rnti':1,'new_pdsch':i*100,'retx_pdsch':i*2,'new_rb':i*20000,
                 'retx_rb':i*200,'tbs_bytes':i*1000000,'rlc_pdu_bytes':i*900000,'rlc_pdus':i*100,'pending_cached_bytes':0,'bwp_rb':273})
  return blocks,anchors
 def test_MAC_explicit_frame_intervals_only(self):
  b,a=self.mac_fixture();out=m.mac_summary(b,a,self.window());self.assertEqual(out['interval_count'],3)
  self.assertAlmostEqual(out['nominal_radio_seconds'],3.84);self.assertEqual(out['new_PRB_per_PDSCH'],200)
  self.assertEqual(out['pending_zero_samples'],3)
 def test_MAC_unanchored_or_counter_reset_never_invented(self):
  b,a=self.mac_fixture();out=m.mac_summary(b,[],self.window());self.assertEqual(out['interval_count'],0)
  self.assertEqual(out['status'],'unavailable_without_unambiguous_MAC_frame_anchors')
  b[2]['new_pdsch']=0;out=m.mac_summary(b,a,self.window());self.assertGreater(out['exclusions']['counter_reset'],0)
 def test_MAC_ambiguous_cycle_rejected(self):
  b,a=self.mac_fixture();a[1]['wall_ns']+=10240000000
  out=m.mac_summary(b,a,self.window());self.assertEqual(out['exclusions']['inconsistent_frame_cycle_or_processing_delay'],1)
 def test_recovery199_correct_explicit_cases(self):
  report=m.analyze('recovery199','recovery199-g1','recovery199')
  self.assertAlmostEqual(report['TCP']['receiver_mbps'],86.0692247498407)
  self.assertEqual(report['actual_radio_cases'],{'gnb':'recovery199-g1','ue':'recovery199'})
  self.assertGreater(report['UE_CRC']['window_inclusion']['outside'],0)
  self.assertGreater(report['MAC']['interval_count'],0)
  self.assertLessEqual(report['MAC']['nominal_radio_seconds'],report['TCP']['requested_seconds'])
 def test_original_pre_outage_gnb_case_is_rejected(self):
  with self.assertRaisesRegex(ValueError,'Explicit case'):m.analyze('recovery199','recovery199','recovery199')
 def test_actual_client_second_uncertainty_not_hidden(self):
  r=m.load(m.ROOT/'evidence/recovery199-tcp/result.json');c=m.load(m.ROOT/'evidence/recovery199-tcp/client.json');o=m.load(m.ROOT/'evidence/recovery199-control/outcome.json')
  w=m.time_window(r,c,o);self.assertEqual(w['client_timestamp_resolution_seconds'],1)
  self.assertLess(w['definite_window'][1]-w['definite_window'][0],r['receiver']['seconds'])
  c['start']['timestamp']['timesecs']+=20
  with self.assertRaises(ValueError):m.time_window(r,c,o)

if __name__=='__main__':unittest.main(verbosity=2)
