; ModuleID = 'LLVMDialectModule'
source_filename = "LLVMDialectModule"

define i64 @t(target("riscv.ztt.matrix", i32, 4, 4) %0, target("riscv.ztt.acc", i32, 4, 4) %1, i64 %2, i64 %3, ptr %4) {
  %6 = call i64 @llvm.riscv.ztt.mgettyp.i64.triscv.ztt.matrix_i32_4_4t(target("riscv.ztt.matrix", i32, 4, 4) %0)
  ret i64 %6
}

; Function Attrs: convergent nocallback nofree nounwind
declare i64 @llvm.riscv.ztt.mgettyp.i64.triscv.ztt.matrix_i32_4_4t(target("riscv.ztt.matrix", i32, 4, 4)) #0

attributes #0 = { convergent nocallback nofree nounwind }

!llvm.module.flags = !{!0}

!0 = !{i32 2, !"Debug Info Version", i32 3}
