"""Local source comparison and a proposed diagnostic design; no deployment."""
from pathlib import Path
import hashlib,json,re

HERE=Path(__file__).resolve().parent
OWN=HERE/'quantization_own_ue_source'
VENDOR=HERE/'amplitude_source_vendor_ue'
def function(text,name):
 start=re.search(r'\b(?:void|int|unsigned char)\s+'+name+r'\s*\(',text).start()
 brace=text.index('{',start);level=1;end=brace+1
 while level:
  level+=(text[end]=='{')-(text[end]=='}');end+=1
 return text[start:end]
def h(text):return hashlib.sha256(text.encode()).hexdigest()
common='openair1/PHY/nr_phy_common/src/nr_phy_common.c'
own=(OWN/common).read_text(encoding='utf-8');vendor=(VENDOR/common).read_text(encoding='utf-8')
functions={}
for f in ['nr_qpsk_llr','nr_16qam_llr','nr_64qam_llr','nr_channel_level','nr_scale_channel']:
 a,b=function(own,f),function(vendor,f)
 functions[f]={'identical':a==b,'own_body_sha256':h(a),'vendor_body_sha256':h(b)}
dmrs='openair1/PHY/NR_REFSIG/nr_dmrs_rx.c'
a,b=function((OWN/dmrs).read_text(encoding='utf-8'),'nr_pdsch_dmrs_rx'),function((VENDOR/dmrs).read_text(encoding='utf-8'),'nr_pdsch_dmrs_rx')
functions['nr_pdsch_dmrs_rx']={'identical':a==b,'own_body_sha256':h(a),'vendor_body_sha256':h(b)}
assert all(v['identical']for v in functions.values())
result={
 'scope':'Source-only comparison using hashed own RF-off capture and idle vendor read-only capture. No running source/library/parameter changes. No own UE session during RF.',
 'function_identity':functions,
 'sse_intrinsics_identical':(OWN/'openair1/PHY/sse_intrin.h').read_bytes()==(VENDOR/'openair1/PHY/sse_intrin.h').read_bytes(),
 'siso_chain':{
  'dmrs':'Own nr_dl_channel_estimation.c:1258 and vendor:1279 both use Q14/beta_dmrs. nr_pdsch_dmrs_rx identical. No AMP or AMP_SHIFT in these PDSCH RX calculations.',
  'channel_scale':'nr_scale_channel called withshift0 on both; exact same body.',
  'channel_level':'Same averaging body and byte-identical SSE/AVX helpers.',
  'output_shift':'Own:961 (log2_approx(avgs)>>1)+1+log2_approx(nbRx>>1), vendor:1199 (log2_approx(avgs)/2)+1. At nbRx1,nl1 exactly equal: log2_approx(0)==0. log2_approx.c SHA matches the historical Nov3 source manifest.',
  'channel_compensation':'Own nr_channel_compensation.c:56..67 AVX256 replaces vendor demod:155..201 SSE128. SISO computes the same signed32 multiply/add, arithmetic shift, signed16 saturated pack, and QAM mulhrs. AVX magnitude lane arrangement repeats each scalar into its I/Q pair correctly. SIMD machine execution has not been independently benchmarked here.',
  'padding':'Own processes buffer_length rounded to8 complexRE; old processesceil(validRE/12)*12. Padded outputs are not included in LLR length. No validRE scaling difference identified.',
  'mrc_difference':'New extraRX uses non-saturating add_epi16 while old used adds_epi16. CurrentnbRx1 never enters this code. Cannot use this real MIMO difference as SISO root cause.',
  'llr':'Exact same QPSK>>4; exact same16/64QAM signed16 magnitude steps; constantsQAM64_n1=20225,n2=10112 andQAM16_n1=20724 independentofAMP.',
  'rate_combine':'RX rate-unmatch arithmetic identical in cached diff; int16 accumulation may wrap on extreme sums, on both versions.',
  'pack8':'Same signed16-to-signed8 saturated pack after rate-unmatch. No automatic data-dependent input normalization in either source.',
  'amp11':'Native full UE binary usesAMP11 forPUCCH/PUSCH; currentAMP11 matches. No directAMP11-to-PDSCHLLR scaling path was found. ReferenceUE/currentIO performance~65M also weakens a claim that only newer ownUE numerical formulas cause the full gap.',
 },
 'other_changes':[
  'PDSCH allocated-RB traversal uses bitblock iterator instead of storedblock ranges. DMRS interpolation coefficients/multiplyshift remain the same; allocation-boundary equivalence is not an RF correctness proof.',
  'PDCCH pilotoffset adds coreset_start_rb in current code. This is a distinct mapping fix; no evidence it explains currentCRC failure fraction.',
  'PBCH buffer API/antenna handling refactored; no blanket sourceidentity claimed outside the specifically compared PDSCH functions.',
 ],
 'existing_numeric_evidence':{
  'cache':'audit_phy_feedback/ue-recent-phase-iq.json',
  'sessions':['mac95','gain96','gain97','rlc98','uerx99'],
  'sample_count':286,
  'high_order_mcs10_19':{'peak_range':[175,7023],'mean_abs_range':[46.781,158.224]},
  'example':{'case':'mac95','mcs':19,'rv':0,'pre_rate_llr_peak':609,'mean_abs':127.181,'int16_near_rail':0},
  'limitation':'Old, sparse, pre-rate-unmatch observations. They establish values above127 exist, not the finalcombined distribution or that saturation is harmful. Current reliable/paired sessions were not captured withthisdiagnostic.',
 },
 'diagnostic_prototype':{
  'files':['audit_vendor_rf/vendor_rf_ldpc_quant_prototype.h','audit_vendor_rf/model_ldpc_quantization.py','audit_vendor_rf/ldpc_quantization_model_result.json'],
  'status':'Offline helper andboundarymodel only. Not integrated, compiled, deployed or enabled.',
  'env_proposed':'DPDKRF_LDPC_QUANT_DIAG=1 cached only in nrLDPC_coding_init; defaultoff.',
  'selection':'For currentK1<=20slots, selectDLframes where frame%128 is127or0, coveringexisting feedback-frame%128==0 HARQtrace. Recordframe/slot/harq_unique_pid/CBindices/monotonictime forcorrectjoinsacrossframewrap. AnyfutureK1>20 needsupdatedselection.',
  'internal_task_fields':'quant_selected,rm_done=false,probe_stats,abort_before_decode,abort_after_decode,returned_iterations. Addonlytotheprivate nrLDPC_decoding_parameters_t; do not changepublicTBinterface/ABI.',
  'freshness':'Setrm_done only after THIS worker successfully returns fromnr_rate_matching_ldpc_rx. Probe immediately then, orafterjoin guardedbytheflag. An earlyrate-matcherror hasrm_donefalse/unknown. A completedcall may contain intentional earlierHARQrounds anduntransmittedzeros; do not callallwordsthisroundfresh.',
  'abort':'Noabortcheckbeforedeinterleave/rate-unmatch in currentworker. Globalabort ischeckedinsidedecoder. decodeSuccessfalse canmeanCRCfailorsharedabort; label failed_or_shared_abort unlessactualexitcauseisrecorded, anddo not usefailure aloneasstale-bufferproof.',
  'sample':'128uniformmidpointprobes perselectedCB fromtheactualcombined d buffer; excludeFfillerrange,leading2Zpuncturesnotpresentind. Ncb..N notguaranteedcurrentratestate=>unavailable_tail,neversampleolddataascurrent.',
  'record':['frame','slot','monotonic_ns','harq_unique_pid','rv','mcs','Qm','TBS','CBindex','C','BG','Z','K','F','E','Ncb','rm_done','sampled','unavailable_tail','zero','clip8','near_rail16','peak','abs_sum','decodeSuccess','abort_before','abort_after','returned_iterations'],
  'reporting':'Useboundedlockfreeeventbuffer andcoldreporterdrain. No printf or getenv inworkerhotpath. Countdroppeddiagnosticrecords; do notblockworker.',
  'cost':'Atselected2/128frames,128loads/CB (~1..2kloads/TB for8..16CBs),farlessthanfullGscans. Still compareenabledvsdisabledtimingtoexcludeobservereffects.',
 },
 'shift1_single_factor_prototype':{
  'env_proposed':'DPDKRF_LDPC_INPUT_SHIFT=0|1 cachedatlibraryinit, default0; onlyUEisolatedlibrary/explicitlaunchflag.',
  'location':'nrLDPC_coding_segment_decoder.c:192 existingpacksloop, aftercombined d hasbeencopiedtoz. Flag1 usespacks_epi16(srai_epi16(pv[i],1),srai_epi16(pv[i+1],1));flag0retainsexactoriginalloop.',
  'preserved':'Nochange toRF,TX/RXgain,CQI/MCSselection,HARQsoftcombine d,rate-matching,codeblocklayout,CRCchecks,iterationsorabortsemantics. Filler0x7f7f stillpacks+127andpunctured0stays0.',
  'changed':'NumericLLRconfidenceandweakbitquantization. Arithmeticshiftfloorsnegativevalues; +1becomes0,-1remains-1. DoesnotrepairalreadyclippedADC/FFT/signed16values.',
  'cost':'Twoadditional128bitarithmeticshiftinstructions per16inputwords, noextramemorypass. MaxBG1Z384is3264extrashifts/CB;8CB*1200TB/s~31.3Minstructions/s spreadacrossdecodingworkers. Actualtimingmustbemeasured.',
  'validation':'BeforeRF:compileASanmodelofactualpacking, exhaustivelycompareall65536signed16inputsforflag0/1; confirmfiller/puncture/HARQdunchanged. ReplayidenticalcapturedLLRthroughisolateddecoderifavailable; compareCRC/iterationsandverifyflag0bitidentical. ThenoneRFfactoratfixedpipeline/layout/power, withtraceMCS/TBS/BLER matched; improvementwithlowerclipdoesnotproveallpriorfailureswereclipping.',
  'caution':'Saturationcanbeintentionalandrobust; donotdeployshift1asfixwithoutcomparison. Referenceusesidenticalpack8, soitisanewnumericalexperiment, notrestoringsupplierbehavior.',
 },
}
(HERE/'decoder_quantization_audit.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
print(json.dumps({'functions':functions,'sse_intrinsics_identical':result['sse_intrinsics_identical'],'report':str(HERE/'decoder_quantization_audit.json')},indent=2))
