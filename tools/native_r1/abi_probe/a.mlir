module {
  func.func @t(%seed: !llvm.target<"riscv.ztt.matrix", i32, 4, 4>, %d: i64, %src: !llvm.ptr, %dst: !llvm.ptr) {
    %c = ame.msettyp %seed, %d : (!llvm.target<"riscv.ztt.matrix", i32, 4, 4>, i64) -> !llvm.target<"riscv.ztt.matrix", i32, 4, 4>
    %m = ame.mls.rm %c, %src : (!llvm.target<"riscv.ztt.matrix", i32, 4, 4>, !llvm.ptr) -> !llvm.target<"riscv.ztt.matrix", i32, 4, 4>
    ame.mss.rm %m, %dst : (!llvm.target<"riscv.ztt.matrix", i32, 4, 4>, !llvm.ptr) -> ()
    func.return
  }
}
