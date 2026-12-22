"""Inspect one owned 20 ms initial-search input on the exact targeted receiver."""
import sys
from pathlib import Path
here=Path(__file__).resolve().parent
sys.path.insert(0,str(here.parent/'latency_review'));sys.path.insert(0,str(here.parents[1]))
import snapshot_sync_input
from so101_radio_profile import TARGET_MAIN
snapshot_sync_input.EXPECTED=TARGET_MAIN
if __name__=='__main__':snapshot_sync_input.main()
