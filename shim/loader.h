#pragma once
#include <stdint.h>

const char *loader_boot(uintptr_t dtb, uint64_t fb_base);
