module {
  func.func @t(%seed: !llvm.target<"riscv.ztt.matrix", i32, 4, 4>, %d: i64, %p: !llvm.ptr) {
    %c0 = ame.msettyp %seed, %d : (!llvm.target<"riscv.ztt.matrix", i32, 4, 4>, i64) -> !llvm.target<"riscv.ztt.matrix", i32, 4, 4>
    %m0 = ame.mls.rm %c0, %p : (!llvm.target<"riscv.ztt.matrix", i32, 4, 4>, !llvm.ptr) -> !llvm.target<"riscv.ztt.matrix", i32, 4, 4>
    %c1 = ame.msettyp %seed, %d : (!llvm.target<"riscv.ztt.matrix", i32, 4, 4>, i64) -> !llvm.target<"riscv.ztt.matrix", i32, 4, 4>
    %m1 = ame.mls.rm %c1, %p : (!llvm.target<"riscv.ztt.matrix", i32, 4, 4>, !llvm.ptr) -> !llvm.target<"riscv.ztt.matrix", i32, 4, 4>
    %c2 = ame.msettyp %seed, %d : (!llvm.target<"riscv.ztt.matrix", i32, 4, 4>, i64) -> !llvm.target<"riscv.ztt.matrix", i32, 4, 4>
    %m2 = ame.mls.rm %c2, %p : (!llvm.target<"riscv.ztt.matrix", i32, 4, 4>, !llvm.ptr) -> !llvm.target<"riscv.ztt.matrix", i32, 4, 4>
    %c3 = ame.msettyp %seed, %d : (!llvm.target<"riscv.ztt.matrix", i32, 4, 4>, i64) -> !llvm.target<"riscv.ztt.matrix", i32, 4, 4>
    %m3 = ame.mls.rm %c3, %p : (!llvm.target<"riscv.ztt.matrix", i32, 4, 4>, !llvm.ptr) -> !llvm.target<"riscv.ztt.matrix", i32, 4, 4>
    %c4 = ame.msettyp %seed, %d : (!llvm.target<"riscv.ztt.matrix", i32, 4, 4>, i64) -> !llvm.target<"riscv.ztt.matrix", i32, 4, 4>
    %m4 = ame.mls.rm %c4, %p : (!llvm.target<"riscv.ztt.matrix", i32, 4, 4>, !llvm.ptr) -> !llvm.target<"riscv.ztt.matrix", i32, 4, 4>
    %c5 = ame.msettyp %seed, %d : (!llvm.target<"riscv.ztt.matrix", i32, 4, 4>, i64) -> !llvm.target<"riscv.ztt.matrix", i32, 4, 4>
    %m5 = ame.mls.rm %c5, %p : (!llvm.target<"riscv.ztt.matrix", i32, 4, 4>, !llvm.ptr) -> !llvm.target<"riscv.ztt.matrix", i32, 4, 4>
    %c6 = ame.msettyp %seed, %d : (!llvm.target<"riscv.ztt.matrix", i32, 4, 4>, i64) -> !llvm.target<"riscv.ztt.matrix", i32, 4, 4>
    %m6 = ame.mls.rm %c6, %p : (!llvm.target<"riscv.ztt.matrix", i32, 4, 4>, !llvm.ptr) -> !llvm.target<"riscv.ztt.matrix", i32, 4, 4>
    %c7 = ame.msettyp %seed, %d : (!llvm.target<"riscv.ztt.matrix", i32, 4, 4>, i64) -> !llvm.target<"riscv.ztt.matrix", i32, 4, 4>
    %m7 = ame.mls.rm %c7, %p : (!llvm.target<"riscv.ztt.matrix", i32, 4, 4>, !llvm.ptr) -> !llvm.target<"riscv.ztt.matrix", i32, 4, 4>
    %c8 = ame.msettyp %seed, %d : (!llvm.target<"riscv.ztt.matrix", i32, 4, 4>, i64) -> !llvm.target<"riscv.ztt.matrix", i32, 4, 4>
    %m8 = ame.mls.rm %c8, %p : (!llvm.target<"riscv.ztt.matrix", i32, 4, 4>, !llvm.ptr) -> !llvm.target<"riscv.ztt.matrix", i32, 4, 4>
    ame.mss.rm %m0, %p : (!llvm.target<"riscv.ztt.matrix", i32, 4, 4>, !llvm.ptr) -> ()
    ame.mss.rm %m1, %p : (!llvm.target<"riscv.ztt.matrix", i32, 4, 4>, !llvm.ptr) -> ()
    ame.mss.rm %m2, %p : (!llvm.target<"riscv.ztt.matrix", i32, 4, 4>, !llvm.ptr) -> ()
    ame.mss.rm %m3, %p : (!llvm.target<"riscv.ztt.matrix", i32, 4, 4>, !llvm.ptr) -> ()
    ame.mss.rm %m4, %p : (!llvm.target<"riscv.ztt.matrix", i32, 4, 4>, !llvm.ptr) -> ()
    ame.mss.rm %m5, %p : (!llvm.target<"riscv.ztt.matrix", i32, 4, 4>, !llvm.ptr) -> ()
    ame.mss.rm %m6, %p : (!llvm.target<"riscv.ztt.matrix", i32, 4, 4>, !llvm.ptr) -> ()
    ame.mss.rm %m7, %p : (!llvm.target<"riscv.ztt.matrix", i32, 4, 4>, !llvm.ptr) -> ()
    ame.mss.rm %m8, %p : (!llvm.target<"riscv.ztt.matrix", i32, 4, 4>, !llvm.ptr) -> ()
    func.return
  }
}
