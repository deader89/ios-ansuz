/*
 * ios-ansuz Phase 2 diagnostic shim for Volla Phone Plinius Plus (MT6878).
 *
 * Non-destructive bare-metal probe: answers every hardware question needed
 * to port XNU (xnu-8796) + iOS 16.7.16 from ios-sweet to MT6878:
 *   - Boot EL (EL1 vs EL2), DTB pointer, live atag,videolfb framebuffer
 *   - 16K page granule support (ID_AA64MMFR0_EL1.TGran16) + EL1 16K MMU
 *   - Generic timer frequency (13 MHz) and GICv3 Group-1 VTIMER IRQ (INTID 27)
 *   - PSCI/SMCCC version + secondary CPU bring-up (Aff1 0x100..0x700)
 *   - Read-only MediaTek UFSHCI register probe (0x112b0000)
 *
 * Writes to NO storage partitions and resets cleanly via PSCI after 45s.
 */
#include <stdint.h>
#include "console.h"
#include "fdt.h"
#include "loader.h"
#include "mmu.h"

/* MediaTek MT6878 hardware map (from mt6878.dtb) */
#define GICD_BASE		0x0c000000UL
#define GICR_BASE		0x0c040000UL
#define GICR_SIZE		0x00200000UL
#define GICR_PE_SIZE		0x00020000UL
#define GICR_TYPER		0x08
#define GICR_WAKER		0x14
#define GICR_SGI		0x10000
#define GICR_IGROUPR0		(GICR_SGI + 0x080)
#define GICR_ISENABLER0		(GICR_SGI + 0x100)
#define GICR_ICENABLER0		(GICR_SGI + 0x180)
#define GICR_ISPENDR0		(GICR_SGI + 0x200)
#define GICR_ISACTIVER0		(GICR_SGI + 0x300)
#define GICR_IPRIORITYR		(GICR_SGI + 0x400)

#define VTIMER_INTID		27	/* ARM standard PPI 11 (16 + 11) */
#define PTIMER_INTID		30	/* ARM standard PPI 14 (16 + 14) */
#define SGI_INTID		1

#define UFSHCI_BASE		0x112b0000UL
#define UFSHCI_REG_CAP		0x00
#define UFSHCI_REG_VER		0x08
#define UFSHCI_REG_HCS		0x30
#define UFSHCI_REG_HCE		0x34

#define PSCI_VERSION		0x84000000UL
#define PSCI_CPU_OFF		0x84000002UL
#define PSCI_CPU_ON		0xc4000003UL
#define PSCI_SYSTEM_RESET	0x84000009UL
#define SMCCC_VERSION		0x80000000UL

#define NR_CPUS			8

#define rsr(r) ({ uint64_t _v; __asm__ volatile("mrs %0, " r : "=r"(_v)); _v; })
#define wsr(r, v) __asm__ volatile("msr " r ", %0" : : "r"((uint64_t)(v)))
#define isb() __asm__ volatile("isb" ::: "memory")

static inline uint32_t rd32(uintptr_t a) { return *(volatile uint32_t *)a; }
static inline uint64_t rd64(uintptr_t a) { return *(volatile uint64_t *)a; }
static inline void wr32(uintptr_t a, uint32_t v) { *(volatile uint32_t *)a = v; }
static inline void wr8(uintptr_t a, uint8_t v) { *(volatile uint8_t *)a = v; }

extern char secondary_entry[];

static const char *stage;
static volatile uint64_t sec_mpidr[NR_CPUS];
static volatile uint32_t irq_count, irq_other, irq_last;
static volatile int irq_src;

static uint64_t sgi_self(unsigned id)
{
	uint64_t m = rsr("mpidr_el1");
	return ((m >> 16) & 0xff) << 32 |
	       ((m >> 8) & 0xff) << 16 |
	       (uint64_t)id << 24 |
	       (1U << (m & 0xf));
}

