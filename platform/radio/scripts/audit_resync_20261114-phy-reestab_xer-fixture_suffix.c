
int main(int argc, char **argv)
{
  if (argc != 4) return 64;
  int fixed = atoi(argv[1]);
  fixture_debug = atoi(argv[2]);
  int tid = atoi(argv[3]);
  if ((fixed != 0 && fixed != 1) || (fixture_debug != 0 && fixture_debug != 1) || tid < 0 || tid > 3) return 65;
  uint8_t buffer[256] = {0};
  int size = fixed ? fixed_complete(buffer, sizeof buffer, tid) : legacy_complete(buffer, sizeof buffer, tid);
  if (size <= 0 || size > (int)sizeof buffer) return 66;
  NR_UL_DCCH_Message_t *decoded = NULL;
  asn_dec_rval_t rval = uper_decode_complete(NULL, &asn_DEF_NR_UL_DCCH_Message,
                                             (void **)&decoded, buffer, (size_t)size);
  if (rval.code != RC_OK || !decoded || decoded->message.present != NR_UL_DCCH_MessageType_PR_c1
      || !decoded->message.choice.c1
      || decoded->message.choice.c1->present != NR_UL_DCCH_MessageType__c1_PR_rrcReestablishmentComplete)
    return 67;
  NR_RRCReestablishmentComplete_t *complete = decoded->message.choice.c1->choice.rrcReestablishmentComplete;
  if (!complete || complete->rrc_TransactionIdentifier != tid
      || complete->criticalExtensions.present != NR_RRCReestablishmentComplete__criticalExtensions_PR_rrcReestablishmentComplete
      || !complete->criticalExtensions.choice.rrcReestablishmentComplete) return 68;
  NR_RRCReestablishmentComplete_IEs_t *ies = complete->criticalExtensions.choice.rrcReestablishmentComplete;
  if (ies->lateNonCriticalExtension || ies->nonCriticalExtension) return 69;
  printf("\nFIXTURE_RESULT {\"fixed\":%d,\"debug\":%d,\"transaction_id\":%d,\"size\":%d,\"decoded_ok\":true,\"per_hex\":\"",
         fixed, fixture_debug, tid, size);
  for (int i = 0; i < size; ++i) printf("%02x", buffer[i]);
  puts("\"}");
  ASN_STRUCT_FREE(asn_DEF_NR_UL_DCCH_Message, decoded);
  return 0;
}
