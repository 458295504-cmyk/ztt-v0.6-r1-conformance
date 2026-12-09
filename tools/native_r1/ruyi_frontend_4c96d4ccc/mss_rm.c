#include <stdint.h>
#include <riscv_ztt.h>
void f(int32_t*p, __riscv_ztt_i32_1x1_t m){ __riscv_ztt_mss_rm(p, m); }