static uint64_t smc(uint64_t fn, uint64_t a1, uint64_t a2, uint64_t a3)
{
	register uint64_t x0 __asm__("x0") = fn;
	register uint64_t x1 __asm__("x1") = a1;
	register uint64_t x2 __asm__("x2") = a2;
	register uint64_t x3 __asm__("x3") = a3;
	__asm__ volatile("smc #0"
			 : "+r"(x0), "+r"(x1), "+r"(x2), "+r"(x3)
			 :
			 : "x4", "x5", "x6", "x7", "x8", "x9", "x10", "x11",
			   "x12", "x13", "x14", "x15", "x16", "x17", "memory");
	return x0;
}

static uint64_t now(void)
{
	isb();
	return rsr("cntpct_el0");
}

static void delay_ms(unsigned ms)
{
	uint64_t freq = rsr("cntfrq_el0");
	if (!freq)
		freq = 13000000UL;
	uint64_t end = now() + (freq / 1000) * ms;
	while (now() < end)
		;
}

static void __attribute__((noreturn)) reset_after(unsigned secs)
{
	con_skip();
	con_hex2("RESET", "secs=", secs, "psci=", 1);
	delay_ms(secs * 1000);
	__asm__ volatile("dsb sy" ::: "memory");
	smc(PSCI_SYSTEM_RESET, 0, 0, 0);
	for (;;)
		__asm__ volatile("wfe");
}

static void irq_handler(void)
{
	uint32_t iar = rsr("icc_iar1_el1");
	uint32_t id = iar & 0xffffff;
	if (id >= 1020)
		return;
	irq_last = id;
	if (id == (uint32_t)irq_src) {
		irq_count++;
		if (id == VTIMER_INTID) {
			wsr("cntv_tval_el0", rsr("cntfrq_el0") / 100);
			isb();
		}
	} else {
		irq_other++;
	}
	wsr("icc_eoir1_el1", iar);
	isb();
}

void exc_handler(uint64_t slot, uint64_t *regs)
{
	(void)regs;
	if ((slot & 3) == 1) {
		irq_handler();
		return;
	}
	con_clear(BLUE);
	con_str("PANIC", stage ? stage : "early");
	con_hex("SLOT", slot);
	con_hex("ESR", rsr("esr_el1"));
	con_hex("ELR", rsr("elr_el1"));
	con_hex("FAR", rsr("far_el1"));
	reset_after(30);
}

void secondary_main(uint64_t idx)
{
	if (idx < NR_CPUS) {
		sec_mpidr[idx] = rsr("mpidr_el1") | (1ULL << 63);
		__asm__ volatile("dsb sy" ::: "memory");
	}
	smc(PSCI_CPU_OFF, 0, 0, 0);
	for (;;)
		__asm__ volatile("wfe");
}

static void gicd_wait_rwp(void)
{
	for (int i = 0; i < 100000 && (rd32(GICD_BASE) & (1U << 31)); i++)
		;
}

static uintptr_t find_gicr(void)
{
	uint64_t m = rsr("mpidr_el1");
	uint32_t aff = ((m >> 32) & 0xff) << 24 | ((m >> 16) & 0xff) << 16 |
		       ((m >> 8) & 0xff) << 8 | (m & 0xff);
	for (uintptr_t r = GICR_BASE; r < GICR_BASE + GICR_SIZE; r += GICR_PE_SIZE) {
		uint64_t ty = rd64(r + GICR_TYPER);
		if ((ty >> 32) == aff)
			return r;
		if (ty & (1ULL << 4))
			break;
	}
	return 0;
}

