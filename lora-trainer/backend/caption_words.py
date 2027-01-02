import re

GAP = r"[\s-]+"
COLOR = r"(?:(?:light|dark|pale|deep|bright)[\s-]+)?(?:blue|green|brown|hazel|gr[ae]y|amber|black)"
EYE_COLOR = rf"{COLOR}(?:-{COLOR})?"
NOSE = r"(?:small|big|large|long|short|straight|crooked|hooked|aquiline|button|pointed|pointy|wide|narrow|upturned|flat)"
QUALITY = (
    r"(?:photo|hyper|ultra)[\s-]*realis(?:tic|m)",
    r"(?:4|8|16)k",
    r"u?hd",
    "masterpiece",
    rf"(?:best|high|highest|top|premium){GAP}quality",
    rf"(?:high|ultra{GAP}high){GAP}resolution",
    rf"(?:highly|ultra|extremely|insanely){GAP}detailed",
    rf"award{GAP}winning",
)
TRAITS = (
    "freckle[sd]?",
    "moles?",
    rf"beauty{GAP}(?:mark|spot)s?",
    "birthmarks?",
    "scar(?:s|red)?",
    "dimple[sd]?",
    rf"cleft{GAP}chin",
    rf"{NOSE}{GAP}nose",
    rf"nose{GAP}is{GAP}{NOSE}",
    rf"{EYE_COLOR}{GAP}eye(?:s|d)",
    rf"eyes{GAP}are{GAP}{EYE_COLOR}",
    rf"(?:almond|round){GAP}shaped{GAP}eyes",
    rf"(?:high|prominent|sharp){GAP}cheekbones",
    rf"(?:square|strong|sharp|defined|chiseled){GAP}jaw(?:line)?",
    rf"(?:full|thin|plump){GAP}lips",
    rf"(?:pale|fair|light|dark|olive|tan|tanned|brown|black|white){GAP}(?:skin|skinned|complexion)",
)


def _pattern(expressions):
    return re.compile(rf"(?<!\w)(?:{'|'.join(expressions)})(?!\w)")


QUALITY_WORDS = _pattern(QUALITY)
PERMANENT_TRAITS = _pattern(TRAITS)


def found(pattern, text):
    return list(dict.fromkeys(" ".join(match.group().split()) for match in pattern.finditer(text.lower())))
