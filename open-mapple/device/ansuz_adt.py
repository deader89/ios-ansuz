# Volla Phone Plinius Plus (ansuz, MediaTek MT6878 / Dimensity 7300) device tree values for open-mapple mkadt.py.

# 12 GB RAM total (0x40000000..0x340000000); mblock[20] 0x200000000..0x300000000 is 4 GiB 100% clean (no EMI carve-outs).
RAM = (0x200000000, 0x100000000)
# LK's framebuffer: 1080x2400 BGRA8888, MTK OVL 32-pixel aligned stride (1088 * 4 = 4352).
FB = dict(base=0xfe20f000, width=1080, height=2400, stride=1088 * 4)
FB['size'] = (FB['stride'] * FB['height'] + 0x3fff) & ~0x3fff
ECID = 0x5357454554000001  # matches existing ByHost IOPlatformUUID A9683613-3704-53F2-95D0-98A8FB574E78
PRODUCT_NAME = 'Volla Phone Plinius Plus'
DISPLAY_GAMUT = 'sRGB'
ABOUT = dict(serial='ANSUZ00000000001', model='PliniusPlus', region='', regulatory='PliniusPlus')


def devices(a, ph, phandle, gic_ph, ecid, flags):
    """Minimal bring-up /arm-io devices for MT6878 (no MT6781 MMIO nodes until MT6878 drivers are added)."""
    return []
