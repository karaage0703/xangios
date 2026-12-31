"""Offline dictionary compiler. Input is the EUC-JP source from Ubuntu mecab-ipadic."""

import csv
import hashlib
import sys
from array import array
from collections import defaultdict
from pathlib import Path

from tools.xang.kana import BASE, MATRIX


def build(dest, src=None, terms=None):
    a = array("i", [0]) * MATRIX
    if a.itemsize != 4 or sys.byteorder != "little":
        raise ValueError("32-bit little-endian array required")
    if src is None:
        dim = 1
        a.append(0)
    else:
        with (src / "matrix.def").open() as m:
            dim, r = map(int, next(m).split())
            if not dim == r == 1316:
                raise ValueError("expected the IPADIC connection matrix")
            a.extend(array("i", [0]) * (dim * dim))
            for line in m:
                prev, nxt, cost = map(int, line.split())
                if not (0 <= prev < dim and 0 <= nxt < dim):
                    raise ValueError("matrix index")
                a[MATRIX + prev * dim + nxt] = cost
    words = defaultdict(dict)

    def insert(yomi, word, cost, left, right):
        if len(yomi) > 32 or not yomi or not word or len(word) > 32:
            return
        if not (0 <= left < dim and 0 <= right < dim):
            raise ValueError("dictionary context index")
        value = (cost, left, right)
        if word not in words[yomi] or value < words[yomi][word]:
            words[yomi][word] = value

    table = str.maketrans({k: k - 96 for k in range(0x30A1, 0x30F7)})
    for file in sorted(src.glob("*.csv")) if src else []:
        bias = {
            "Noun.name": 3400,
            "Noun.org": 2600,
            "Noun.place": 1800,
            "Noun.proper": 2000,
            "Symbol": 4800,
        }.get(file.stem, 0)
        with file.open(encoding="euc_jp", errors="replace") as stream:
            for row in csv.reader(stream):
                if len(row) < 13:
                    continue
                surface = row[0]
                yomi = row[11].translate(table)
                if (
                    "�" in surface
                    or not surface.isprintable()
                    or not all("ぁ" <= c <= "ゖ" or c == "ー" for c in yomi)
                ):
                    continue
                cost = int(row[3]) + bias + 2450
                if row[4] != "名詞" and any("ァ" <= ch <= "ヶ" for ch in surface):
                    cost += 1900
                if surface == yomi and len(yomi) >= 2 and row[4] in ("名詞", "形容詞", "動詞"):
                    cost += 1350
                insert(yomi, surface, cost, int(row[1]), int(row[2]))
    # Extra user vocabulary is data, in the same trie as all other readings.
    for row in terms.read_text(encoding="utf-8").splitlines() if terms else []:
        if row and not row.startswith("#"):
            reading, surface, cost = row.split()
            group = 1285 if src else 0
            insert(reading, surface, int(cost), group, group)

    def new(*items):
        pos = len(a)
        a.extend(items)
        return pos

    trie = {}
    for yomi in sorted(words):
        node = trie
        for ch in yomi:
            node = node.setdefault(ord(ch), {})
        node[0] = yomi

    def write(node):
        variants = words.get(node.pop(0, None), {})
        head = new(0, len(variants))
        tail = 0
        for word, (cost, left, right) in sorted(variants.items(), key=lambda kv: (kv[1], kv[0])):
            at = new(0, cost, left, MATRIX + right * dim, len(word), *map(ord, word))
            if tail:
                a[tail] = at
            tail = at

        def branch(keys):
            if not keys:
                return 0
            i = len(keys) // 2
            key = keys[i]
            return new(key, branch(keys[:i]), branch(keys[i + 1 :]), write(node[key]))

        a[head] = branch(sorted(node))
        return head

    a[BASE] = write(trie)
    a[BASE + 1] = MATRIX
    if not words:
        raise ValueError("no readings")
    digest = hashlib.sha256(a).hexdigest()
    with dest.open("xb") as output:
        output.write(a)
    return digest


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path)
    parser.add_argument(
        "--ipadic", type=Path, help="directory containing EUC-JP CSVs and matrix.def"
    )
    parser.add_argument("--terms", type=Path, help="UTF-8 rows: reading surface cost")
    args = parser.parse_args()
    print(build(args.dest, args.ipadic, args.terms))
