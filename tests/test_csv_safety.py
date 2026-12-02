import csv
import io
import unittest

from csv_safety import safe_csv_cell


class CsvSafetyTests(unittest.TestCase):
    def test_formula_prefixes_are_treated_as_text(self):
        values = (
            "=1+1",
            "+SUM(A1:A2)",
            "-CMD|' /C calc'!A0",
            "@SUM(1,2)",
            "  =HYPERLINK(\"https://example.invalid\",\"open\")",
            "\t=1+1",
            "\r\n+1",
            "\ufeff@SUM(1,2)",
        )
        for value in values:
            with self.subTest(value=value):
                self.assertEqual(safe_csv_cell(value), "'" + value)

    def test_ordinary_text_and_numbers_are_unchanged(self):
        for value in ("Parcel 123", "Owner Name", "123", "", None, 42, -12.5):
            with self.subTest(value=value):
                self.assertEqual(safe_csv_cell(value), value)

    def test_csv_writer_preserves_text_marker(self):
        output = io.StringIO()
        csv.writer(output).writerow([safe_csv_cell("=1+1")])
        self.assertEqual(next(csv.reader(io.StringIO(output.getvalue()))), ["'=1+1"])


if __name__ == "__main__":
    unittest.main()
