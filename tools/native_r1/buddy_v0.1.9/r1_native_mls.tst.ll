; ModuleID = 'LLVMDialectModule'
source_filename = "LLVMDialectModule"

define target("riscv.ztt.matrix", i32, 4, 4) @t(target("riscv.ztt.matrix", i32, 4, 4) %0, target("riscv.ztt.acc", i32, 4, 4) %1, i64 %2, i64 %3, ptr %4) {
  %6 = call target("riscv.ztt.matrix", i32, 4, 4) @llvm.riscv.ztt.mls.tst.triscv.ztt.matrix_i32_4_4t.i64(target("riscv.ztt.matrix", i32, 4, 4) %0, ptr %4, i64 %2)
  ret target("riscv.ztt.matrix", i32, 4, 4) %6
}

; Function Attrs: convergent nocallback nofree nounwind
declare target("riscv.ztt.matrix", i32, 4, 4) @llvm.riscv.ztt.mls.tst.triscv.ztt.matrix_i32_4_4t.i64(target("riscv.ztt.matrix", i32, 4, 4), ptr, i64) #0

attributes #0 = { convergent nocallback nofree nounwind }

!llvm.module.flags = !{!0}

!0 = !{i32 2, !"Debug Info Version", i32 3}