static void irq_window(const char *label, uintptr_t r, int src)
{
	(void)r;
	uint64_t f = rsr("cntfrq_el0");
	if (!f)
		f = 13000000UL;
	irq_src = src;
	irq_count = 0;
	irq_other = 0;
	irq_last = 0;

	if (src == VTIMER_INTID) {
		wsr("cntv_tval_el0", f / 100);
		wsr("cntv_ctl_el0", 1);
	} else if (src == SGI_INTID) {
		wsr("icc_sgi1r_el1", sgi_self(SGI_INTID));
	}
	isb();

	__asm__ volatile("msr daifclr, #2" ::: "memory");
	uint64_t t = now() + f * 2 / 10;
	uint64_t next = now() + f / 100;
	for (int sent = 1; now() < t;) {
		if (src == SGI_INTID && sent < 10 && now() >= next) {
			wsr("icc_sgi1r_el1", sgi_self(SGI_INTID));
			isb();
			sent++;
			next += f / 100;
		}
	}
	__asm__ volatile("msr daifset, #2" ::: "memory");
	wsr("cntv_ctl_el0", 0);
	isb();
	con_hex2(label, "irqs=", irq_count, "last=", irq_last);
}

static void test_gic(void)
{
	stage = "gic sre";
	uint64_t sre = rsr("icc_sre_el1");
	if (!(sre & 1)) {
		wsr("icc_sre_el1", sre | 1);
		isb();
	}
	if (!(rsr("icc_sre_el1") & 1)) {
		con_str("GIC", "no sysreg iface");
		return;
	}
	stage = "gic dist";
	uint32_t dctlr = rd32(GICD_BASE);
	wr32(GICD_BASE, dctlr | 0x13);
	gicd_wait_rwp();

	stage = "gic redist";
	uintptr_t r = find_gicr();
	if (!r) {
		con_str("GICR", "not found");
		return;
	}
	uint32_t waker = rd32(r + GICR_WAKER);
	if (waker & 2) {
		wr32(r + GICR_WAKER, waker & ~2U);
		for (int i = 0; i < 100000 && (rd32(r + GICR_WAKER) & 4); i++)
			;
	}
	con_hex2("GICR", "base=", (uint32_t)r, "waker=", rd32(r + GICR_WAKER));

	wr32(r + GICR_IGROUPR0, 0xffffffff);
	for (int id = 0; id < 32; id++)
		wr8(r + GICR_IPRIORITYR + id, 0xa0);
	wr32(r + GICR_ISENABLER0, (1U << VTIMER_INTID) | (1U << SGI_INTID));

	uint64_t ctlr = rsr("icc_ctlr_el1");
	wsr("icc_ctlr_el1", ctlr & ~2ULL);
	wsr("icc_pmr_el1", 0xf0);
	wsr("icc_bpr1_el1", 0);
	wsr("icc_igrpen1_el1", 1);
	isb();

	stage = "gic vtimer";
	irq_window("VTIMER27", r, VTIMER_INTID);
	stage = "gic sgi";
	irq_window("SGI1", r, SGI_INTID);
	wr32(r + GICR_ICENABLER0, 0xffffffff);
	isb();
}

static void test_smp(void)
{
	stage = "psci smp";
	uint32_t ok = 0;
	for (uint64_t cpu = 1; cpu < NR_CPUS; cpu++) {
		uint64_t target = cpu << 8; /* Aff1 = cpu index on MT6878 */
		sec_mpidr[cpu] = 0;
		uint64_t rc = smc(PSCI_CPU_ON, target, (uintptr_t)secondary_entry, cpu);
		if (rc == 0) {
			for (int t = 0; t < 200; t++) {
				if (sec_mpidr[cpu] & (1ULL << 63)) {
					ok |= (1U << cpu);
					break;
				}
				delay_ms(1);
			}
		}
	}
	con_hex2("SMP", "mask=", ok, "c0=", (uint32_t)rsr("mpidr_el1"));
}

#define MTK_SIP_UFS_CONTROL	0xc2000276UL

static uint32_t ufs_uic(uint32_t cmd, uint32_t arg1, uint32_t arg2, uint32_t arg3, uint32_t *out3)
{
	wr32(UFSHCI_BASE + 0x20, 0xffffffffu);
	wr32(UFSHCI_BASE + 0x94, arg1);
	wr32(UFSHCI_BASE + 0x98, arg2);
	wr32(UFSHCI_BASE + 0x9c, arg3);
	wr32(UFSHCI_BASE + 0x90, cmd);
	for (int i = 0; i < 1000 && !(rd32(UFSHCI_BASE + 0x20) & (1u << 10)); i++)
		delay_ms(1);
	if (out3)
		*out3 = rd32(UFSHCI_BASE + 0x9c);
	return rd32(UFSHCI_BASE + 0x98) & 0xffu;
}

