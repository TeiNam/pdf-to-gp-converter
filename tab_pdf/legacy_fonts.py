"""SMuFL 이전 음악 폰트(Maestro·Opus 등)의 글자를 SMuFL 코드포인트로 옮긴다.

옛 Finale·Sibelius 악보는 음악 기호를 평범한 글자 자리에 넣는다. 같은 기호라도 PDF
생성기에 따라 MacRoman('œ')·Latin-1('Ï')·사설 영역(U+F0CF)으로 나온다. 읽을 때 한 번
옮겨 두면 나머지 코드는 SMuFL 이름만 보면 된다.
"""

# 폰트 이름에 이 낱말이 있으면 음악 기호 폰트다. 'EngraverText'·'OpusText' 는 빠르기말에
# 섞는 글자 폰트라 자리 배치가 다르다
_FAMILIES = ("maestro", "opus", "petrucci", "sonata")
_TEXT_VARIANT = "text"
_SYMBOL_PUA = (0xF000, 0xF0FF)

# 기호 → 그 기호로 나오는 글자들 (Latin-1 표기, MacRoman 표기)
_SYMBOLS = {
    0xE0A4: "Ïœ", 0xE0A3: "ú˙", 0xE0A2: "w", 0xE0A9: "À¿",
    0xE4E3: "·∑", 0xE4E4: "îÓ", 0xE4E5: "ÎŒ", 0xE4E6: "ä‰", 0xE4E7: "Å≈", 0xE4E8: "¨®",
    0xE1E7: ".ª", 0xE262: "#", 0xE260: "b", 0xE261: "n",
    0xE050: "&", 0xE062: "?", 0xE08A: "c", 0xE08B: "C",
    0xE240: "j", 0xE241: "J", 0xE242: "r", 0xE243: "R",
    0xE047: "%", 0xE048: "Þﬁ", 0xE4C0: "U",
}
_TO_SMUFL = {char: chr(code) for code, chars in _SYMBOLS.items() for char in chars}
_TO_SMUFL.update({str(digit): chr(0xE080 + digit) for digit in range(10)})


def is_music(font: str) -> bool:
    name = font.lower()
    return _TEXT_VARIANT not in name and any(family in name for family in _FAMILIES)


def translate(font: str, char: str) -> str:
    """음악 폰트의 글자면 SMuFL 문자로, 아니면 그대로."""
    if not is_music(font):
        return char
    if _SYMBOL_PUA[0] <= ord(char) <= _SYMBOL_PUA[1]:
        char = chr(ord(char) - _SYMBOL_PUA[0])
    return _TO_SMUFL.get(char, char)
