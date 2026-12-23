"""Stdlib unit tests; no browser, network, credentials or application imports."""
import unittest
from scripts.uat_browser import BASE_MAIN, MATRIX, origin, validate_target, percentile, summaries, result

class TestHarness(unittest.TestCase):
    def test_target_must_be_explicit(self):
        for url, allow, confirmed in [
            ("https://test.example/", "https://test.example/", False),
            ("https://production.example/", "https://test.example/", True),
            ("https://secret:pw@test.example/", "https://test.example/", True),
            ("http://test.example/", "http://test.example/", True),
            ("https://test.example/?token=fake", "https://test.example/", True),
        ]:
            with self.subTest(url=url):
                with self.assertRaises(ValueError):
                    validate_target(url, allow, confirmed)
        self.assertEqual(validate_target("https://test.example/path", "https://test.example/", True), "https://test.example/path")
        self.assertEqual(origin("http://127.0.0.1:8501"), ("http", "127.0.0.1", 8501))
    def test_percentiles(self):
        self.assertEqual(percentile([1, 2, 3, 4, 5], .95), 5)
        self.assertIsNone(percentile([], .95))
    def test_summary_excludes_nonpass_and_separates_role_modes(self):
        rows=[result("U01","Admin","login","cold","e","o","pass",10),
              result("U01","Admin","login","cold","e","o","pass",20),
              result("U01","Admin","login","cold","e","o","error",999),
              result("U01","Admin","login","warm","e","o","pass",3)]
        s=summaries(rows)
        self.assertEqual(s[0]["n"], 2)
        self.assertEqual(s[0]["p50_ms"], 15)
        self.assertEqual(s[0]["p95_approx_ms"], 20)
        self.assertEqual(s[1]["n"], 1)
    def test_matrix_17_and_feature_tags(self):
        self.assertEqual([r[0] for r in MATRIX], [f"U{i:02}" for i in range(1,18)])
        self.assertEqual({r[0] for r in MATRIX if r[3]=="feature-only"}, {"U05","U06"})
        self.assertEqual(len(BASE_MAIN), 40)

if __name__=="__main__":
    unittest.main()
