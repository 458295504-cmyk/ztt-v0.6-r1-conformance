#include <stdint.h>
#include <riscv_ztt.h>
__riscv_ztt_i32_1x1_t f(int32_t x){ return __builtin_riscv_ztt_mbcast_m_x(x, (__riscv_ztt_i32_1x1_t*)0); }
