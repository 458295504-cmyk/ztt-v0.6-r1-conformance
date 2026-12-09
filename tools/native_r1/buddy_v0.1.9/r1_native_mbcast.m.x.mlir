module {
  func.func @t(%s: !llvm.target<"riscv.ztt.matrix", i32, 4, 4>, %a: !llvm.target<"riscv.ztt.acc", i32, 4, 4>, %d: i64, %x: i64, %p: !llvm.ptr) -> !llvm.target<"riscv.ztt.matrix", i32, 4, 4> {
    %r = ame.mbcast.m.x %s, %x, %d : (!llvm.target<"riscv.ztt.matrix", i32, 4, 4>, i64, i64) -> !llvm.target<"riscv.ztt.matrix", i32, 4, 4>
    func.return %r : !llvm.target<"riscv.ztt.matrix", i32, 4, 4>
  }
}
