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
	addi	sp, sp, -272
	.cfi_def_cfa_offset 272
	csrr	t2, amestatus
	mgettyp	t1, m0
	addi	t0, sp, 8
	sw	t1, 0(t0)
	addi	t0, sp, 16
	mss.1r	m0, t0
	csrw	amestatus, t2
	csrr	t2, amestatus
	addi	t0, sp, 8
	lw	t1, 0(t0)
	msettyp	m1, t1
	addi	t0, sp, 16
	mls.1r	m1, t0
	csrw	amestatus, t2
	msettyp	m1, a0
	mls.rm	m1, a1
	msettyp	m0, a0
	mls.rm	m0, a2
	mss.rm	m1, a2
	mss.rm	m0, a1
	addi	sp, sp, 272
	.cfi_def_cfa_offset 0
	ret
.Lfunc_end0:
	.size	t, .Lfunc_end0-t
	.cfi_endproc
                                        # -- End function
	.section	".note.GNU-stack","",@progbits
