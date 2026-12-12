/*
 * Minimal text console on the MT6878 LK / ABM splash framebuffer.
 * With MMU off every access is Device memory, so stay aligned (-mstrict-align).
 */
#include "console.h"
#include "font.h"

#define SCALE		3
#define CH_W		(8 * SCALE)
#define CH_H		(16 * SCALE)
#define MARGIN		24
#define LABEL_COLS	9

/* Exact MT6878 console-ramoops-0: 0x480af000, sig=0x43474244 (DBGC).
 * MMU is OFF (Device-nGnRnE), so stores go straight to DRAM without dc cvac.
 */
#define RAMOOPS_CON_BASE	0x480af000UL
#define RAMOOPS_CON_MAX		0x3ffe0U
#define RAMOOPS_CON_SIG		0x43474244U

struct ramoops_hdr {
	uint32_t sig;
	uint32_t start;
	uint32_t size;
	uint8_t data[];
};

static uint32_t ramoops_pos;
static int ramoops_ready;

static void ramoops_init(void)
{
	volatile struct ramoops_hdr *h = (volatile struct ramoops_hdr *)RAMOOPS_CON_BASE;
	h->sig = RAMOOPS_CON_SIG;
	h->start = 0;
	h->size = 0;
	ramoops_pos = 0;
	ramoops_ready = 1;
	__asm__ volatile("dsb sy" ::: "memory");
}

static void ramoops_putc(char c)
{
	volatile struct ramoops_hdr *h = (volatile struct ramoops_hdr *)RAMOOPS_CON_BASE;
	if (!ramoops_ready || ramoops_pos >= RAMOOPS_CON_MAX)
		return;
	h->data[ramoops_pos++] = (uint8_t)c;
	h->start = ramoops_pos;
	h->size = ramoops_pos;
}

static void ramoops_puts(const char *s)
{
	if (!ramoops_ready)
		return;
	while (*s)
		ramoops_putc(*s++);
	__asm__ volatile("dsb sy" ::: "memory");
}

volatile uint32_t *con_fb;
static uint32_t con_bg;
static int row;

void con_init(uintptr_t fb_phys)
{
	if (!ramoops_ready)
		ramoops_init();
	con_fb = (volatile uint32_t *)fb_phys;
}

void con_flush(void)
{
	__asm__ volatile("dsb sy" ::: "memory");
}

void con_clear(uint32_t bg)
{
	if (!con_fb)
		return;
	for (int y = 0; y < FB_H; y++) {
		volatile uint32_t *line = con_fb + y * (FB_STRIDE / 4);
		for (int x = 0; x < FB_W; x++)
			line[x] = bg;
	}
	con_bg = bg;
	row = 0;
}

static void put_char(int col, char ch, uint32_t fg)
{
	if (!con_fb)
		return;
	if (ch < 0x20 || ch > 0x7e)
		ch = '?';
	const unsigned char *g = font8x16[ch - 0x20];
	int x0 = MARGIN + col * CH_W, y0 = MARGIN + row * CH_H;
	if (x0 + CH_W > FB_W || y0 + CH_H > FB_H)
		return;
	for (int gy = 0; gy < 16; gy++)
		for (int gx = 0; gx < 8; gx++) {
			uint32_t c = (g[gy] & (0x80 >> gx)) ? fg : con_bg;
			for (int sy = 0; sy < SCALE; sy++) {
				volatile uint32_t *p = con_fb + (y0 + gy * SCALE + sy) * (FB_STRIDE / 4)
						       + x0 + gx * SCALE;
				for (int sx = 0; sx < SCALE; sx++)
					p[sx] = c;
			}
		}
}

static int put_str(int col, const char *s, uint32_t fg)
{
	while (*s)
		put_char(col++, *s++, fg);
	return col;
}

static void fmt_hex(char *buf, uint64_t v, int digits)
{
	static const char hex[] = "0123456789ABCDEF";
	for (int i = 0; i < digits; i++)
		buf[i] = hex[(v >> (4 * (digits - 1 - i))) & 0xf];
	buf[digits] = 0;
}

void con_skip(void)
{
	row++;
	ramoops_puts("\n");
}

void con_str(const char *label, const char *s)
{
	put_str(0, label, YELLOW);
	put_str(LABEL_COLS, s, WHITE);
	row++;
	ramoops_puts(label);
	ramoops_puts(": ");
	ramoops_puts(s);
	ramoops_puts("\n");
}

void con_hex(const char *label, uint64_t v)
{
	char buf[17];
	fmt_hex(buf, v, 16);
	con_str(label, buf);
}

void con_hex2(const char *label, const char *a, uint32_t va, const char *b, uint32_t vb)
{
	char buf[9];
	int col = put_str(0, label, YELLOW);
	col = col < LABEL_COLS ? LABEL_COLS : col + 1;
	col = put_str(col, a, YELLOW);
	fmt_hex(buf, va, 8);
	col = put_str(col, buf, WHITE);
	ramoops_puts(label);
	ramoops_puts(": ");
	ramoops_puts(a);
	ramoops_puts(buf);
	if (b) {
		col = put_str(col + 1, b, YELLOW);
		fmt_hex(buf, vb, 8);
		put_str(col, buf, WHITE);
		ramoops_puts(" ");
		ramoops_puts(b);
		ramoops_puts(buf);
	}
	ramoops_puts("\n");
	row++;
}
