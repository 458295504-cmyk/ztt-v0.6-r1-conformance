#!/bin/bash
# dtype_probe8: the cases where probe7's buffer was too short (int8 .tst P*N=16 segments), plus
# fp16 stride edge cases.  Dump mode, then compared against layout_model.py locally.
source ~/.ame_test_env.sh >/dev/null 2>&1
cd ~/AME_Dialect_* || exit 1
R=/tmp/probe_dtype8; rm -rf $R; mkdir -p $R
run() {
  echo "--- $1"
  ZTT_RESULTS=$R timeout 180 bash isa/run.sh case "$R/$1.json" > "$R/$1.log" 2>&1
  echo "rc=$?"
  grep -E '^(PASS|FAIL|UNRESOLVED)' "$R/$1.log" | head -1 | cut -c1-120
  grep -E 'ACTUAL amestatus' "$R/$1.log" | head -1
}

python3 - "$R" <<'PY'
import json, sys
R = sys.argv[1]
FP16, BF16, I8 = "0x14300110", "0x20300110", "0x40000008"
def W(h): return [f"0x{(h[2*k] | (h[2*k+1] << 16)):08x}" for k in range(len(h)//2)]
def B8(b): return [f"0x{(b[4*k] | (b[4*k+1]<<8) | (b[4*k+2]<<16) | (b[4*k+3]<<24)):08x}" for k in range(len(b)//4)]
def bb(n, base=0x40): return [(k & 0xff) for k in range(n)]      # unique byte label within 256B; 512B wraps (accepted, see note)
def load(name, insn, dtype, stride, buf):
    json.dump({"instruction": insn, "fields": {"md": 3, "rs1": 10, "rs2": 11}, "types": {"m3": dtype},
               "buffers": {"src": buf}, "registers": {"a0": {"buffer": "src", "word": 0}, "a1": stride},
               "expect": {"m3": ["0xdeadbeef"] * 16, "amestatus": 0}}, open(f"{R}/{name}.json", "w"), indent=1)
def store(name, insn, dtype, stride, tile, nout):
    json.dump({"instruction": insn, "fields": {"ms1": 3, "rs1": 10, "rs2": 11}, "types": {"m3": dtype},
               "tiles": {"m3": tile}, "buffers": {"out": ["0x777"] * nout},
               "registers": {"a0": {"buffer": "out", "word": 0}, "a1": stride},
               "expect": {"out": ["0xdeadbeef"] * nout, "amestatus": 0}}, open(f"{R}/{name}.json", "w"), indent=1)

# int8 .tst: P*N = 16 segments x 4 bytes
load("h3_tst_load_int8_s16", "mls.tst", I8, 16, B8(bb(256)))
load("h5_tst_load_int8_s32", "mls.tst", I8, 32, B8(bb(512)))
store("h6_tst_store_int8_s16", "mss.tst", I8, 16, B8([0x80 + k for k in range(64)]), 64)   # 16 segs, last at byte 240+4 -> 244B; 64 words = 256B
# fp16 .tst stride=32 (8 segs x 8B, last at 224+8=232 -> 58 words; use 64 words)
load("f9_tst_load_fp16_s32", "mls.tst", FP16, 32, W([0x0900 + k for k in range(128)]))
store("f10_tst_store_fp16_s32", "mss.tst", FP16, 32, W([0x0a00 + k for k in range(32)]), 64)
# fp16 .st stride=4 (overlap, non-multiple of 4): 4 segs x 16B at 0,4,8,12 -> ends at 28B; buffer 8 words
load("f11_st_load_fp16_s4", "mls.st", FP16, 4, W([0x0b00 + k for k in range(16)]))
# fp16 .st stride=3 (non-word-aligned segment addresses): ends at 9+16=25B; buffer 8 words
load("f12_st_load_fp16_s3", "mls.st", FP16, 3, W([0x0c00 + k for k in range(16)]))
# fp16 .st stride=0 (all segments same address) -> last segment wins in register (row 3 overwrites? no: load, each segment -> its own row, so rows identical)
load("f13_st_load_fp16_s0", "mls.st", FP16, 0, W([0x0d00 + k for k in range(16)]))
# fp16 .st stride=1
load("f14_st_load_fp16_s1", "mls.st", FP16, 1, W([0x0e00 + k for k in range(16)]))
# bf16 .tst stride=32
load("g5_tst_load_bf16_s32", "mls.tst", BF16, 32, W([0x1500 + k for k in range(128)]))
print("wrote h3,h5,h6,f9..f14,g5")
PY

for t in h3_tst_load_int8_s16 h5_tst_load_int8_s32 h6_tst_store_int8_s16 f9_tst_load_fp16_s32 f10_tst_store_fp16_s32 \
         f11_st_load_fp16_s4 f12_st_load_fp16_s3 f13_st_load_fp16_s0 f14_st_load_fp16_s1 g5_tst_load_bf16_s32; do
  run $t
done
