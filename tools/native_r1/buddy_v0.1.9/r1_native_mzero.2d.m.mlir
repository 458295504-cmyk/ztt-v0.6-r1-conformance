module {
  func.func @t(%s: !llvm.target<"riscv.ztt.matrix", i32, 4, 4>, %a: !llvm.target<"riscv.ztt.acc", i32, 4, 4>, %d: i64, %x: i64, %p: !llvm.ptr) -> !llvm.target<"riscv.ztt.matrix", i32, 4, 4> {
    %r = ame.mzero.2d.m %s : (!llvm.target<"riscv.ztt.matrix", i32, 4, 4>) -> !llvm.target<"riscv.ztt.matrix", i32, 4, 4>
    func.return %r : !llvm.target<"riscv.ztt.matrix", i32, 4, 4>
  }
}
