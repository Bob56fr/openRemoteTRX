# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
"""Encodeur FT8 de la station (lot W2, docs/ft8-cahier-des-charges.md § 6.2).

Message texte -> 77 bits -> CRC-14 -> LDPC (174, 91) -> 79 tons -> forme d'onde GFSK (numpy).

Portage en Python de l'encodeur de ft8_lib (https://github.com/kgoba/ft8_lib), sous licence MIT :

    Copyright (c) 2018 Kārlis Goba
    Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated
    documentation files (the "Software"), to deal in the Software without restriction, including without limitation
    the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and
    to permit persons to whom the Software is furnished to do so, subject to the following conditions:
    The above copyright notice and this permission notice shall be included in all copies or substantial portions
    of the Software.
    THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO
    THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
    AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF
    CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS
    IN THE SOFTWARE.

Limites voulues (W2) : messages standards (i3 = 1 ou 2 : indicatifs standards, CQ, CQ nnn / CQ abcd, locator de
4 caractères, report, RRR, RR73, 73) et texte libre (13 caractères, i3.n3 = 0.0). Pas d'indicatif non standard
(hachage, `<...>`) ni de message de concours : `MessageError`, et la station n'émet rien. Vérifié par les
vecteurs de gen_ft8 (ft8_lib) et par un aller-retour dans trx-ft8-decode (tests/test_ft8_encode.py).
"""
from __future__ import annotations

import math

import numpy as np

SYMBOL_S = 0.160                  # durée d'un symbole : 79 symboles = 12,64 s
TONES = 79
TONE_SPACING_HZ = 6.25
SIGNAL_S = TONES * SYMBOL_S
BT = 2.0                          # filtre gaussien de WSJT-X pour le FT8
FREE_TEXT_MAX = 13
F0_MAX_HZ = 6000.0                # fréquence audio du ton 0 au plus (la station émet de 200 à 2 900 Hz)

COSTAS = (3, 1, 4, 0, 6, 5, 2)
GRAY = (0, 1, 3, 2, 5, 6, 4, 7)
CRC_POLY = 0x2757
NTOKENS = 2063592
MAX22 = 4194304
MAXGRID4 = 32400
_FULL = " 0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ+-./?"
_ALNUM_SPACE = " 0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_ALNUM = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_NUM = "0123456789"
_LETTERS_SPACE = " ABCDEFGHIJKLMNOPQRSTUVWXYZ"

