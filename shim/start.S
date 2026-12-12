/*
 * ansuz (MediaTek MT6878) boot shim entry: arm64 Linux Image header so
 * MediaTek LK / Volla Boot Manager (ABM) treats us like a Linux kernel.
 *
 * Handles entry at either EL2 (standard on MT6878 with pKVM) or EL1,
 * drops cleanly to EL1h with MMU/D-cache off, x0 = live FDT pointer.
 */
	.section .text.head, "ax"
	.globl _head
_head:
	.long	0xfa405a4d		/* MZ magic (Linux ARM64 ccmp nop) */
	b	_start			/* code1: branch to _start */
	.quad	0			/* text_offset */
	.quad	_end			/* image_size (linked at 0) */
	.quad	0xa			/* flags: LE, 4K pages, place anywhere */
	.quad	0			/* res2 */
	.quad	0			/* res3 */
	.quad	0			/* res4 */
	.ascii	"ARM\x64"		/* magic */
	.long	0			/* res5 (PE offset) */

	.text
	.globl _start
_start:
	msr	daifset, #0xf
	mov	x19, x0			/* DTB pointer from LK / ABM */
	mrs	x20, CurrentEL
	lsr	x20, x20, #2		/* 1 or 2 */

	cmp	x20, #2
	b.ne	.Lel1_entry

	/* Drop EL2 -> EL1h cleanly */
	mov	x1, #(1 << 31)		/* HCR_EL2.RW = 1 (EL1 is AArch64) */
	msr	hcr_el2, x1
	mov	x1, #3			/* CNTHCTL_EL2: EL1PCTEN | EL1PCEN */
	msr	cnthctl_el2, x1
	msr	cntvoff_el2, xzr
	/* Enable GICv3 sysreg interface at EL1 (ICC_SRE_EL2: SRE | Enable) */
	mrs	x1, S3_4_C12_C9_5
	orr	x1, x1, #0xf
	msr	S3_4_C12_C9_5, x1
	isb
	/* Disable EL1 MMU/caches before entering EL1 */
	ldr	x1, =0x30d00800
	msr	sctlr_el1, x1
	mov	x1, #0x3c5		/* DAIF masked, EL1h */
	msr	spsr_el2, x1
	adr	x1, .Lel1_entry
	msr	elr_el2, x1
	eret

.Lel1_entry:
	msr	spsel, #1
	adr	x1, _stack_top
	mov	sp, x1
	adr	x1, vectors
	msr	vbar_el1, x1
	isb

	/* zero .bss */
	adr	x1, _bss_start
	adr	x2, _bss_end
1:	cmp	x1, x2
	b.hs	2f
	str	xzr, [x1], #8
	b	1b

2:	mov	x0, x19			/* dtb */
	mov	x1, x20			/* boot_el */
	bl	shim_main
3:	wfe
	b	3b

/* PSCI CPU_ON target. x0 = context id = cpu index (1..7). */
	.globl secondary_entry
secondary_entry:
	msr	daifset, #0xf
	mov	x19, x0
	mrs	x1, CurrentEL
	lsr	x1, x1, #2
	cmp	x1, #2
	b.ne	.Lsec_el1

	mov	x1, #(1 << 31)
	msr	hcr_el2, x1
	mov	x1, #3
	msr	cnthctl_el2, x1
	msr	cntvoff_el2, xzr
	mrs	x1, S3_4_C12_C9_5
	orr	x1, x1, #0xf
	msr	S3_4_C12_C9_5, x1
	isb
	ldr	x1, =0x30d00800
	msr	sctlr_el1, x1
	mov	x1, #0x3c5
	msr	spsr_el2, x1
	adr	x1, .Lsec_el1
	msr	elr_el2, x1
	eret

.Lsec_el1:
	msr	spsel, #1
	adr	x1, _sec_stacks
	add	x1, x1, x19, lsl #12
	add	x1, x1, #0x1000
	mov	sp, x1
	adr	x1, vectors
	msr	vbar_el1, x1
	isb
	mov	x0, x19
	bl	secondary_main
4:	wfe
	b	4b

.macro vent slot
	.balign	0x80
	stp	x29, x30, [sp, #-16]!
	mov	x29, #\slot
	b	exc_common
.endm

	.balign	0x800
	.globl vectors
vectors:
	vent 0
	vent 1
	vent 2
	vent 3
	vent 4
	vent 5
	vent 6
	vent 7
	vent 8
	vent 9
	vent 10
	vent 11
	vent 12
	vent 13
	vent 14
	vent 15

exc_common:
	sub	sp, sp, #(30 * 8)
	stp	x0, x1, [sp, #0]
	stp	x2, x3, [sp, #16]
	stp	x4, x5, [sp, #32]
	stp	x6, x7, [sp, #48]
	stp	x8, x9, [sp, #64]
	stp	x10, x11, [sp, #80]
	stp	x12, x13, [sp, #96]
	stp	x14, x15, [sp, #112]
	stp	x16, x17, [sp, #128]
	stp	x18, x19, [sp, #144]
	stp	x20, x21, [sp, #160]
	stp	x22, x23, [sp, #176]
	stp	x24, x25, [sp, #192]
	stp	x26, x27, [sp, #208]
	str	x28, [sp, #224]
	mov	x0, x29
	mov	x1, sp
	bl	exc_handler
	ldp	x0, x1, [sp, #0]
	ldp	x2, x3, [sp, #16]
	ldp	x4, x5, [sp, #32]
	ldp	x6, x7, [sp, #48]
	ldp	x8, x9, [sp, #64]
	ldp	x10, x11, [sp, #80]
	ldp	x12, x13, [sp, #96]
	ldp	x14, x15, [sp, #112]
	ldp	x16, x17, [sp, #128]
	ldp	x18, x19, [sp, #144]
	ldp	x20, x21, [sp, #160]
	ldp	x22, x23, [sp, #176]
	ldp	x24, x25, [sp, #192]
	ldp	x26, x27, [sp, #208]
	ldr	x28, [sp, #224]
	add	sp, sp, #(30 * 8)
	ldp	x29, x30, [sp], #16
	eret
