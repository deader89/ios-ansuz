#pragma once
#include <stdint.h>

struct mtk_videolfb {
	uint64_t fb_base;
	uint32_t islcmfound;
	uint32_t fps;
	uint32_t vram;
};

int fdt_chosen_u64(uintptr_t fdt, const char *prop, uint64_t *out);
int fdt_chosen_videolfb(uintptr_t fdt, struct mtk_videolfb *out);
int fdt_memory_first(uintptr_t fdt, uint64_t *base, uint64_t *size);
