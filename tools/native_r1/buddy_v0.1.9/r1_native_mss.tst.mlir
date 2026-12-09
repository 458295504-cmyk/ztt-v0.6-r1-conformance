module {
  func.func @t(%s: !llvm.target<"riscv.ztt.matrix", i32, 4, 4>, %p: !llvm.ptr, %d: i64) {
    ame.mss.tst %s, %p, %d : (!llvm.target<"riscv.ztt.matrix", i32, 4, 4>, !llvm.ptr, i64) -> ()
    func.return
  }
}
