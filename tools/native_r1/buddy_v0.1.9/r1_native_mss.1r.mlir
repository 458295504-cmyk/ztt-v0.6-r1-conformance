module {
  func.func @t(%s: !llvm.target<"riscv.ztt.matrix", i32, 4, 4>, %p: !llvm.ptr, %d: i64) {
    ame.mss.1r %s, %p : (!llvm.target<"riscv.ztt.matrix", i32, 4, 4>, !llvm.ptr) -> ()
    func.return
  }
}