# Matrice génératrice du code LDPC (174, 91) : 83 lignes de 91 bits (kFTX_LDPC_generator de ft8_lib).
_GENERATOR_HEX = (
    "8329ce11bf31eaf509f27fc0", "761c264e25c2593354931320", "dc265902fb277c6410a1bdc0",
    "1b3f417858cd2dd33ec7f620", "09fda4fee04195fd034783a0", "077cccc11b8873ed5c3d48a0",
    "29b62afe3ca036f4fe1a9da0", "6054faf5f35d96d3b0c8c3e0", "e20798e4310eed27884ae900",
    "775c9c08e80e26ddae563180", "b0b811028c2bf997213487c0", "18a0c9231fc60adf5c5ea320",
    "76471e8302a0721e01b12b80", "ffbccb80ca8341fafb47b2e0", "66a72a158f9325a2bf671700",
    "c4243689fe85b1c51363a180", "0dff739414d1a1b34b1c2700", "15b48830636c8b99894972e0",
    "29a89c0d3de81d665489b0e0", "4f126f37fa51cbe61bd6b940", "99c47239d0d97d3c84e09400",
    "1919b75119765621bb4f1e80", "09db12d731faee0b86df6b80", "488fc33df43fbdeea4eafb40",
    "827423ee40b675f756eb5fe0", "abe197c484cb74757144a9a0", "2b500e4bc0ec5a6d2bdbdd00",
    "c474aa53d702187616693600", "8eba1a13db3390bd6718cec0", "753844673a27782cc42012e0",
    "06ff83a145c37035a5c12680", "3b37417858cc2dd33ec3f620", "9a4a5a28ee17ca9c324842c0",
    "bc29f465309c977e89610a40", "2663ae6ddf8b5ce2bb294880", "46f231efe457034c18144180",
    "3fb2ce85abe9b0c72e06fbe0", "de87481f282c153971a0a2e0", "fcd7ccf23c69fa99bba14120",
    "f0261447e9490ca8e474cec0", "4410115818196f95cdd70120", "088fc31df4bfbde2a4eafb40",
    "b8fef1b6307729fb0a078c00", "5afea7acccb77bbc9d99a900", "49a7016ac653f65ecdc90760",
    "1944d085be4e7da8d6cc7d00", "251f62adc4032f0ee7140020", "56471f8702a0721e00b12b80",
    "2b8e4923f2dd51e2d537fa00", "6b550a40a66f4755de95c260", "a18ad28d4e27fe92a4f6c840",
    "10c2e586388cb82a3d807580", "ef34a41817ee02133db2eb00", "7e9c0c54325a9c15836e0000",
    "3693e572d1fde4cdf079e860", "bfb2cec5abe1b0c72e07fbe0", "7ee18230c583cccc57d4b080",
    "a066cb2fedafc9f526641260", "bb23725abc47cc5f4cc4cd20", "ded9dba3bee40c59b5609b40",
    "d9a7016ac653e6decdc90360", "9ad46aed5f707f280ab5fc40", "e5921c77822587316d7d3c20",
    "4f14da8242a8b86dca733520", "8b8b507ad467d4441df770e0", "22831c9cf1169467ad04b680",
    "213b838fe2ae54c38ee71800", "5d926b6dd71f085181a4e120", "66ab79d4b29ee6e69509e560",
    "958148682d748a38dd68baa0", "b8ce020cf069c32a723ab140", "f4331d6d461607e957527460",
    "6da23ba424b9596133cf9c80", "a636bcbc7b30c5fbeae67fe0", "5cb0d86a07df654a9089a200",
    "f11f106848780fc9ecdd80a0", "1fbb5364fb8d2c9d730d5ba0", "fcb86bc70a50c9d02a5d0340",
    "a534433029eac15f322e34c0", "c989d9c7c3d3b8c55d751300", "7bb38b2f0186d46643ae9620",
    "2644ebadeb44b9467d1f42c0", "608cc857594bfbb55d696000",
)
_GENERATOR = tuple(int(h, 16) >> 5 for h in _GENERATOR_HEX)
assert len(_GENERATOR) == 83


class MessageError(ValueError):
    """Message que l'encodeur ne sait pas (ou ne doit pas) fabriquer."""


def _index(c: str, table: str) -> int:
    i = table.find(c)
    return i if c and i >= 0 else -1


def _basecall(call: str) -> int:
    """Indicatif standard -> n28 sans les jetons (-1 s'il n'est pas standard)."""
    n = len(call)
    if n <= 2:
        return -1
    c6 = [" "] * 6
    if call.startswith("3DA0") and 4 < n <= 7:                 # Eswatini : 3DA0XYZ -> 3D0XYZ
        c6[0:3] = "3D0"
        c6[3:3 + n - 4] = call[4:]
    elif call.startswith("3X") and call[2:3].isalpha() and n <= 7:   # Guinée : 3XA0XYZ -> QA0XYZ
        c6[0] = "Q"
        c6[1:1 + n - 2] = call[2:]
    elif call[2:3].isdigit() and n <= 6:
        c6[0:n] = call
    elif call[1:2].isdigit() and n <= 5:
        c6[1:1 + n] = call
    c6 = c6[:6]
    idx = (_index(c6[0], _ALNUM_SPACE), _index(c6[1], _ALNUM), _index(c6[2], _NUM),
           _index(c6[3], _LETTERS_SPACE), _index(c6[4], _LETTERS_SPACE), _index(c6[5], _LETTERS_SPACE))
    if min(idx) < 0:
        return -1
    v = idx[0]
    for base, i in zip((36, 10, 27, 27, 27), idx[1:]):
        v = v * base + i
    return v


