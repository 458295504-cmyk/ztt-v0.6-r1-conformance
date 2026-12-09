module {
  func.func @t(%s: !llvm.target<"riscv.ztt.matrix", i32, 4, 4>, %d: i64, %p: !llvm.ptr) {
    ame.release : () -> ()
    func.return
  }
}
