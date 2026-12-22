"""Generate the one-descriptor fix and a real-ASN regression fixture, locally only."""
from pathlib import Path
import difflib
import hashlib
import json

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
SOURCE = ROOT / "private_snapshots/service231-crash/asn1_msg.c"
FUNC = "do_RRCReestablishmentComplete"
REL = "openair2/RRC/NR/MESSAGES/asn1_msg.c"

def sha(data):
    return hashlib.sha256(data).hexdigest()

def main():
    raw = SOURCE.read_bytes()
    source = raw.decode("utf-8")
    start = source.index("int " + FUNC + "(")
    end = source.index("\nstatic NR_MeasObjectToAddMod_t", start)
    old = source[start:end].rstrip()
    wrong = "xer_fprint(stdout, &asn_DEF_NR_UL_CCCH_Message, (void *)&ul_dcch_msg);"
    correct = wrong.replace("NR_UL_CCCH_Message", "NR_UL_DCCH_Message")
    assert old.count(wrong) == 1
    fixed = old.replace(wrong, correct)
    candidate = source[:start] + source[start:end].replace(wrong, correct) + source[end:]
    assert candidate.replace(correct, wrong, 1) != source  # Other correct calls precede this function.
    assert source[:start] == candidate[:start] and source[end:] == candidate[end:]
    patch = "".join(difflib.unified_diff(source.splitlines(True), candidate.splitlines(True),
                                      fromfile="a/" + REL, tofile="b/" + REL))
    (HERE / "reestablishment-xer.patch").write_bytes(patch.encode())
    # The source is a private snapshot; do not replicate the entire vendor/upstream file here.
    generated = (HERE / "fixture_prefix.c").read_text(encoding="utf-8")
    generated += "\n" + old.replace("int " + FUNC + "(", "static int legacy_complete(", 1)
    generated += "\n\n" + fixed.replace("int " + FUNC + "(", "static int fixed_complete(", 1)
    generated += "\n" + (HERE / "fixture_suffix.c").read_text(encoding="utf-8")
    (HERE / "fixture_generated.c").write_bytes(generated.encode())
    report = {
        "schema": 1, "status": "local_candidate_not_deployed",
        "source": str(SOURCE.relative_to(ROOT)).replace("\\", "/"),
        "source_sha256": sha(raw), "candidate_source_sha256": sha(candidate.encode()),
        "patch_sha256": sha(patch.encode()), "fixture_sha256": sha(generated.encode()),
        "source_path_on_host": REL,
        "change": "Only the XER descriptor in do_RRCReestablishmentComplete: UL_CCCH -> UL_DCCH",
        "preserved": ["DEBUG_ASN1 gate", "all constructed ASN fields", "UPER encoder and descriptor",
                      "ASN free descriptor", "all RRC integrity/key-derivation/security logic"],
        "validation": {"local_generation_checks": "passed", "real_asn_execution": "pending"},
        "fixture_scope": "Exact extracted function bodies; only names change. CALLOC/log/assert wrappers replace process logging infrastructure; ASN structs, XER, UPER and decoder must come from the actual generated NR ASN library, not mocks."
    }
    (HERE / "candidate-manifest.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))

if __name__ == "__main__":
    main()
