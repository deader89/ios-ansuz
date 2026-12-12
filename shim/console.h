#pragma once
#include <stdint.h>

#define FB_W		1080
#define FB_H		2400
#define FB_STRIDE	(1088 * 4)	/* 32bpp BGRA_8888, MTK OVL 32-px aligned */

#define RED	0xffff0000U
#define BLUE	0xff0000a0U
#define WHITE	0xffffffffU
#define YELLOW	0xffffff00U
#define GREEN	0xff00ff00U
#define DARKBG	0xff101820U

extern volatile uint32_t *con_fb;

void con_init(uintptr_t fb_phys);
void con_flush(void);
void con_clear(uint32_t bg);
void con_skip(void);
void con_str(const char *label, const char *s);
void con_hex(const char *label, uint64_t v);
void con_hex2(const char *label, const char *a, uint32_t va, const char *b, uint32_t vb);
