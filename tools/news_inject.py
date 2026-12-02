"""Inject custom news messages into a PCM 2026 career save.

The game has a news template whose whole body is a tag placeholder:
LOC 10278 "NewsTransferSummary" = "$CUSTOMNEWS". Any text put into the
CUSTOMNEWS tag is rendered verbatim in the in-game inbox, so this module can
write Chinese messages into the game UI without touching pak files or code.

Rows are appended with the same algorithm as tools/append_row.py (grow each
column array before its sentinel, append to string blobs, bump the row count),
which keeps the CDB consistent.

Public API:
    inject_news(data, sender, date, text, subject_loc=16927, body_loc=10278)
    -> news id, mutates the bytearray in place
"""
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from cdb import parse_block
from append_row import find_table, chain, field_parts

# LOC ids (in Local.cdb; the localization pak ships Chinese in the Danish column)
SUBJECT_NOTIFICATIONS = 16927      # "通知"
BODY_CUSTOM = 10278                # "$CUSTOMNEWS"


def _rows(data, table):
    root = parse_block(bytes(data), 0)
    t = find_table(root, table)
    m = next(c for c in t.children if c.btype == 17)
    return struct.unpack_from("<I", data, m.payload_off)[0]


def _max_int(data, table, column):
    from extract import table_columns
    cols = {c["name"]: c["values"] for c in table_columns(bytes(data), table)}
    best = 0
    for value in cols[column]:
        if value == 0xCCCCCCCC:
            continue
        if value > best:
            best = value
    return best


def append_row(data, table, values):
    """Append one row; values must cover every column of the table."""
    root = parse_block(bytes(data), 0)
    table_blk = find_table(root, table)
    container = next(c for c in table_blk.children if c.btype == 18)
    columns = {c.name for c in container.children if c.btype == 32 and c.name}
    missing = columns - set(values)
    assert not missing, f"{table}: columns without a value: {sorted(missing)}"
    assert set(values) <= columns, f"{table}: unknown columns {set(values) - columns}"
    # 1) append string payloads (they grow the blobs)
    for name, value in values.items():
        root, meta17, f, lengths, blob = field_parts(data, table, name)
        if blob is None:
            continue
        old = struct.unpack_from("<I", data, blob.payload_off)[0]
        pos = blob.payload_off + 4 + old
        text = str(value).encode("utf-8") + b"\x00"
        pad = (-len(text)) % 4
        raw = text + b"\x00" * pad
        data[pos:pos] = raw
        struct.pack_into("<I", data, blob.payload_off, old + len(text))
        root = parse_block(bytes(data), 0)
        for anc in chain(root, blob.start):
            cur = struct.unpack_from("<I", data, anc.start + 4)[0]
            struct.pack_into("<I", data, anc.start + 4, cur + len(raw))
    # 2) grow every column array before its sentinel
    for name, value in values.items():
        root, meta17, f, lengths, blob = field_parts(data, table, name)
        arr_end = lengths.payload_end - 4
        stored = len(str(value).encode("utf-8")) + 1 if blob is not None else int(value)
        raw = struct.pack("<I", stored)
        data[arr_end:arr_end] = raw
        root = parse_block(bytes(data), 0)
        for anc in chain(root, lengths.start):
            cur = struct.unpack_from("<I", data, anc.start + 4)[0]
            struct.pack_into("<I", data, anc.start + 4, cur + len(raw))
    # 3) bump the row count
    root = parse_block(bytes(data), 0)
    t = find_table(root, table)
    m = next(c for c in t.children if c.btype == 17)
    n = struct.unpack_from("<I", data, m.payload_off)[0]
    struct.pack_into("<I", data, m.payload_off, n + 1)


def inject_news(data, sender, date, text, subject_loc=SUBJECT_NOTIFICATIONS,
                body_loc=BODY_CUSTOM, news_type=1, important=0):
    # NEWS DISABLED: 自定义邮件会导致时间无法推进，已全局关闭
    return data
    """Append one inbox message whose body is `text` (Chinese is fine).

    date is the game date (YYYYMMDD) so the message sorts into the inbox.
    Returns the new news id.
    """
    news_id = _max_int(data, "DYN_news", "IDnews") + 1
    append_row(data, "DYN_news", {
        "IDnews": news_id,
        "fkIDformatedObject": subject_loc,
        "fkIDformated_string": body_loc,
        "fkIDnews_type": news_type,
        "gene_sz_sender": sender,
        "gene_i_date": date,
        "bitfield_interactions": 2,
        "gene_b_read": 0,
        "gene_b_important": important,
        "local_temp_selected": 0,
    })
    tag_id = _max_int(data, "DYN_news_tag", "IDnews_tag") + 1
    append_row(data, "DYN_news_tag", {
        "IDnews_tag": tag_id,
        "fkIDnews": news_id,
        "gene_sz_tag": "CUSTOMNEWS",
        "gene_sz_value": text,
        "gene_bit_info": 0,
    })
    return news_id
