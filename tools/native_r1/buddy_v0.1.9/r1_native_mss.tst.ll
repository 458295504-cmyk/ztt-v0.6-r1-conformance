; ModuleID = 'LLVMDialectModule'
source_filename = "LLVMDialectModule"

define void @t(target("riscv.ztt.matrix", i32, 4, 4) %0, ptr %1, i64 %2) {
  call void @llvm.riscv.ztt.mss.tst.triscv.ztt.matrix_i32_4_4t.i64(target("riscv.ztt.matrix", i32, 4, 4) %0, ptr %1, i64 %2)
  ret void
}

; Function Attrs: convergent nocallback nofree nounwind
declare void @llvm.riscv.ztt.mss.tst.triscv.ztt.matrix_i32_4_4t.i64(target("riscv.ztt.matrix", i32, 4, 4), ptr, i64) #0

attributes #0 = { convergent nocallback nofree nounwind }

!llvm.module.flags = !{!0}

!0 = !{i32 2, !"Debug Info Version", i32 3}
