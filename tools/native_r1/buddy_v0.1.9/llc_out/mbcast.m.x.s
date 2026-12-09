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
	mbcast.m.x	m0, a1, a0
	ret
.Lfunc_end0:
	.size	t, .Lfunc_end0-t
	.cfi_endproc
                                        # -- End function
	.section	".note.GNU-stack","",@progbits