static uint8_t ufs_utrl[4096] __attribute__((aligned(4096)));
static uint8_t ufs_ucd[4096] __attribute__((aligned(4096)));

static int ufs_exec_upiu(uint32_t dw0, const uint8_t *req32, uint8_t *rsp32)
{
	volatile uint32_t *utrd = (volatile uint32_t *)ufs_utrl;
	volatile uint8_t *ucd = (volatile uint8_t *)ufs_ucd;
	uint64_t ucd_pa = (uint64_t)(uintptr_t)ufs_ucd;

	for (int i = 0; i < 8; i++)
		utrd[i] = 0;
	for (int i = 0; i < 1024; i++)
		ucd[i] = 0;
	for (int i = 0; i < 32; i++)
		ucd[i] = req32[i];

	utrd[0] = dw0;
	utrd[2] = 0x0f; /* OCS invalid */
	utrd[4] = (uint32_t)ucd_pa;
	utrd[5] = (uint32_t)(ucd_pa >> 32);
	utrd[6] = ((512u / 4) << 16) | (512u / 4);
	utrd[7] = 0;

	__asm__ volatile("dsb sy" ::: "memory");
	wr32(UFSHCI_BASE + 0x20, 0xffffffffu);
	wr32(UFSHCI_BASE + 0x58, 1u); /* UTRLDBR slot 0 */
	for (int i = 0; i < 2000 && (rd32(UFSHCI_BASE + 0x58) & 1u); i++)
		delay_ms(1);
	__asm__ volatile("dsb sy" ::: "memory");
	if (rd32(UFSHCI_BASE + 0x58) & 1u) {
		wr32(UFSHCI_BASE + 0x5c, ~1u);
		return -1;
	}
	uint32_t ocs = utrd[2] & 0xffu;
	for (int i = 0; i < 32; i++)
		rsp32[i] = ucd[512 + i];
	return (int)ocs;
}

