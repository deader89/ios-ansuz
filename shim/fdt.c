/*
 * Minimal flattened-device-tree parser for MediaTek LK / ABM live FDT.
 * Reads /chosen properties (including MediaTek's atag,videolfb) and /memory.
 */
#include "fdt.h"

#define FDT_MAGIC	0xd00dfeed
#define FDT_BEGIN_NODE	1
#define FDT_END_NODE	2
#define FDT_PROP	3
#define FDT_NOP		4
#define FDT_END		9

static uint32_t be32(uintptr_t a)
{
	return __builtin_bswap32(*(volatile uint32_t *)a);
}

static uint32_t le32(uintptr_t a)
{
	return *(volatile uint32_t *)a;
}

static uint64_t le64(uintptr_t a)
{
	uint64_t lo = le32(a);
	uint64_t hi = le32(a + 4);
	return lo | (hi << 32);
}

static int streq(const char *a, const char *b)
{
	while (*a && *a == *b)
		a++, b++;
	return *a == *b;
}

static int strprefix(const char *s, const char *pfx)
{
	while (*pfx) {
		if (*s++ != *pfx++)
			return 0;
	}
	return 1;
}

static uintptr_t align4(uintptr_t a)
{
	return (a + 3) & ~3UL;
}

static uintptr_t skip_str(uintptr_t p)
{
	while (*(volatile char *)p)
		p++;
	return p + 1;
}

static int fdt_find_prop(uintptr_t fdt, const char *node_pfx, const char *prop,
			 uintptr_t *val_out, uint32_t *len_out)
{
	if (!fdt || be32(fdt) != FDT_MAGIC)
		return 0;
	uintptr_t p = fdt + be32(fdt + 8);
	uintptr_t strings = fdt + be32(fdt + 12);
	int depth = 0, in_node = 0;

	for (;;) {
		uint32_t tok = be32(p);
		p += 4;
		switch (tok) {
		case FDT_BEGIN_NODE: {
			const char *name = (const char *)p;
			depth++;
			in_node = depth == 2 && strprefix(name, node_pfx);
			p = align4(skip_str(p));
			break;
		}
		case FDT_END_NODE:
			if (in_node)
				in_node = 0;
			depth--;
			break;
		case FDT_PROP: {
			uint32_t len = be32(p), nameoff = be32(p + 4);
			uintptr_t val = p + 8;
			if (in_node && streq((const char *)(strings + nameoff), prop)) {
				*val_out = val;
				*len_out = len;
				return 1;
			}
			p = align4(val + len);
			break;
		}
		case FDT_NOP:
			break;
		default:
			return 0;
		}
	}
}

int fdt_chosen_u64(uintptr_t fdt, const char *prop, uint64_t *out)
{
	uintptr_t val;
	uint32_t len;
	if (!fdt_find_prop(fdt, "chosen", prop, &val, &len))
		return 0;
	if (len == 4)
		*out = be32(val);
	else if (len == 8)
		*out = (uint64_t)be32(val) << 32 | be32(val + 4);
	else
		return 0;
	return 1;
}

int fdt_chosen_videolfb(uintptr_t fdt, struct mtk_videolfb *out)
{
	uintptr_t val;
	uint32_t len;
	if (!fdt_find_prop(fdt, "chosen", "atag,videolfb", &val, &len))
		return 0;
	if (len < 20)
		return 0;
	/* MediaTek stores struct tag_videolfb in native little-endian */
	out->fb_base = le64(val + 0);
	out->islcmfound = le32(val + 8);
	out->fps = le32(val + 12);
	out->vram = le32(val + 16);
	return out->fb_base != 0;
}

int fdt_memory_first(uintptr_t fdt, uint64_t *base, uint64_t *size)
{
	uintptr_t val;
	uint32_t len;
	if (!fdt_find_prop(fdt, "memory", "reg", &val, &len))
		return 0;
	if (len < 16)
		return 0;
	*base = (uint64_t)be32(val + 0) << 32 | be32(val + 4);
	*size = (uint64_t)be32(val + 8) << 32 | be32(val + 12);
	return 1;
}
