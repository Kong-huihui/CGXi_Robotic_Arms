"""Bounded child-process regression. Run only in an authorized private scratch directory.

Usage: python3 run_real_asn_tests.py --include BUILD/openair2/RRC/NR/MESSAGES
  --library BUILD/openair2/RRC/NR/MESSAGES/libasn1_nr_rrc.a --output NEW_SCRATCH

No production file is written; no OAI/RF executable is launched. Intentionally bad
legacy calls run only as children with core dumps disabled and a five-second cap.
"""
from pathlib import Path
import argparse, hashlib, json, os, subprocess

def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def no_core():
    import resource
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--include", required=True)
    p.add_argument("--library", required=True)
    p.add_argument("--output", required=True)
    p.add_argument("--cc", default="/usr/bin/cc")
    p.add_argument("--sanitize", action="store_true", help="Instrument the extracted fixture with ASan/UBSan; the protected existing ASN archive remains uninstrumented")
    a = p.parse_args()
    include, library = Path(a.include).resolve(), Path(a.library).resolve()
    here = Path(__file__).resolve().parent
    output = Path(a.output).resolve()
    assert not output.exists(), "Use a new dedicated scratch path"
    assert not (output == include or include in output.parents or output == library.parent)
    for name in ["NR_UL-CCCH-Message.h", "NR_UL-DCCH-Message.h", "NR_RRCReestablishmentComplete.h", "NR_RRCReestablishmentComplete-IEs.h"]:
        assert (include / name).is_file(), name
    output.mkdir(parents=True)
    protected = {str(library): sha(library)}
    protected.update({str(x): sha(x) for x in sorted(include.glob("*.h"))})
    fixture = here / "fixture_generated.c"
    exe = output / "reestab_xer_fixture"
    cmd = [a.cc, "-std=gnu11", "-O1", "-g", "-DASN_DISABLE_OER_SUPPORT", "-I", str(include), str(fixture), str(library), "-lm", "-o", str(exe)]
    if a.sanitize:
        cmd[1:1] = ["-fsanitize=address,undefined", "-fno-omit-frame-pointer"]
    built = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    (output / "compile.json").write_text(json.dumps({"argv": cmd, "returncode": built.returncode, "stdout": built.stdout, "stderr": built.stderr}, indent=2))
    assert built.returncode == 0, "Compile failed; inspect compile.json. Do not substitute mock ASN."
    results = []
    for fixed in [0, 1]:
        for debug in [0, 1]:
            for tid in range(4):
                env = os.environ.copy()
                if a.sanitize:
                    env["ASAN_OPTIONS"] = "detect_leaks=1:halt_on_error=1:disable_coredump=1"
                    env["UBSAN_OPTIONS"] = "halt_on_error=1:print_stacktrace=1"
                r = subprocess.run([str(exe), str(fixed), str(debug), str(tid)], capture_output=True,
                                   text=True, timeout=5, env=env, preexec_fn=no_core if os.name == "posix" else None)
                name = f"fixed{fixed}-debug{debug}-tid{tid}"
                (output / (name + ".stdout")).write_text(r.stdout)
                (output / (name + ".stderr")).write_text(r.stderr)
                marker = [x.removeprefix("FIXTURE_RESULT ") for x in r.stdout.splitlines() if x.startswith("FIXTURE_RESULT ")]
                record = {"fixed": fixed, "debug": debug, "transaction_id": tid, "returncode": r.returncode,
                          "signal": -r.returncode if r.returncode < 0 else None,
                          "result": json.loads(marker[-1]) if marker else None,
                          "xer_ul_dcch": "<UL-DCCH-Message>" in r.stdout,
                          "xer_ul_ccch": "<UL-CCCH-Message>" in r.stdout}
                results.append(record)
    get = lambda f, d, t: next(x for x in results if (x["fixed"], x["debug"], x["transaction_id"]) == (f,d,t))
    checks = []
    for tid in range(4):
        good = [get(0,0,tid), get(1,0,tid), get(1,1,tid)]
        checks.append({"transaction_id": tid, "fixed_on_off_and_legacy_off_all_pass": all(x["returncode"] == 0 and x["result"] and x["result"]["decoded_ok"] for x in good),
                       "per_bytes_identical": len({x["result"]["per_hex"] for x in good if x["result"]}) == 1 and all(x["result"] for x in good),
                       "fixed_debug_correct_xer": get(1,1,tid)["xer_ul_dcch"] and not get(1,1,tid)["xer_ul_ccch"]})
    unchanged = all(sha(path) == before for path,before in protected.items())
    report = {"schema":1, "scope":"real generated ASN types and actual NR ASN static library; process logging macros replaced only", "sanitizers": "ASan/UBSan on fixture only; existing protected ASN archive uninstrumented" if a.sanitize else "none", "fixture_sha256":sha(fixture),
              "executable_sha256":sha(exe), "library":str(library), "library_sha256":protected[str(library)],
              "header_hashes":{k:v for k,v in protected.items() if k != str(library)}, "results":results,
              "checks":checks, "protected_unchanged":unchanged,
              "passed":unchanged and all(all(v for k,v in check.items() if k != "transaction_id") for check in checks),
              "legacy_debug_failures_observed":[x["transaction_id"] for x in results if not x["fixed"] and x["debug"] and x["returncode"] != 0],
              "not_proven":["full RRC security/PDCP procedure", "live recovery after this candidate", "service231 frame-by-frame backtrace (no core)"]}
    (output / "results.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k:report[k] for k in ["passed", "checks", "legacy_debug_failures_observed", "protected_unchanged"]}, indent=2))
    if not report["passed"]: raise SystemExit(1)

if __name__ == "__main__": main()
