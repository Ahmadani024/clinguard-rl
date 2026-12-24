"""Check that Android ships the same formulary as the Python verifier."""

import json
import re
import unittest
from pathlib import Path

from src.rewards.pk_brands import PK_BRAND_DB

ROOT = Path(__file__).resolve().parents[1]
ANDROID_ASSET = ROOT / "android/app/src/main/assets/pk_brands.js"


class FormularyParityTest(unittest.TestCase):
    def test_android_matches_python(self):
        html = ANDROID_ASSET.read_text(encoding="utf-8")
        declaration = re.search(r"\bconst\s+PK_BRAND_DB\s*=\s*", html)
        self.assertIsNotNone(declaration, "Missing PK_BRAND_DB in the Android asset")

        # Decode only the JSON value, leaving the surrounding JavaScript untouched.
        android, _ = json.JSONDecoder().raw_decode(html, declaration.end())
        self.assertIsInstance(android, dict)
        self.assertTrue(PK_BRAND_DB, "The Python formulary is empty")
        self.assertSetEqual(set(PK_BRAND_DB), set(android))
        for brand, expected in PK_BRAND_DB.items():
            with self.subTest(brand=brand):
                self.assertDictEqual(expected, android[brand])
