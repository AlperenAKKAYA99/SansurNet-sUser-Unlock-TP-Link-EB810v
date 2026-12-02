"""Pure-Python TP-Link GDPR crypto (AES-128-CBC, PKCS#7, MD5, RSA-512 nopadding).

Matches the router's ``js_tpEncrypt.js`` and ``js_encrypt.js`` implementation
without requiring Playwright, Node.js, OpenSSL, or third-party crypto wheels.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
import time

# Standard AES S-box, inverse S-box, and round constants (FIPS 197).
_SBOX: tuple[int, ...] = (
    0x63, 0x7C, 0x77, 0x7B, 0xF2, 0x6B, 0x6F, 0xC5, 0x30, 0x01, 0x67, 0x2B, 0xFE, 0xD7, 0xAB, 0x76,
    0xCA, 0x82, 0xC9, 0x7D, 0xFA, 0x59, 0x47, 0xF0, 0xAD, 0xD4, 0xA2, 0xAF, 0x9C, 0xA4, 0x72, 0xC0,
    0xB7, 0xFD, 0x93, 0x26, 0x36, 0x3F, 0xF7, 0xCC, 0x34, 0xA5, 0xE5, 0xF1, 0x71, 0xD8, 0x31, 0x15,
    0x04, 0xC7, 0x23, 0xC3, 0x18, 0x96, 0x05, 0x9A, 0x07, 0x12, 0x80, 0xE2, 0xEB, 0x27, 0xB2, 0x75,
    0x09, 0x83, 0x2C, 0x1A, 0x1B, 0x6E, 0x5A, 0xA0, 0x52, 0x3B, 0xD6, 0xB3, 0x29, 0xE3, 0x2F, 0x84,
    0x53, 0xD1, 0x00, 0xED, 0x20, 0xFC, 0xB1, 0x5B, 0x6A, 0xCB, 0xBE, 0x39, 0x4A, 0x4C, 0x58, 0xCF,
    0xD0, 0xEF, 0xAA, 0xFB, 0x43, 0x4D, 0x33, 0x85, 0x45, 0xF9, 0x02, 0x7F, 0x50, 0x3C, 0x9F, 0xA8,
    0x51, 0xA3, 0x40, 0x8F, 0x92, 0x9D, 0x38, 0xF5, 0xBC, 0xB6, 0xDA, 0x21, 0x10, 0xFF, 0xF3, 0xD2,
    0xCD, 0x0C, 0x13, 0xEC, 0x5F, 0x97, 0x44, 0x17, 0xC4, 0xA7, 0x7E, 0x3D, 0x64, 0x5D, 0x19, 0x73,
    0x60, 0x81, 0x4F, 0xDC, 0x22, 0x2A, 0x90, 0x88, 0x46, 0xEE, 0xB8, 0x14, 0xDE, 0x5E, 0x0B, 0xDB,
    0xE0, 0x32, 0x3A, 0x0A, 0x49, 0x06, 0x24, 0x5C, 0xC2, 0xD3, 0xAC, 0x62, 0x91, 0x95, 0xE4, 0x79,
    0xE7, 0xC8, 0x37, 0x6D, 0x8D, 0xD5, 0x4E, 0xA9, 0x6C, 0x56, 0xF4, 0xEA, 0x65, 0x7A, 0xAE, 0x08,
    0xBA, 0x78, 0x25, 0x2E, 0x1C, 0xA6, 0xB4, 0xC6, 0xE8, 0xDD, 0x74, 0x1F, 0x4B, 0xBD, 0x8B, 0x8A,
    0x70, 0x3E, 0xB5, 0x66, 0x48, 0x03, 0xF6, 0x0E, 0x61, 0x35, 0x57, 0xB9, 0x86, 0xC1, 0x1D, 0x9E,
    0xE1, 0xF8, 0x98, 0x11, 0x69, 0xD9, 0x8E, 0x94, 0x9B, 0x1E, 0x87, 0xE9, 0xCE, 0x55, 0x28, 0xDF,
    0x8C, 0xA1, 0x89, 0x0D, 0xBF, 0xE6, 0x42, 0x68, 0x41, 0x99, 0x2D, 0x0F, 0xB0, 0x54, 0xBB, 0x16,
)

_INV_SBOX: tuple[int, ...] = tuple(
    idx for idx in range(256)
)
_INV_SBOX = tuple(sorted(range(256), key=lambda i: _SBOX[i]))

_RCON: tuple[int, ...] = (0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1B, 0x36)


def _xtime(a: int) -> int:
    return ((a << 1) ^ 0x1B) & 0xFF if (a & 0x80) else (a << 1) & 0xFF


def _gmul(a: int, b: int) -> int:
    p = 0
    for _ in range(8):
        if b & 1:
            p ^= a
        a = _xtime(a)
        b >>= 1
    return p


def _expand_key_128(key: bytes) -> list[list[int]]:
    if len(key) != 16:
        raise ValueError("AES-128 key must be exactly 16 bytes")
    w = [list(key[i : i + 4]) for i in range(0, 16, 4)]
    for i in range(4, 44):
        temp = list(w[i - 1])
        if i % 4 == 0:
            temp = [_SBOX[temp[1]] ^ _RCON[(i // 4) - 1], _SBOX[temp[2]], _SBOX[temp[3]], _SBOX[temp[0]]]
        w.append([w[i - 4][j] ^ temp[j] for j in range(4)])
    # Flatten into 11 16-byte round keys.
    return [[b for word in w[r * 4 : (r + 1) * 4] for b in word] for r in range(11)]


def _add_round_key(state: list[int], rk: list[int]) -> None:
    for i in range(16):
        state[i] ^= rk[i]


def _shift_rows(s: list[int]) -> None:
    s[1], s[5], s[9], s[13] = s[5], s[9], s[13], s[1]
    s[2], s[6], s[10], s[14] = s[10], s[14], s[2], s[6]
    s[3], s[7], s[11], s[15] = s[15], s[3], s[7], s[11]


def _inv_shift_rows(s: list[int]) -> None:
    s[1], s[5], s[9], s[13] = s[13], s[1], s[5], s[9]
    s[2], s[6], s[10], s[14] = s[10], s[14], s[2], s[6]
    s[3], s[7], s[11], s[15] = s[7], s[11], s[15], s[3]


def _mix_columns(s: list[int]) -> None:
    for c in range(0, 16, 4):
        a0, a1, a2, a3 = s[c], s[c + 1], s[c + 2], s[c + 3]
        t = a0 ^ a1 ^ a2 ^ a3
        s[c] = a0 ^ t ^ _xtime(a0 ^ a1)
        s[c + 1] = a1 ^ t ^ _xtime(a1 ^ a2)
        s[c + 2] = a2 ^ t ^ _xtime(a2 ^ a3)
        s[c + 3] = a3 ^ t ^ _xtime(a3 ^ a0)


def _inv_mix_columns(s: list[int]) -> None:
    for c in range(0, 16, 4):
        a0, a1, a2, a3 = s[c], s[c + 1], s[c + 2], s[c + 3]
        s[c] = _gmul(a0, 14) ^ _gmul(a1, 11) ^ _gmul(a2, 13) ^ _gmul(a3, 9)
        s[c + 1] = _gmul(a0, 9) ^ _gmul(a1, 14) ^ _gmul(a2, 11) ^ _gmul(a3, 13)
        s[c + 2] = _gmul(a0, 13) ^ _gmul(a1, 9) ^ _gmul(a2, 14) ^ _gmul(a3, 11)
        s[c + 3] = _gmul(a0, 11) ^ _gmul(a1, 13) ^ _gmul(a2, 9) ^ _gmul(a3, 14)


def _aes_encrypt_block(block: bytes, rks: list[list[int]]) -> bytes:
    state = list(block)
    _add_round_key(state, rks[0])
    for rnd in range(1, 10):
        state = [_SBOX[b] for b in state]
        _shift_rows(state)
        _mix_columns(state)
        _add_round_key(state, rks[rnd])
    state = [_SBOX[b] for b in state]
    _shift_rows(state)
    _add_round_key(state, rks[10])
    return bytes(state)


def _aes_decrypt_block(block: bytes, rks: list[list[int]]) -> bytes:
    state = list(block)
    _add_round_key(state, rks[10])
    for rnd in range(9, 0, -1):
        _inv_shift_rows(state)
        state = [_INV_SBOX[b] for b in state]
        _add_round_key(state, rks[rnd])
        _inv_mix_columns(state)
    _inv_shift_rows(state)
    state = [_INV_SBOX[b] for b in state]
    _add_round_key(state, rks[0])
    return bytes(state)


def pkcs7_pad(data: bytes, block_size: int = 16) -> bytes:
    pad_len = block_size - (len(data) % block_size)
    return data + bytes([pad_len]) * pad_len


def pkcs7_unpad(data: bytes, block_size: int = 16) -> bytes:
    if not data or len(data) % block_size != 0:
        raise ValueError("Invalid padded ciphertext length")
    pad_len = data[-1]
    if pad_len < 1 or pad_len > block_size:
        raise ValueError("Invalid PKCS#7 padding byte")
    if data[-pad_len:] != bytes([pad_len]) * pad_len:
        raise ValueError("Corrupt PKCS#7 padding")
    return data[:-pad_len]


def aes_cbc_encrypt(plaintext: bytes, key: bytes, iv: bytes) -> bytes:
    if len(iv) != 16:
        raise ValueError("AES IV must be 16 bytes")
    rks = _expand_key_128(key)
    padded = pkcs7_pad(plaintext, 16)
    out = bytearray()
    prev = iv
    for i in range(0, len(padded), 16):
        xored = bytes(a ^ b for a, b in zip(padded[i : i + 16], prev))
        enc = _aes_encrypt_block(xored, rks)
        out.extend(enc)
        prev = enc
    return bytes(out)


def aes_cbc_decrypt(ciphertext: bytes, key: bytes, iv: bytes) -> bytes:
    if len(iv) != 16:
        raise ValueError("AES IV must be 16 bytes")
    if len(ciphertext) == 0 or len(ciphertext) % 16 != 0:
        raise ValueError("Ciphertext length must be a non-zero multiple of 16")
    rks = _expand_key_128(key)
    out = bytearray()
    prev = iv
    for i in range(0, len(ciphertext), 16):
        blk = ciphertext[i : i + 16]
        dec = _aes_decrypt_block(blk, rks)
        out.extend(a ^ b for a, b in zip(dec, prev))
        prev = blk
    return pkcs7_unpad(bytes(out), 16)


def rsa_encrypt_nopad(text: str, nn_hex: str, ee_hex: str, rsa_bits: int = 512) -> str:
    """Encrypt *text* in ``rsa_bits // 8`` chunks with zero-right padding.

    Reproduces ``nopadding`` + ``sEncrypt`` from TP-Link ``js_encrypt.js`` (flag=0).
    """
    n_bytes = rsa_bits // 8
    en_hex_len = rsa_bits // 4
    n_int = int(nn_hex, 16)
    e_int = int(ee_hex, 16)
    raw = text.encode("utf-8")
    out_parts: list[str] = []
    for i in range(0, len(raw), n_bytes):
        chunk = raw[i : i + n_bytes].ljust(n_bytes, b"\x00")
        m = int.from_bytes(chunk, "big")
        c = pow(m, e_int, n_int)
        out_parts.append(f"{c:0{en_hex_len}x}")
    return "".join(out_parts)


def gen_aes_key_iv() -> tuple[str, str]:
    """Generate 16-digit ASCII AES key and IV strings matching ``genKey()``."""
    now_ms = str(int(time.time() * 1000))
    rand_a = f"{secrets.randbelow(10**9):09d}"
    rand_b = f"{secrets.randbelow(10**9):09d}"
    key = (now_ms + rand_a)[:16].ljust(16, "0")
    iv = (now_ms + rand_b)[:16].ljust(16, "0")
    return key, iv


class TpEncryptor:
    """Stateful TP-Link GDPR session encryptor matching ``$.encrypt.encryptor``."""

    def __init__(self, nn: str, ee: str, seq: int | str) -> None:
        self.nn = nn.strip()
        self.ee = ee.strip()
        self.seq = int(seq)
        self.key, self.iv = gen_aes_key_iv()
        self.key_bytes = self.key.encode("utf-8")
        self.iv_bytes = self.iv.encode("utf-8")
        self.aes_key_string = f"key={self.key}&iv={self.iv}"
        self.pwd_hash = ""

    def set_hash(self, username: str, password: str) -> str:
        digest = hashlib.md5((username + password).encode("utf-8")).hexdigest()
        self.pwd_hash = digest
        return digest

    def signature(self, seq_val: int, is_login: bool) -> str:
        if is_login:
            plain = f"{self.aes_key_string}&h={self.pwd_hash}&s={seq_val}"
        else:
            plain = f"h={self.pwd_hash}&s={seq_val}"
        return rsa_encrypt_nopad(plain, self.nn, self.ee, rsa_bits=512)

    def encrypt_payload(self, plaintext: str, is_login: bool = False) -> str:
        ct = aes_cbc_encrypt(plaintext.encode("utf-8"), self.key_bytes, self.iv_bytes)
        b64 = base64.b64encode(ct).decode("ascii")
        sign = self.signature(self.seq + len(b64), is_login=is_login)
        return f"sign={sign}\r\ndata={b64}\r\n"

    def decrypt_response(self, body: str) -> str:
        raw = (body or "").strip()
        if not raw:
            return ""
        ct = base64.b64decode(raw)
        pt = aes_cbc_decrypt(ct, self.key_bytes, self.iv_bytes)
        return pt.decode("utf-8")
