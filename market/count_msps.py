"""Preliminary, local-only counter for FNS SME registry XML snapshots.
Validate the official XSD and archive coverage before interpreting the results.
Never commit raw XML or INNs. Python 3.10+, standard library only.
"""
import argparse
from collections import Counter
from contextlib import contextmanager
from datetime import datetime
import json
from pathlib import Path
import xml.etree.ElementTree as ET
import zipfile

GROUPS = ("31", "18.12", "17.21", "22.22")


def group_for(code):
    return next((g for g in GROUPS if code == g or code.startswith(g + ".")), None)


def local(tag):
    return tag.rsplit("}", 1)[-1]


@contextmanager
def inputs(path):
    if path.is_dir():
        paths = sorted(p for p in path.rglob("*") if p.is_file() and p.suffix.lower() == ".xml")
        yield [(str(p.relative_to(path)), p.open) for p in paths]
    elif zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            names = sorted(n for n in z.namelist() if n.lower().endswith(".xml"))
            if any(n.lower().endswith(".zip") for n in z.namelist()):
                raise ValueError("Nested ZIP archives: extract first")
            yield [(n, lambda n=n: z.open(n)) for n in names]
    elif path.is_file() and path.suffix.lower() == ".xml":
        yield [(path.name, path.open)]
    else:
        raise ValueError("Expected ZIP, XML or directory of extracted XML files")


def documents(stream):
    stack = []
    for event, elem in ET.iterparse(stream, events=("start", "end")):
        if event == "start":
            stack.append(elem)
        else:
            if local(elem.tag) == "Документ":
                yield elem
                elem.clear()
                if len(stack) > 1:
                    stack[-2].remove(elem)
            stack.pop()


def count(path, date, expected_records=None):
    date = datetime.strptime(date, "%d.%m.%Y").strftime("%d.%m.%Y")
    audit = Counter()
    cells = Counter()
    seen = {}
    with inputs(Path(path)) as files:
        if not files:
            raise ValueError("No XML files found")
        audit["xml_files"] = len(files)
        for name, opener in files:
            before = audit["documents"]
            with opener() as stream:
                for doc in documents(stream):
                    audit["documents"] += 1
                    if doc.get("ДатаСост") != date:
                        raise ValueError(f"Missing or unexpected snapshot date in {name}")
                    category, entity = doc.get("КатСубМСП"), doc.get("ВидСубМСП")
                    if category not in {"1", "2", "3"} or not entity:
                        raise ValueError(f"Unrecognized category/type fields in {name}")
                    if entity not in {"1", "2"}:
                        audit["other_entity_type"] += 1
                        continue
                    if category == "3":
                        audit["medium_excluded"] += 1
                        continue
                    codes = {e.get("КодОКВЭД") for e in doc.iter() if local(e.tag) == "СвОКВЭДОсн" and e.get("КодОКВЭД")}
                    if not codes:
                        audit["no_main_code"] += 1
                        continue
                    if len(codes) != 1:
                        raise ValueError(f"Ambiguous main OKVED in {name}; verify XSD and code type")
                    code = codes.pop()
                    group = group_for(code)
                    if not group:
                        audit["other_main_code"] += 1
                        continue
                    key = "ИННЮЛ" if entity == "1" else "ИННФЛ"
                    inns = {e.get(key) for e in doc.iter() if e.get(key)}
                    if len(inns) != 1:
                        raise ValueError(f"Missing or ambiguous INN in {name}")
                    inn = inns.pop()
                    if not inn.isascii() or not inn.isdigit() or len(inn) != (10 if entity == "1" else 12):
                        raise ValueError(f"Unexpected INN format in {name}")
                    record = (code, entity, category)
                    if inn in seen:
                        if seen[inn] != record:
                            raise ValueError(f"Conflicting duplicate among selected candidates in {name}")
                        audit["duplicate_candidates"] += 1
                        continue
                    seen[inn] = record
                    cells[(group, category, entity)] += 1
            if audit["documents"] == before:
                raise ValueError(f"No registry documents in {name}; check XML format")
    if expected_records is not None and audit["documents"] != expected_records:
        raise ValueError("Document count differs from independently supplied expected count")
    rows = []
    for g in (*GROUPS, "TOTAL"):
        def cell(category, entity):
            return sum(cells[(h, category, entity)] for h in GROUPS) if g == "TOTAL" else cells[(g, category, entity)]
        row = {"okved": g, "micro_legal": cell("1", "1"), "micro_ip": cell("1", "2"),
               "small_legal": cell("2", "1"), "small_ip": cell("2", "2")}
        row["total"] = sum(v for k, v in row.items() if k != "okved")
        rows.append(row)
    assert rows[-1]["total"] == len(seen) == sum(r["total"] for r in rows[:-1])
    audit["unique_candidates"] = len(seen)
    return {"snapshot_date": date, "input": Path(path).name, "expected_documents": expected_records,
            "coverage_independently_verified": False,
            "scope": "Provided XML only; micro/small legal entities and IP; primary OKVED exact or dot descendants; deduplicated selected INN; not operationally eligible customers",
            "audit": dict(audit), "rows": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--date", required=True, help="Date as DD.MM.YYYY")
    parser.add_argument("--expected-records", type=int, help="Optional independent document count for the entire input")
    parser.add_argument("--output", type=Path, help="Aggregate JSON only; default stdout")
    args = parser.parse_args()
    result = count(args.input, args.date, args.expected_records)
    payload = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.write_text(payload, encoding="utf-8")
    else:
        print(payload, end="")


if __name__ == "__main__":
    main()
