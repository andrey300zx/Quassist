"""Synthetic checks only; no actual registry records or personal data."""
import tempfile
import unittest
from pathlib import Path
import zipfile
from count_msps import count, group_for

DATE = "10.11.2026"


def doc(n, code, category="1", entity="1", date=DATE):
    kind = "ИННЮЛ" if entity == "1" else "ИННФЛ"
    inn = str(n).zfill(10 if entity == "1" else 12)
    main = f'<СвОКВЭДОсн КодОКВЭД="{code}"/>' if code else ''
    return (f'<Документ ДатаСост="{date}" КатСубМСП="{category}" ВидСубМСП="{entity}">'
            f'<Субъект {kind}="{inn}"/><СвОКВЭД>{main}<СвОКВЭДДоп КодОКВЭД="31.01"/>'
            f'</СвОКВЭД></Документ>')


class CountTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.p = Path(self.temp.name) / "registry.zip"

    def write(self, *groups):
        with zipfile.ZipFile(self.p, "w") as z:
            for i, records in enumerate(groups):
                z.writestr(f"part{i}.xml", '<Файл xmlns="urn:synthetic">' + ''.join(records) + '</Файл>')

    def test_groups(self):
        self.assertEqual(group_for("31.09.2"), "31")
        self.assertEqual(group_for("17.21"), "17.21")
        self.assertIsNone(group_for("18.120"))
        self.assertIsNone(group_for("310"))

    def test_count_and_exclusions(self):
        a = doc(1, "31.09.2")
        self.write([a, doc(2, "18.12.9", entity="2"), doc(3, "17.21", category="2")],
                   [a, doc(4, "22.22", category="2", entity="2"), doc(5, "31.01", category="3"),
                    doc(6, "31.01", entity="3"), doc(7, "10.10"), doc(8, None)])
        r = count(self.p, DATE, 9)
        self.assertEqual([row["total"] for row in r["rows"]], [1, 1, 1, 1, 4])
        self.assertEqual(r["rows"][-1], {"okved": "TOTAL", "micro_legal": 1, "micro_ip": 1, "small_legal": 1, "small_ip": 1, "total": 4})
        for key in ("duplicate_candidates", "medium_excluded", "other_entity_type", "other_main_code", "no_main_code"):
            self.assertEqual(r["audit"][key], 1)
        self.assertFalse(r["coverage_independently_verified"])
        with self.assertRaises(ValueError):
            count(self.p, DATE, 10)

    def test_conflict(self):
        self.write([doc(1, "31.01"), doc(1, "18.12")])
        with self.assertRaisesRegex(ValueError, "Conflicting duplicate"):
            count(self.p, DATE)

    def test_mixed_date(self):
        self.write([doc(1, "31.01", date="10.10.2026")])
        with self.assertRaisesRegex(ValueError, "snapshot date"):
            count(self.p, DATE)

    def test_ambiguous_code(self):
        self.write([doc(1, "31.01").replace('</СвОКВЭД>', '<СвОКВЭДОсн КодОКВЭД="18.12"/></СвОКВЭД>')])
        with self.assertRaisesRegex(ValueError, "Ambiguous main OKVED"):
            count(self.p, DATE)


if __name__ == "__main__":
    unittest.main()