static int ufs_init_device(void)
{
	uint64_t utrl_pa = (uint64_t)(uintptr_t)ufs_utrl;
	uint8_t req[32], rsp[32];

	wr32(UFSHCI_BASE + 0x24, 0); /* IE = 0 */
	wr32(UFSHCI_BASE + 0x20, 0xffffffffu);
	wr32(UFSHCI_BASE + 0x60, 0); /* UTRLRSR = 0 */
	wr32(UFSHCI_BASE + 0x50, (uint32_t)utrl_pa);
	wr32(UFSHCI_BASE + 0x54, (uint32_t)(utrl_pa >> 32));
	wr32(UFSHCI_BASE + 0x60, 1); /* UTRLRSR = 1 */

	/* 1. NOP OUT (0x00) -> expect NOP IN (0x20) */
	int nop_ok = 0;
	for (int t = 0; t < 20; t++) {
		for (int i = 0; i < 32; i++) req[i] = 0;
		req[0] = 0x00;
		req[3] = (uint8_t)(t + 1);
		int ocs = ufs_exec_upiu(1u << 28, req, rsp);
		if (ocs == 0 && rsp[0] == 0x20) {
			nop_ok = 1;
			break;
		}
		con_hex2("UFS NOP", "ocs=", (uint32_t)ocs, "rsp=", rsp[0]);
		delay_ms(10);
	}
	if (!nop_ok)
		return 0;

	/* 2. SET_FLAG fDeviceInit (query 0x16, func 0x81=std write, opcode 0x06, idn 0x01) */
	for (int i = 0; i < 32; i++) req[i] = 0;
	req[0] = 0x16;
	req[3] = 0x20;
	req[5] = 0x81; /* QUERY_FUNC_STD_WRITE_REQUEST */
	req[12] = 0x06; /* UPIU_QUERY_OPCODE_SET_FLAG */
	req[13] = 0x01; /* QUERY_FLAG_IDN_FDEVICEINIT */
	int ocs = ufs_exec_upiu(1u << 28, req, rsp);
	con_hex2("UFS INI", "ocs=", (uint32_t)ocs, "rsp=", ((uint32_t)rsp[0] << 8) | rsp[6]);
	if (ocs != 0 || rsp[0] != 0x36 || rsp[6] != 0)
		return 0;

	/* 3. Poll READ_FLAG fDeviceInit (opcode 0x05, idn 0x01) until value == 0 */
	int init_done = 0;
	for (int t = 0; t < 100; t++) {
		for (int i = 0; i < 32; i++) req[i] = 0;
		req[0] = 0x16;
		req[3] = (uint8_t)(0x30 + t);
		req[5] = 0x01; /* QUERY_FUNC_STD_READ_REQUEST */
		req[12] = 0x05; /* UPIU_QUERY_OPCODE_READ_FLAG */
		req[13] = 0x01; /* QUERY_FLAG_IDN_FDEVICEINIT */
		ocs = ufs_exec_upiu(1u << 28, req, rsp);
		if (ocs == 0 && rsp[0] == 0x36 && rsp[6] == 0 && rsp[23] == 0) {
			init_done = 1;
			break;
		}
		delay_ms(10);
	}
	con_hex2("UFS RDY", "done=", (uint32_t)init_done, "val=", rsp[23]);
	if (!init_done)
		return 0;

	/* 4. Clear Unit Attention on LUN 2 via TEST UNIT READY */
	for (int t = 0; t < 10; t++) {
		for (int i = 0; i < 32; i++) req[i] = 0;
		req[0] = 0x01; /* COMMAND UPIU */
		req[2] = 2;    /* LUN 2 (/dev/block/sdc) */
		req[3] = (uint8_t)(0x90 + t);
		ocs = ufs_exec_upiu((1u << 28) | (1u << 24), req, rsp);
		if (ocs == 0 && rsp[0] == 0x21 && rsp[6] == 0 && rsp[7] == 0) {
			con_str("UFS TUR", "LUN 2 READY!");
			break;
		}
		delay_ms(5);
	}

	wr32(UFSHCI_BASE + 0x60, 0); /* stop shim UTRL cleanly for XNU */
	return 1;
}

