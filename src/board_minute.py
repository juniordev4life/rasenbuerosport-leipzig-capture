"""Auswahl zwischen zwei OCR-Lesungen einer Tafel-Minute (ohne cv2/Tesseract,
damit es ohne Frames testbar ist). Genutzt von build_hud_timeline."""


def _is_subsequence(short, long):
    it = iter(long)
    return all(ch in it for ch in short)


def pick_digit_minute(word_text, line_text):
    """Waehlt zwischen psm 8 (ein Wort) und psm 7 (eine Zeile) fuer "MM'".

    Gemessen an cross_nation-Tafeln mit bekannter Minute (2026-12-16): psm 8
    verliert die "1" vor dem Apostroph (11'->1', 61'->6', 71'->7', 21'->nichts),
    psm 7 liest die "7" dagegen als "1" (77'->17'). psm 7 gilt darum nur, wenn
    es die psm-8-Lesung plus zusaetzliche Ziffern ist; sonst gilt psm 8.

    @param {str} word_text - Ziffern aus psm 8
    @param {str} line_text - Ziffern aus psm 7
    @returns {str} die gewaehlte Ziffernfolge (ggf. leer)
    @example
    pick_digit_minute("1", "11")    # -> "11"
    pick_digit_minute("77", "17")   # -> "77"
    """
    if len(line_text) > len(word_text) and _is_subsequence(word_text, line_text):
        return line_text
    return word_text or line_text
