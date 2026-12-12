# MediaTek MT6878 (Dimensity 7300, Volla Phone Plinius Plus / ansuz), for open-mapple mkadt.py.
NAMES = dict(platform='mapple,platform', io='mapple-io', display='mapple,display', fbcon='mapple-fbcon',
             ufs='mapple-ufs', firmware='mapple-shim')
ROOT_COMPAT = 'qcom,sm7150'
CPU_COMPAT = ('qcom,kryo470', 'ARM,v8')
GICD = (0x0c000000, 0x40000)
GICR = (0x0c040000, 0x200000)
TIMEBASE = 13000000
VTIMER_INTID = 27
CPU_HZ = (2000000000, 2500000000)       # 4x Cortex-A55, 4x Cortex-A78
BIG_FROM = 4
UFS = ('mediatek,mt8183-ufshci', 0x112b0000, 0x4000)   # ufshci@112b0000 (UFSHCI 3.1)
