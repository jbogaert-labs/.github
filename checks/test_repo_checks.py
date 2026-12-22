import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

SCRIPT = pathlib.Path(__file__).with_name("repo_checks.py")


class RepoChecks(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.root = pathlib.Path(self.dir.name)
        subprocess.run(["git", "init", "-q", self.root], check=True)
        self.write("locales/en.json", json.dumps({"save": "Save", "_note": "Niet voor het scherm"}))

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def check(self, *args, **env):
        subprocess.run(["git", "-C", self.root, "add", "-A"], check=True)
        done = subprocess.run([sys.executable, SCRIPT, *args], cwd=self.root, capture_output=True, text=True,
                              env={**os.environ, "OWN_NAMES": "", **env})
        return done.returncode, done.stdout

    def test_english_is_clean(self):
        self.write("README.md", "# App\n\nSet `BEHEER=uit`. Updated from {van} to {tot}.\n\n🇳🇱 Dit is ook in het Nederlands\nen dat mag hier.\n\n## Nederlands\n\nDit is het Nederlandse deel.\n")
        self.assertEqual(self.check("language")[0], 0)

    def test_dutch_sentence_in_locale_fails(self):
        self.write("locales/en.json", json.dumps({"a": "De verbinding is niet gelukt"}))
        code, out = self.check("language")
        self.assertEqual(code, 1)
        self.assertIn("locales/en.json:1", out)

    def test_short_dutch_label_fails(self):
        self.write("web/areas/admin.en.ts", 'export default {\n  save: "Opslaan",\n}\n')
        code, out = self.check("language")
        self.assertEqual(code, 1)
        self.assertIn("admin.en.ts:2", out)

    def test_docs_page_with_translation_is_checked(self):
        self.write("docs/use.md", "Kies hier het bestand dat je wilt openen.\n")
        self.assertEqual(self.check("language")[0], 0)
        self.write("docs/use.nl.md", "Kies hier het bestand.\n")
        self.assertEqual(self.check("language")[0], 1)

    def test_english_after_dutch_part_is_checked(self):
        self.write("README.md", "## Nederlands\n\nDit is het deel.\n\n## Support\n\nDit is niet goed.\n")
        code, out = self.check("language")
        self.assertEqual(code, 1)
        self.assertIn("README.md:7", out)
        self.assertNotIn("README.md:3", out)

    def test_screens(self):
        self.write("out/home.txt", "Dashboard\nLaatste controle: 3 minuten geleden\n")
        self.assertEqual(self.check("language", "--text-dir", "out")[0], 1)
        self.write("empty/x.md", "")
        self.assertEqual(self.check("language", "--text-dir", "empty")[0], 2)

    def test_exception(self):
        self.write("locales/en.json", json.dumps({"a": "Click Toepassen (Apply)"}))
        self.assertEqual(self.check("language")[0], 1)
        self.write(".language-allow", "# label of another app\n\nToepassen \\(Apply\\)\n")
        self.assertEqual(self.check("language")[0], 0)
        self.write(".language-allow", "(\n")
        self.assertEqual(self.check("language")[0], 2)

    def test_nothing_to_check_is_an_error(self):
        os.remove(self.root / "locales/en.json")
        self.assertEqual(self.check("language")[0], 2)

    def test_links(self):
        self.write("a.md", "# Één kop\n\n[ok](docs/b.md#second-part) [self](#één-kop) `[no](x.md)`\n")
        self.write("docs/b.md", "## Second part\n\n```\n[no](x.md)\n```\n[up](../a.md)\n")
        self.assertEqual(self.check("links")[0], 0)
        self.write("docs/b.md", "[gone](c.md)\n[head](../a.md#nope)\n")
        code, out = self.check("links")
        self.assertEqual(code, 1)
        self.assertIn("docs/b.md:1", out)
        self.assertIn("docs/b.md:2", out)
        self.assertIn("a.md:3", out)

    def test_names(self):
        self.write("x.conf", "net 192.168.0.0/16\nversion 10.1.2\n")
        self.assertEqual(self.check("names")[0], 0)
        address = ".".join(["192", "168", "77", "5"])
        self.write("x.conf", f"host {address}\nserver secret-host\n")
        code, out = self.check("names", OWN_NAMES="secret-host\n")
        self.assertEqual(code, 1)
        self.assertIn("x.conf:1", out)
        self.assertIn("x.conf:2", out)
        self.assertNotIn("secret-host", out)
        self.assertNotIn(address, out)


if __name__ == "__main__":
    unittest.main()
