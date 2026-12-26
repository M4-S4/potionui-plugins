from functools import lru_cache

MAKER = "NVIDIA "
REFERENCE = "GeForce RTX 4070 Ti"
BF16_PER_FP32 = 4
A100 = 312 / BF16_PER_FP32
H100 = 1979 / 2 / BF16_PER_FP32
H100_PCIE = 1513 / 2 / BF16_PER_FP32
H100_NVL = 1671 / 2 / BF16_PER_FP32
SPECIFICATIONS = {
    "GeForce RTX 3060": (12.74, 360),
    "GeForce RTX 3060 Ti": (16.2, 448),
    "GeForce RTX 3070": (20.31, 448),
    "GeForce RTX 3070 Ti": (21.7, 608),
    "GeForce RTX 3080": (29.77, 760),
    "GeForce RTX 3080 Ti": (34.1, 912),
    "GeForce RTX 3090": (35.58, 936),
    "GeForce RTX 3090 Ti": (39.99, 1008),
    "GeForce RTX 4060": (15.11, 272),
    "GeForce RTX 4060 Ti": (22.06, 288),
    "GeForce RTX 4070": (29.15, 504),
    REFERENCE: (40.09, 504),
    "GeForce RTX 4070 Ti SUPER": (44.1, 672),
    "GeForce RTX 4080": (48.74, 716.8),
    "GeForce RTX 4080 SUPER": (51.3, 736),
    "GeForce RTX 4090": (82.58, 1008),
    "GeForce RTX 5060": (19.2, 448),
    "GeForce RTX 5070": (30.9, 672),
    "GeForce RTX 5070 Ti": (43.9, 896),
    "GeForce RTX 5080": (56.3, 960),
    "GeForce RTX 5090": (104.8, 1792),
    "RTX A4000": (19.17, 448),
    "RTX A4500": (23.656, 640),
    "RTX A5000": (27.772, 768),
    "RTX A6000": (38.709, 768),
    "RTX 4000 Ada Generation": (26.73, 360),
    "RTX 5000 Ada Generation": (65.28, 576),
    "RTX 6000 Ada Generation": (91, 960),
    "RTX PRO 4000 Blackwell": (40, 672),
    "RTX PRO 5000 Blackwell": (65, 1344),
    "RTX PRO 5000 Blackwell 72GB": (65, 1344),
    "RTX PRO 6000 Blackwell Workstation Edition": (125, 1792),
    "RTX PRO 6000 Blackwell Max-Q Workstation Edition": (110, 1792),
    "RTX PRO 6000 Blackwell Server Edition": (120, 1597),
    "A40": (37.4, 696),
    "L40S": (91.6, 864),
    "A100-PCIE-40GB": (A100, 1555),
    "A100-SXM4-40GB": (A100, 1555),
    "A100 80GB PCIe": (A100, 1935),
    "A100-SXM4-80GB": (A100, 2039),
    "H100 PCIe": (H100_PCIE, 2000),
    "H100 80GB HBM3": (H100, 3350),
    "H100 NVL": (H100_NVL, 3900),
    "H200": (H100, 4800),
    "H200 NVL": (H100_NVL, 4800),
}


def short(name):
    return None if name is None else name.removeprefix(MAKER)


@lru_cache(maxsize=1)
def installed():
    import torch

    return short(torch.cuda.get_device_name(0)) if torch.cuda.is_available() else None


def time_factors(name):
    if name not in SPECIFICATIONS:
        return None
    return sorted(reference / own for reference, own in zip(SPECIFICATIONS[REFERENCE], SPECIFICATIONS[name]))
