	.attribute	4, 16
	.attribute	5, "rv64i2p1_m2p0_zmmul1p0_xame0p6"
	.file	"LLVMDialectModule"
	.text
	.globl	t                               # -- Begin function t
	.p2align	2
	.type	t,@function
t:                                      # @t
	.cfi_startproc
# %bb.0:
	addi	sp, sp, -2048
	addi	sp, sp, -80
	.cfi_def_cfa_offset 2128
	csrr	t2, amestatus
	mgettyp	t1, m0
	addi	t0, sp, 1864
	sw	t1, 0(t0)
	addi	t0, sp, 1872
	mss.1r	m0, t0
	csrw	amestatus, t2
	csrr	t2, amestatus
	addi	t0, sp, 1864
	lw	t1, 0(t0)
	msettyp	m1, t1
	addi	t0, sp, 1872
	mls.1r	m1, t0
	csrw	amestatus, t2
	msettyp	m1, a0
	mls.rm	m1, a1
	csrr	t2, amestatus
	mgettyp	t1, m0
	addi	t0, sp, 1600
	sw	t1, 0(t0)
	addi	t0, sp, 1608
	mss.1r	m0, t0
	csrw	amestatus, t2
	csrr	t2, amestatus
	addi	t0, sp, 1600
	lw	t1, 0(t0)
	msettyp	m2, t1
	addi	t0, sp, 1608
	mls.1r	m2, t0
	csrw	amestatus, t2
	msettyp	m2, a0
	mls.rm	m2, a1
	csrr	t2, amestatus
	mgettyp	t1, m0
	addi	t0, sp, 1336
	sw	t1, 0(t0)
	addi	t0, sp, 1344
	mss.1r	m0, t0
	csrw	amestatus, t2
	csrr	t2, amestatus
	addi	t0, sp, 1336
	lw	t1, 0(t0)
	msettyp	m3, t1
	addi	t0, sp, 1344
	mls.1r	m3, t0
	csrw	amestatus, t2
	msettyp	m3, a0
	mls.rm	m3, a1
	csrr	t2, amestatus
	mgettyp	t1, m0
	addi	t0, sp, 1072
	sw	t1, 0(t0)
	addi	t0, sp, 1080
	mss.1r	m0, t0
	csrw	amestatus, t2
	csrr	t2, amestatus
	addi	t0, sp, 1072
	lw	t1, 0(t0)
	msettyp	m4, t1
	addi	t0, sp, 1080
	mls.1r	m4, t0
	csrw	amestatus, t2
	msettyp	m4, a0
	mls.rm	m4, a1
	csrr	t2, amestatus
	mgettyp	t1, m0
	addi	t0, sp, 808
	sw	t1, 0(t0)
	addi	t0, sp, 816
	mss.1r	m0, t0
	csrw	amestatus, t2
	csrr	t2, amestatus
	addi	t0, sp, 808
	lw	t1, 0(t0)
	msettyp	m5, t1
	addi	t0, sp, 816
	mls.1r	m5, t0
	csrw	amestatus, t2
	msettyp	m5, a0
	mls.rm	m5, a1
	csrr	t2, amestatus
	mgettyp	t1, m0
	addi	t0, sp, 544
	sw	t1, 0(t0)
	addi	t0, sp, 552
	mss.1r	m0, t0
	csrw	amestatus, t2
	csrr	t2, amestatus
	addi	t0, sp, 544
	lw	t1, 0(t0)
	msettyp	m6, t1
	addi	t0, sp, 552
	mls.1r	m6, t0
	csrw	amestatus, t2
	msettyp	m6, a0
	mls.rm	m6, a1
	csrr	t2, amestatus
	mgettyp	t1, m0
	addi	t0, sp, 280
	sw	t1, 0(t0)
	addi	t0, sp, 288
	mss.1r	m0, t0
	csrw	amestatus, t2
	csrr	t2, amestatus
	addi	t0, sp, 280
	lw	t1, 0(t0)
	msettyp	m7, t1
	addi	t0, sp, 288
	mls.1r	m7, t0
	csrw	amestatus, t2
	msettyp	m7, a0
	mls.rm	m7, a1
	csrr	t2, amestatus
	mgettyp	t1, m0
	addi	t0, sp, 16
	sw	t1, 0(t0)
	addi	t0, sp, 24
	mss.1r	m0, t0
	csrw	amestatus, t2
	csrr	t2, amestatus
	addi	t0, sp, 16
	lw	t1, 0(t0)
	msettyp	m8, t1
	addi	t0, sp, 24
	mls.1r	m8, t0
	csrw	amestatus, t2
	msettyp	m8, a0
	mls.rm	m8, a1
	msettyp	m0, a0
	mls.rm	m0, a1
	mss.rm	m1, a1
	mss.rm	m2, a1
	mss.rm	m3, a1
	mss.rm	m4, a1
	mss.rm	m5, a1
	mss.rm	m6, a1
	mss.rm	m7, a1
	mss.rm	m8, a1
	mss.rm	m0, a1
	addi	sp, sp, 2032
	addi	sp, sp, 96
	.cfi_def_cfa_offset 0
	ret
.Lfunc_end0:
	.size	t, .Lfunc_end0-t
	.cfi_endproc
                                        # -- End function
	.section	".note.GNU-stack","",@progbits
