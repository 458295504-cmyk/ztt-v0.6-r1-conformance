#include <stdint.h>
#include <riscv_ztt.h>
size_t f(size_t d){ return __riscv_ztt_ame_acquire(d); }
