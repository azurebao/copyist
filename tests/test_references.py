import unittest

from copyist import references as r


class FindReferences(unittest.TestCase):
    def labels(self, text, custom=""):
        return [x["label"] for x in r.find_references(text, r.compile_custom(custom))]

    def test_slash_and_spaced_forms(self):
        self.assertEqual(self.labels("See HO 45/9876 and MS/12/3a; FO 371/12345."), ["HO 45/9876", "MS/12/3A", "FO 371/12345"])

    def test_prose_and_dates_are_not_references(self):
        self.assertEqual(self.labels("On 12/3/1965 we met, and/or not. 3/4 of them came."), [])

    def test_a_range_is_not_a_single_reference(self):
        self.assertEqual(self.labels("Boxes HO 45/1-40 were seen"), [])

    def test_duplicates_collapse(self):
        self.assertEqual(self.labels("MS/1/2 and MS / 1 / 2"), ["MS/1/2"])

    def test_custom_patterns_first_and_group_kept(self):
        labels = self.labels("Add MS 4/2/1 and file J001-002-0034 (ref: X-77)",
                             "Add MS \\d+(?:/\\d+)*\nJ\\d{3}-\\d{3}-\\d{4}\nref: (X-\\d+)")
        self.assertEqual(labels, ["ADD MS 4/2/1", "J001-002-0034", "X-77"])

    def test_bad_custom_pattern_names_the_line(self):
        with self.assertRaisesRegex(ValueError, "line 2"):
            r.compile_custom("ok\n(unclosed")


class Ranges(unittest.TestCase):
    def test_inside_and_outside(self):
        self.assertTrue(r.in_range("HO 45/7", "HO 45/1-40"))
        self.assertFalse(r.in_range("HO 45/41", "HO 45/1-40"))
        self.assertTrue(r.in_range("MS/3/4", "MS/3/1-MS/3/9"))
        self.assertFalse(r.in_range("MS/4/4", "MS/3/1-MS/3/9"))
        self.assertTrue(r.in_range("MS/3/4", "MS/3/4"))

    def test_a_parent_does_not_cover_children(self):
        self.assertFalse(r.in_range("MS/3/4", "MS/3"))


class Catalogue(unittest.TestCase):
    CSV = ("Call number,Title,Date,Description\n"
           "MS/12/1-MS/12/9,Library committee minutes,1950-1955,Minutes on shelving and the reading room\n"
           "MS/13/1,Building accounts,1956,Invoices for heating and repairs\n"
           "MS/14/2,Staff letters,1957,Correspondence about appointments\n").encode()

    def test_parse_finds_columns(self):
        entries = r.parse_catalogue(self.CSV)
        self.assertEqual(entries[0]["reference"], "MS/12/1-MS/12/9")
        self.assertEqual(entries[1]["title"], "Building accounts")

    def test_parse_chinese_headers_and_semicolons(self):
        entries = r.parse_catalogue("档号;题名;日期\nJ1-2-3;会议记录;1960\n".encode())
        self.assertEqual(entries, [{"reference": "J1-2-3", "title": "会议记录", "date": "1960", "description": ""}])

    def test_parse_requires_reference_column(self):
        with self.assertRaises(ValueError):
            r.parse_catalogue(b"title,date\nA,1\n")

    def test_matches_exact_then_range(self):
        entries = r.parse_catalogue(self.CSV)
        self.assertEqual([e["title"] for e in r.catalogue_matches(entries, "MS/13/1")], ["Building accounts"])
        self.assertEqual([e["title"] for e in r.catalogue_matches(entries, "MS/12/4")], ["Library committee minutes"])

    def test_suggestions_prefer_printed_reference_then_shared_words(self):
        entries = r.parse_catalogue(self.CSV)
        printed = r.suggest(entries, "Folder MS/12/4. Minutes of the committee.")
        self.assertEqual(printed[0]["title"], "Library committee minutes")
        self.assertEqual(printed[0]["printed_reference"], "MS/12/4")
        words = r.suggest(entries, "Invoices for the heating repairs were paid")
        self.assertEqual(words[0]["title"], "Building accounts")
        self.assertEqual(r.suggest(entries, "Nothing related here at all"), [])


if __name__ == "__main__":
    unittest.main()
