"""Patch Xiaomi LuCI view templates: translate hardcoded Chinese strings.

The templates use LuCI gettext markers ``<%:...%>`` for most strings, but many
visible labels / JS strings are hardcoded Chinese.  This module replaces those
using the dictionary from ``data/hard_translations.json`` (only outside
``<% ... %>`` Lua blocks, so code is never modified).

It also applies layout post-processing required for longer Russian labels
(top navigation spacing, a couple of missing spaces after colons).
"""

import json
import os
import re
import shutil

CJK_RE = re.compile(r'[\u4e00-\u9fff]')
LUA_BLOCK_RE = re.compile(r'<%.*?%>', re.S)
LEGAL_RE = re.compile(r'(agreement|privacy)', re.I)


def _strip_visible_comments(s):
    s = re.sub(r'<!--.*?-->', '', s, flags=re.S)
    s = re.sub(r'/\*.*?\*/', '', s, flags=re.S)
    s = re.sub(r'(?m)(^|[^:\\])//[^\n]*', r'\1', s)
    return s


def _translate_outside_lua(s, keys, mapping):
    parts = []
    i = 0
    count = 0
    for m in LUA_BLOCK_RE.finditer(s):
        pre = s[i:m.start()]
        for k in keys:
            if k in pre:
                count += pre.count(k)
                pre = pre.replace(k, mapping[k])
        parts.append(pre)
        parts.append(m.group(0))
        i = m.end()
    tail = s[i:]
    for k in keys:
        if k in tail:
            count += tail.count(k)
            tail = tail.replace(k, mapping[k])
    parts.append(tail)
    return ''.join(parts), count


def patch_view(src_dir, dst_dir, hard_map):
    """Copy view tree src_dir -> dst_dir applying translations.

    Returns dict with stats: changed_files, replacements, leftover (list of
    (cjk_chars, relative_path) for non-legal templates).
    """
    keys = sorted(hard_map.keys(), key=len, reverse=True)
    shutil.rmtree(dst_dir, ignore_errors=True)
    os.makedirs(dst_dir, exist_ok=True)
    changed = 0
    replacements = 0

    for dp, dn, fn in os.walk(src_dir):
        rel_dir = os.path.relpath(dp, src_dir)
        out_dir = os.path.join(dst_dir, rel_dir) if rel_dir != "." else dst_dir
        os.makedirs(out_dir, exist_ok=True)
        for f in fn:
            p = os.path.join(dp, f)
            rel = os.path.relpath(p, src_dir).replace("\\", "/")
            raw = open(p, "rb").read()
            try:
                s = raw.decode("utf-8")
            except UnicodeDecodeError:
                open(os.path.join(out_dir, f), "wb").write(raw)
                continue
            if LEGAL_RE.search(rel):
                # Legal texts (agreement/privacy) are intentionally left as-is.
                open(os.path.join(out_dir, f), "wb").write(raw)
                continue
            new, cnt = _translate_outside_lua(s, keys, hard_map)
            if cnt:
                changed += 1
                replacements += cnt
            open(os.path.join(out_dir, f), "w", encoding="utf-8", newline="").write(new)

    # --- layout post-processing (Russian labels are longer than Chinese) ---
    header = os.path.join(dst_dir, "web", "inc", "header.htm")
    if os.path.exists(header):
        s = open(header, encoding="utf-8").read()
        s = s.replace("margin-right: 70px", "margin-right: 24px")
        if "#nav li a{font-size:15px" not in s:
            s = s.replace(
                '<div id="hd">',
                '<style>#nav li a{font-size:15px !important}</style>\n<div id="hd">',
                1,
            )
        open(header, "w", encoding="utf-8", newline="").write(s)

    for relp in ("web/index.htm", "web/apindex.htm", "web/apindex_d01.htm"):
        fp = os.path.join(dst_dir, *relp.split("/"))
        if os.path.exists(fp):
            s = open(fp, encoding="utf-8").read()
            s = s.replace(">5GHz:<em", ">5GHz: <em").replace(">2.4GHz:<em", ">2.4GHz: <em")
            open(fp, "w", encoding="utf-8", newline="").write(s)

    # --- report visible leftover Chinese (excluding legal texts) ---
    leftover = []
    for dp, dn, fn in os.walk(dst_dir):
        for f in fn:
            p = os.path.join(dp, f)
            rel = os.path.relpath(p, dst_dir).replace("\\", "/")
            if LEGAL_RE.search(rel):
                continue
            try:
                s = open(p, encoding="utf-8", errors="strict").read()
            except UnicodeDecodeError:
                continue
            s = LUA_BLOCK_RE.sub('', s)
            s = _strip_visible_comments(s)
            n = len(CJK_RE.findall(s))
            if n:
                leftover.append((n, rel))
    leftover.sort(reverse=True)
    return {
        "changed_files": changed,
        "replacements": replacements,
        "leftover": leftover,
    }


def load_hard_map(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)
