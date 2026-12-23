import sqlite3
import unittest

from classifier import classify_property


class TaxDeedClassificationTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript("""
            CREATE TABLE notices (
                id INTEGER PRIMARY KEY,
                property_id INTEGER NOT NULL,
                notice_date TEXT,
                penalty_amount REAL
            );
            CREATE TABLE liens (
                id INTEGER PRIMARY KEY,
                property_id INTEGER NOT NULL,
                lien_date TEXT,
                amount REAL,
                released INTEGER DEFAULT 0,
                release_date TEXT
            );
            CREATE TABLE transfers (
                id INTEGER PRIMARY KEY,
                property_id INTEGER NOT NULL,
                recording_date TEXT,
                transfer_type TEXT
            );
        """)
        self.conn.execute(
            "INSERT INTO notices (property_id, notice_date, penalty_amount) VALUES (1, '2024-01-10', 0)"
        )

    def tearDown(self):
        self.conn.close()

    def test_tax_deed_with_prior_lien_remains_tax_sale(self):
        self.conn.execute(
            "INSERT INTO liens (property_id, lien_date, amount, released) VALUES (1, '2024-02-01', 1200, 0)"
        )
        self.conn.execute(
            "INSERT INTO transfers (property_id, recording_date, transfer_type) VALUES (1, '2024-05-01', 'tax_deed')"
        )

        result = classify_property(1, self.conn)

        self.assertEqual(result["classification"], "tax_sale_after_code_enforcement")
        self.assertTrue(result["has_lien"])
        self.assertTrue(result["has_government_sale"])

    def test_tax_deed_without_lien_is_tax_sale(self):
        self.conn.execute(
            "INSERT INTO transfers (property_id, recording_date, transfer_type) VALUES (1, '2024-05-01', 'tax_deed')"
        )

        result = classify_property(1, self.conn)

        self.assertEqual(result["classification"], "tax_sale_after_code_enforcement")
        self.assertFalse(result["has_lien"])

    def test_sheriff_deed_with_prior_lien_keeps_existing_category(self):
        self.conn.execute(
            "INSERT INTO liens (property_id, lien_date, amount, released) VALUES (1, '2024-02-01', 1200, 0)"
        )
        self.conn.execute(
            "INSERT INTO transfers (property_id, recording_date, transfer_type) VALUES (1, '2024-05-01', 'sheriff_deed')"
        )

        result = classify_property(1, self.conn)

        self.assertEqual(result["classification"], "confirmed_government_taking")
        self.assertTrue(result["has_lien"])


if __name__ == "__main__":
    unittest.main()
