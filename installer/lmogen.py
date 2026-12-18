"""Clean-room LMO (LuCI gettext catalog) builder.

The LuCI .lmo format is trivial:
  * a data blob with all msgstr values, each padded to a 4-byte boundary;
  * a table of 16-byte records sorted by key id:
        u32 key_id, u32 (plural + 1), u32 offset, u32 length   (big endian)
  * a trailing u32 (big endian) pointing at the start of the table.

key_id is the 32-bit SuperFastHash of the msgid.  The hash algorithm is
Paul Hsieh's public SuperFastHash (http://www.azillionmonkeys.com/qed/hash.html).
"""

import struct

MASK = 0xFFFFFFFF


def _u16(data, off):
    return data[off] | (data[off + 1] << 8)


def _i8(data, off):
    v = data[off]
    return v - 256 if v >= 128 else v


def sfh_hash(data):
    """32-bit SuperFastHash, identical to LuCI's lmo key hash."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    n = len(data)
    if n <= 0:
        return 0
    h = n & MASK
    rem = n & 3
    blocks = n >> 2
    i = 0
    for _ in range(blocks):
        h = (h + _u16(data, i)) & MASK
        tmp = ((_u16(data, i + 2) << 11) & MASK) ^ h
        h = ((h << 16) ^ tmp) & MASK
        h = (h + (h >> 11)) & MASK
        i += 4
    if rem == 3:
        h = (h + _u16(data, i)) & MASK
        h = (h ^ ((h << 16) & MASK)) & MASK
        h = (h ^ ((_i8(data, i + 2) << 18) & MASK)) & MASK
        h = (h + (h >> 11)) & MASK
    elif rem == 2:
        h = (h + _u16(data, i)) & MASK
        h = (h ^ ((h << 11) & MASK)) & MASK
        h = (h + (h >> 17)) & MASK
    elif rem == 1:
        h = (h + _i8(data, i)) & MASK
        h = (h ^ ((h << 10) & MASK)) & MASK
        h = (h + (h >> 1)) & MASK
    h = (h ^ ((h << 3) & MASK)) & MASK
    h = (h + (h >> 5)) & MASK
    h = (h ^ ((h << 4) & MASK)) & MASK
    h = (h + (h >> 17)) & MASK
    h = (h ^ ((h << 25) & MASK)) & MASK
    h = (h + (h >> 6)) & MASK
    return h & MASK


def translation_pairs(translations):
    """Yield (msgid, msgstr) byte pairs from a {msgid: msgstr} dict.

    LuCI trims surrounding whitespace of template strings before lookup, so
    multi-line / space-padded msgids (common in Xiaomi templates) also get a
    stripped variant mapped to the stripped translation.
    """
    pairs = []
    for msgid, msgstr in translations.items():
        if not msgstr or msgstr == msgid:
            continue
        pairs.append((msgid.encode("utf-8"), msgstr.encode("utf-8")))
        stripped_id = msgid.strip()
        if stripped_id and stripped_id != msgid:
            pairs.append((stripped_id.encode("utf-8"), msgstr.strip().encode("utf-8")))
    return pairs


def build_lmo(pairs):
    """Build .lmo bytes from an iterable of (msgid_bytes, msgstr_bytes)."""
    entries = []
    blob = bytearray()
    seen = set()
    for msgid, msgstr in pairs:
        kid = sfh_hash(msgid)
        if kid in seen:
            continue
        seen.add(kid)
        offset = len(blob)
        blob += msgstr
        pad = (-len(blob)) & 3
        if pad:
            blob += b"\x00" * pad
        entries.append((kid, 0, offset, len(msgstr)))
    table_offset = len(blob)
    entries.sort(key=lambda e: e[0])
    out = bytearray(blob)
    for kid, plural, offset, length in entries:
        out += struct.pack(">IIII", kid, plural + 1, offset, length)
    out += struct.pack(">I", table_offset)
    return bytes(out)


def read_lmo(data):
    """Parse an .lmo file into {key_id: msgstr_bytes} (for self-checks)."""
    table_offset = struct.unpack(">I", data[-4:])[0]
    table = {}
    i = table_offset
    end = len(data) - 4
    while i + 16 <= end:
        kid, plural, offset, length = struct.unpack(">IIII", data[i:i + 16])
        table[kid] = data[offset:offset + length]
        i += 16
    return table


def build_from_dict(translations):
    return build_lmo(translation_pairs(translations))
