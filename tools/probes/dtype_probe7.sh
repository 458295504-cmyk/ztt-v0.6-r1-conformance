#!/bin/bash
# dtype_probe7: fp16/bf16/int8 packed layout for .st / .tst with buffers long enough.
# Dump mode: expect deliberately wrong so framework prints ACTUAL; we then derive layout.
source ~/.ame_test_env.sh >/dev/null 2>&1
cd ~/AME_Dialect_* || exit 1
R=/tmp/probe_dtype7; rm -rf $R; mkdir -p $R
run() {
  echo "--- $1"
  ZTT_RESULTS=$R timeout 180 bash isa/run.sh case "$R/$1.json" > "$R/$1.log" 2>&1
  rc=$?
  echo "rc=$rc"
  grep -E '^(PASS|FAIL|UNRESOLVED)' "$R/$1.log" | head -1 | cut -c1-200
  grep -E 'ACTUAL' "$R/$1.log" | head -2 | cut -c1-600
}

python3 - "$R" <<'PY'
import json, sys
R = sys.argv[1]
FP16, BF16, I32, I8 = "0x14300110", "0x20300110", "0x40000020", "0x40000008"
def W(halves): return [f"0x{(halves[2*k] | (halves[2*k+1] << 16)):08x}" for k in range(len(halves)//2)]
def B8(bytes_): return [f"0x{(bytes_[4*k] | (bytes_[4*k+1]<<8) | (bytes_[4*k+2]<<16) | (bytes_[4*k+3]<<24)):08x}" for k in range(len(bytes_)//4)]

def load(name, insn, dtype, stride, buf, nreg=16):
    c = {"instruction": insn, "fields": {"md": 3, "rs1": 10, "rs2": 11},
         "types": {"m3": dtype},
         "buffers": {"src": buf}, "registers": {"a0": {"buffer": "src", "word": 0}, "a1": stride},
         "expect": {"m3": ["0xdeadbeef"] * nreg, "amestatus": 0}}
    json.dump(c, open(f"{R}/{name}.json", "w"), indent=1)

def store(name, insn, dtype, stride, tile, nout):
    c = {"instruction": insn, "fields": {"ms1": 3, "rs1": 10, "rs2": 11},
         "types": {"m3": dtype}, "tiles": {"m3": tile},
         "buffers": {"out": ["0x777"] * nout}, "registers": {"a0": {"buffer": "out", "word": 0}, "a1": stride},
         "expect": {"out": ["0xdeadbeef"] * nout, "amestatus": 0}}
    json.dump(c, open(f"{R}/{name}.json", "w"), indent=1)

# ---------- fp16 ----------
# f1: mls.st stride=32 -> 4 segs x 16B at byte 0,32,64,96 ; last seg ends at 112 ; buffer 128B = 32 words
load("f1_st_load_fp16_s32", "mls.st", FP16, 32, W([0x0100 + k for k in range(64)]))
# f2: mss.st stride=32 -> out buffer 32 words
store("f2_st_store_fp16_s32", "mss.st", FP16, 32, W([0x0200 + k for k in range(32)]), 32)
# f3: mls.tst stride=8 -> 8 segs x 8B contiguous = 64B ; buffer 16 words
load("f3_tst_load_fp16_s8", "mls.tst", FP16, 8, W([0x0300 + k for k in range(32)]))
# f4: mss.tst stride=8
store("f4_tst_store_fp16_s8", "mss.tst", FP16, 8, W([0x0400 + k for k in range(32)]), 16)
# f5: mls.st stride=16 (segments adjacent, 4 x 16B = 64B)
load("f5_st_load_fp16_s16", "mls.st", FP16, 16, W([0x0500 + k for k in range(32)]))
# f7: mls.tst stride=16 (8 segs x 16B, last ends at 128B) buffer 32 words
load("f7_tst_load_fp16_s16", "mls.tst", FP16, 16, W([0x0700 + k for k in range(64)]))

# ---------- bf16 ----------
load("g1_st_load_bf16_s32", "mls.st", BF16, 32, W([0x1100 + k for k in range(64)]))
store("g2_st_store_bf16_s32", "mss.st", BF16, 32, W([0x1200 + k for k in range(32)]), 32)
load("g3_tst_load_bf16_s8", "mls.tst", BF16, 8, W([0x1300 + k for k in range(32)]))
store("g4_tst_store_bf16_s8", "mss.tst", BF16, 8, W([0x1400 + k for k in range(32)]), 16)

# ---------- int8 (P=4) ----------
# seg = P*4*8 bits = 128 bits = 16 bytes ; 4 segs x 16B
b = [0x40 + (k & 0x3f) + (0x40 if k >= 64 else 0) for k in range(128)]
load("h1_st_load_int8_s32", "mls.st", I8, 32, B8(b))
store("h2_st_store_int8_s32", "mss.st", I8, 32, B8([0x80 + k for k in range(64)]), 32)
# int8 .tst: 8 segs x 16B = 128B
load("h3_tst_load_int8_s16", "mls.tst", I8, 16, B8(b))
load("h4_tst_load_int8_s8", "mls.tst", I8, 8, B8([0x40 + k for k in range(64)]))

print("wrote f1..h4")
PY

for t in f1_st_load_fp16_s32 f2_st_store_fp16_s32 f3_tst_load_fp16_s8 f4_tst_store_fp16_s8 f5_st_load_fp16_s16 f7_tst_load_fp16_s16 \
         g1_st_load_bf16_s32 g2_st_store_bf16_s32 g3_tst_load_bf16_s8 g4_tst_store_bf16_s8 \
         h1_st_load_int8_s32 h2_st_store_int8_s32 h3_tst_load_int8_s16 h4_tst_load_int8_s8; do
  run $t
done