def _cq_modifier(token: str) -> int:
    """« nnn » (3 chiffres) ou « abcd » (1 à 4 lettres) après CQ ; -1 sinon."""
    if not token or len(token) > 4 or not token.isascii():
        return -1
    if len(token) == 3 and token.isdigit():
        return int(token)
    if token.isalpha():
        m = 0
        for c in token:
            m = 27 * m + (ord(c) - ord("A") + 1)
        return 1000 + m
    return -1


def is_standard_call(call: str) -> bool:
    """Indicatif que le FT8 transmet en entier (sans hachage), suffixe /P ou /R permis."""
    call = (call or "").strip().upper()
    base = call[:-2] if call.endswith(("/P", "/R")) else call
    return _basecall(base) >= 0


def _pack28(token: str) -> tuple[int, int]:
    """Jeton ou indicatif -> (n28, ip) ; MessageError s'il n'est pas transmissible."""
    if token == "DE":
        return 0, 0
    if token == "QRZ":
        return 1, 0
    if token == "CQ":
        return 2, 0
    if token.startswith("CQ "):
        v = _cq_modifier(token[3:])
        if v < 0:
            raise MessageError(token)
        return 3 + v, 0
    ip = 0
    base = token
    if token.endswith(("/P", "/R")):
        ip, base = 1, token[:-2]
    n28 = _basecall(base)
    if n28 < 0:
        raise MessageError(token)
    return NTOKENS + MAX22 + n28, ip


def _packgrid(extra: str) -> int:
    if not extra:
        return MAXGRID4 + 1
    special = {"RRR": 2, "RR73": 3, "73": 4}
    if extra in special:
        return MAXGRID4 + special[extra]
    if (len(extra) == 4 and "A" <= extra[0] <= "R" and "A" <= extra[1] <= "R"
            and extra[2].isdigit() and extra[3].isdigit()):
        return (((ord(extra[0]) - 65) * 18 + (ord(extra[1]) - 65)) * 10 + int(extra[2])) * 10 + int(extra[3])
    r = extra.startswith("R")
    rep = extra[1:] if r else extra
    if len(rep) == 3 and rep[0] in "+-" and rep[1:].isdigit():
        dd = int(rep)
        if -30 <= dd <= 49:                     # -34 à -31 = jetons RRR, RR73, 73 : jamais un report
            return (MAXGRID4 + 35 + dd) | (0x8000 if r else 0)
    raise MessageError(extra)


def fields(message: str) -> tuple[str, str, str]:
    """(destinataire, émetteur, complément) d'un message standard ; MessageError sinon (texte libre)."""
    tokens = normalize(message).split(" ")
    if len(tokens) >= 2 and tokens[0] == "CQ" and _cq_modifier(tokens[1]) >= 0:
        tokens = ["CQ " + tokens[1]] + tokens[2:]          # « CQ DX », « CQ 145 » : un seul jeton
    if len(tokens) < 2 or len(tokens) > 3:
        raise MessageError(" ".join(tokens))
    return tokens[0], tokens[1], tokens[2] if len(tokens) == 3 else ""


def _standard(tokens: list[str]) -> int:
    to, de, extra = fields(" ".join(tokens))
    n28a, ipa = _pack28(to)
    n28b, ipb = _pack28(de)
    i3 = 1
    if to.endswith("/P") or de.endswith("/P"):
        if to.endswith("/R") or de.endswith("/R"):
            raise MessageError("/P /R")
        i3 = 2
    igrid4 = _packgrid(extra)
    n29a = (n28a << 1) | ipa
    n29b = (n28b << 1) | ipb
    return (n29a << 48) | (n29b << 19) | (igrid4 << 3) | i3


def _free_text(text: str) -> int:
    if len(text) > FREE_TEXT_MAX:
        raise MessageError(text)
    v = 0
    for c in text.ljust(FREE_TEXT_MAX):
        i = _FULL.find(c)
        if i < 0:
            raise MessageError(text)
        v = v * 42 + i
    return v << 6                                # i3.n3 = 0.0


def normalize(message: str) -> str:
    return " ".join((message or "").upper().split())


