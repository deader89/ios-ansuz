/*
 * Minimal 10-instruction MT6878 TOPRGU WDT test:
 * Writes mode-recovery (0x02) to 0x1c00a024 and triggers WDT_SWRST (0x1209)
 * at 0x1c00a014. If LK jumps to us, the phone immediately reboots into Recovery!
 */
	.section .text.head, "ax"
	.globl _head
_head:
	.long	0xfa405a4d		/* MZ magic (Linux ARM64 ccmp nop) */
	b	_start
	.quad	0			/* text_offset */
	.quad	0x10000			/* image_size */
	.quad	0xa			/* flags */
	.quad	0
	.quad	0
	.quad	0
	.ascii	"ARM\x64"
	.long	0

	.text
	.globl _start
_start:
	msr	daifset, #0xf
	/* MT6878 watchdog@1c00a000 (mediatek,mt6589-wdt) */
	movz	x0, #0xa000
	movk	x0, #0x1c00, lsl #16

	/* Set reboot-mode = recovery (2) at +0x24 */
	ldr	w1, [x0, #0x24]
	bic	w1, w1, #0xf
	orr	w1, w1, #0x2
	str	w1, [x0, #0x24]

	/* Enable WDT_MODE (+0x00) = 0x22000005 (KEY | EN | EXT_EN) */
	movz	w1, #0x0005
	movk	w1, #0x2200, lsl #16
	str	w1, [x0, #0x00]

	/* Trigger WDT_SWRST (+0x14) = 0x1209 */
	movz	w1, #0x1209
	str	w1, [x0, #0x14]
	dsb	sy
1:	wfe
	b	1b
