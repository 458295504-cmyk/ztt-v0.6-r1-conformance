# Ruyi frontend evidence (clang 4c96d4ccc, -mztt-profile=clang-runtime-u32-m32-a4)

每个 `<op>.c` 是调用一个 `riscv_ztt.h` 内建的最小 C 函数；`<op>.ll` 是它 `-S -emit-llvm` 的产物，
`declare` 行就是 Ruyi 前端为该指令发出的 intrinsic 签名。

没有 `.ll` 的 `.c`（`msettyp mgettyp asettyp agettyp mls_1r mbcast`）= 该内建不存在或 Sema 拒绝，
即 docs/06 §2 中的“无内建”。
