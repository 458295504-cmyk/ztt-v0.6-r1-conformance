module {
  func.func @t(%s: !llvm.target<"riscv.ztt.matrix", i32, 4, 4>, %a: !llvm.target<"riscv.ztt.acc", i32, 4, 4>, %d: i64, %x: i64, %p: !llvm.ptr) -> i64 {
    %r = ame.mgettyp %s : (!llvm.target<"riscv.ztt.matrix", i32, 4, 4>) -> i64
    func.return %r : i64
  }
}
