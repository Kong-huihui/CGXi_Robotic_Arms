from pathlib import Path
import ctypes,os,struct
lib=ctypes.CDLL(str(Path(__file__).resolve().with_name('signal_info.so')))
def install(path):
    lib.install_record.argtypes=[ctypes.c_char_p]
    if lib.install_record(os.fsencode(path))!=0:raise RuntimeError('signal recording failed')
def records(path):
    return list(struct.iter_unpack('=8q',path.read_bytes()))
