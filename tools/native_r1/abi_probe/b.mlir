module {
  func.func @t(%seed: !llvm.target<"riscv.ztt.matrix", i32, 4, 4>, %d: i64, %p: !llvm.ptr, %q: !llvm.ptr) {
    %c1 = ame.msettyp %seed, %d : (!llvm.target<"riscv.ztt.matrix", i32, 4, 4>, i64) -> !llvm.target<"riscv.ztt.matrix", i32, 4, 4>
    %m1 = ame.mls.rm %c1, %p : (!llvm.target<"riscv.ztt.matrix", i32, 4, 4>, !llvm.ptr) -> !llvm.target<"riscv.ztt.matrix", i32, 4, 4>
    %c2 = ame.msettyp %seed, %d : (!llvm.target<"riscv.ztt.matrix", i32, 4, 4>, i64) -> !llvm.target<"riscv.ztt.matrix", i32, 4, 4>
    %m2 = ame.mls.rm %c2, %q : (!llvm.target<"riscv.ztt.matrix", i32, 4, 4>, !llvm.ptr) -> !llvm.target<"riscv.ztt.matrix", i32, 4, 4>
    ame.mss.rm %m1, %q : (!llvm.target<"riscv.ztt.matrix", i32, 4, 4>, !llvm.ptr) -> ()
    ame.mss.rm %m2, %p : (!llvm.target<"riscv.ztt.matrix", i32, 4, 4>, !llvm.ptr) -> ()
    func.return
  }
}