def pack77(message: str, *, free: bool | None = None) -> int:
    """Message -> 77 bits (entier). `free` : None = standard d'abord puis texte libre, comme ft8_lib et WSJT-X ;
    True = texte libre seul ; False = message standard seul."""
    text = normalize(message)
    if not text:
        raise MessageError(message)
    if free is not True:
        try:
            return _standard(text.split(" "))
        except MessageError:
            if free is False:
                raise
    return _free_text(text)


def kind(message: str) -> str:
    """« standard » ou « free » (texte libre) : ce que pack77 fabriquera."""
    try:
        _standard(normalize(message).split(" "))
        return "standard"
    except MessageError:
        _free_text(normalize(message))
        return "free"


def crc14(bits82: int) -> int:
    rem = 0
    for k in range(81, -1, -1):
        top = ((rem >> 13) & 1) ^ ((bits82 >> k) & 1)
        rem = (rem << 1) & 0x3FFF
        if top:
            rem ^= CRC_POLY
    return rem


def codeword(payload77: int) -> int:
    """77 bits -> 174 bits (91 bits avec la CRC, puis 83 bits de parité)."""
    a91 = (payload77 << 14) | crc14(payload77 << 5)
    word = a91
    for row in _GENERATOR:
        word = (word << 1) | (bin(a91 & row).count("1") & 1)
    return word


def tones(message: str | int) -> list[int]:
    """Les 79 tons (0 à 7) du message."""
    word = codeword(message if isinstance(message, int) else pack77(message))
    out: list[int] = []
    k = 174
    for i in range(TONES):
        if i < 7 or 36 <= i < 43 or i >= 72:
            out.append(COSTAS[i % 36 if i < 72 else i - 72])
        else:
            k -= 3
            out.append(GRAY[(word >> k) & 7])
    return out


def payload_bytes(message: str) -> bytes:
    """Les 10 octets « Packed data » de gen_ft8 (77 bits alignés à gauche)."""
    return (pack77(message) << 3).to_bytes(10, "big")


def _pulse(n: int, bt: float) -> np.ndarray:
    k = math.pi * math.sqrt(2.0 / math.log(2.0))
    t = np.arange(3 * n) / n - 1.5
    erf = np.vectorize(math.erf)
    return (erf(k * bt * (t + 0.5)) - erf(k * bt * (t - 0.5))) / 2.0


def waveform(symbols: list[int], f0_hz: float, rate: int = 48000, bt: float = BT) -> np.ndarray:
    """Forme d'onde GFSK (float32, crête 1,0), comme synth_gfsk de ft8_lib (gen_ft8)."""
    if not 0.0 < f0_hz <= min(F0_MAX_HZ, rate / 2 - 8 * TONE_SPACING_HZ):
        raise ValueError(f0_hz)
    n = int(0.5 + rate * SYMBOL_S)
    nsym = len(symbols)
    sym = np.asarray(symbols, dtype=np.float64)
    pulse = _pulse(n, bt)
    peak = 2.0 * math.pi / n
    dphi = np.full(nsym * n + 2 * n, 2.0 * math.pi * f0_hz / rate)
    for i in range(nsym):
        dphi[i * n:i * n + 3 * n] += peak * sym[i] * pulse
    dphi[0:2 * n] += peak * pulse[n:3 * n] * sym[0]
    dphi[nsym * n:nsym * n + 2 * n] += peak * pulse[0:2 * n] * sym[-1]
    phase = np.concatenate(([0.0], np.cumsum(dphi[n:n + nsym * n - 1])))
    x = np.sin(phase)
    ramp = n // 8
    env = (1.0 - np.cos(2.0 * math.pi * np.arange(ramp) / (2 * ramp))) / 2.0
    x[:ramp] *= env
    x[len(x) - ramp:] *= env[::-1]
    return x.astype(np.float32)


def signal(message: str, f0_hz: float, rate: int = 48000) -> np.ndarray:
    """Message -> 12,64 s de son FT8 à `f0_hz` (ton 0), crête 1,0."""
    return waveform(tones(message), f0_hz, rate)