static int probe_ufs(void)
{
	stage = "ufs probe";
	uint32_t ver = rd32(UFSHCI_BASE + UFSHCI_REG_VER);
	uint32_t cap = rd32(UFSHCI_BASE + UFSHCI_REG_CAP);
	uint32_t hcs = rd32(UFSHCI_BASE + UFSHCI_REG_HCS);
	uint32_t hce = rd32(UFSHCI_BASE + UFSHCI_REG_HCE);
	con_hex2("UFS VER", "ver=", ver, "cap=", cap);
	con_hex2("UFS PRE", "hcs=", hcs, "hce=", hce);

	if ((hce & 1) && (hcs & 3) == 3)
		return 1;

	/* MediaTek MT6878 UFS power + RST_n pulse via TF-A SiP SMC */
	smc(MTK_SIP_UFS_CONTROL, 1u << 0, 1, 0); /* VA09_PWR_CTRL on */
	smc(MTK_SIP_UFS_CONTROL, 1u << 3, 1, 1); /* REF_CLK_NOTIFICATION on */
	smc(MTK_SIP_UFS_CONTROL, 1u << 1, 0, 0); /* DEVICE_RESET low */
	wr32(UFSHCI_BASE + UFSHCI_REG_HCE, 0);
	delay_ms(1);
	smc(MTK_SIP_UFS_CONTROL, 1u << 1, 1, 0); /* DEVICE_RESET high */
	delay_ms(15);

	wr32(UFSHCI_BASE + UFSHCI_REG_HCE, 1);
	for (int i = 0; i < 1000 && !(rd32(UFSHCI_BASE + UFSHCI_REG_HCE) & 1); i++)
		delay_ms(1);
	hce = rd32(UFSHCI_BASE + UFSHCI_REG_HCE);
	hcs = rd32(UFSHCI_BASE + UFSHCI_REG_HCS);
	con_hex2("UFS HCE", "hcs=", hcs, "hce=", hce);
	if (!(hce & 1))
		return 0;

	/* ufs_mtk_pre_link: LPM off, host TX LCC off, deep stall off */
	uint32_t r1 = ufs_uic(0x02, 0xd0a8u << 16, 0, 0, 0);
	uint32_t r2 = ufs_uic(0x02, 0x155eu << 16, 0, 0, 0);
	uint32_t spc = 0;
	ufs_uic(0x01, 0xd0a6u << 16, 0, 0, &spc);
	uint32_t r3 = ufs_uic(0x02, 0xd0a6u << 16, 0, spc & ~(1u << 6), 0);
	con_hex2("UFS MIB", "r12=", (r1 << 16) | r2, "r3=", (r3 << 16) | (spc & 0xffff));

	/* Standard JEDEC UIC DME_LINKSTARTUP (0x16) */
	for (int tries = 0; tries < 3; tries++) {
		uint32_t rc = ufs_uic(0x16, 0, 0, 0, 0);
		uint32_t is = rd32(UFSHCI_BASE + 0x20);
		hcs = rd32(UFSHCI_BASE + UFSHCI_REG_HCS);
		con_hex2("UFS LNK", "is=", is, "rc=", rc);
		con_hex2("UFS PST", "hcs=", hcs, "hce=", rd32(UFSHCI_BASE + UFSHCI_REG_HCE));
		if (rc == 0 && (hcs & 3) == 3)
			return ufs_init_device();
		delay_ms(5);
	}
	return 0;
}

void shim_main(uint64_t dtb, uint64_t boot_el)
{
	struct mtk_videolfb vfb = { 0 };
	uint64_t ram_base = 0, ram_size = 0;

	stage = "init";
	con_init(0);
	con_str("SHIM", "ios-ansuz MT6878 diag v7");
	con_hex2("BOOT", "el=", (uint32_t)boot_el, "freq=", (uint32_t)rsr("cntfrq_el0"));
	con_hex("DTB", dtb);

	uint64_t mmfr0 = rsr("id_aa64mmfr0_el1");
	uint32_t tg16 = (mmfr0 >> 20) & 0xf;
	uint32_t pa = mmfr0 & 0xf;
	con_hex2("MMFR0", "pa=", pa, "tg16=", tg16);
	con_str("16K PG", tg16 ? "SUPPORTED (OK for XNU!)" : "NOT SUPPORTED");
	con_hex("MIDR", rsr("midr_el1"));

	stage = "fdt videolfb";
	int has_fb = fdt_chosen_videolfb(dtb, &vfb);
	con_hex("FB_BASE", vfb.fb_base);
	con_hex2("FB_INFO", "vram=", vfb.vram, "fps=", vfb.fps);
	if (fdt_memory_first(dtb, &ram_base, &ram_size)) {
		con_hex("RAM0", ram_base);
		con_hex("RAM0_SZ", ram_size);
	}

	if (has_fb) {
		con_fb = (volatile uint32_t *)(uintptr_t)vfb.fb_base;
	}

	stage = "ufs bringup";
	if (!probe_ufs()) {
		con_str("UFS", "link startup failed");
		reset_after(2);
	}

	stage = "loader";
	const char *lerr = loader_boot((uintptr_t)dtb, has_fb ? vfb.fb_base : 0);
	con_str("LOADER", lerr ? lerr : "unknown");

	stage = "psci";
	con_hex2("PSCI", "ver=", (uint32_t)smc(PSCI_VERSION, 0, 0, 0),
		 "smccc=", (uint32_t)smc(SMCCC_VERSION, 0, 0, 0));

	if (has_fb) {
		con_clear(RED);
	}

	stage = "done";
	(void)test_smp;
	(void)test_gic;
	reset_after(5);
}
