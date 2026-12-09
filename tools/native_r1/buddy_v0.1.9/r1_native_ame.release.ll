; ModuleID = 'LLVMDialectModule'
source_filename = "LLVMDialectModule"

define void @t(target("riscv.ztt.matrix", i32, 4, 4) %0, i64 %1, ptr %2) {
  call void @llvm.riscv.ztt.ame.release()
  ret void
}

; Function Attrs: convergent nocallback nofree nounwind
declare void @llvm.riscv.ztt.ame.release() #0

attributes #0 = { convergent nocallback nofree nounwind }

!llvm.module.flags = !{!0}

!0 = !{i32 2, !"Debug Info Version", i32 3}
