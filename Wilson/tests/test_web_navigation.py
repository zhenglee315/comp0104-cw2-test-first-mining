"""Keep the numbered research chapters, anchors and localized headings aligned."""

from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2] / "Wilson"
CHAPTERS = [
    ("results", None),
    ("measured-flow", "measuredFlowKicker"),
    ("figures", "figuresKicker"),
    ("conclusion", "conclusionKicker"),
    ("report", "reportKicker"),
    ("validity", "validityKicker"),
    ("overview", "course"),
    ("architecture", "architectureKicker"),
    ("steps", "stepsKicker"),
    ("rules", "rulesKicker"),
    ("maintenance", "maintenanceKicker"),
]


class WebNavigationTest(unittest.TestCase):
    def test_measured_flow_has_its_own_evidence_chapter(self):
        html = (ROOT / "index.html").read_text()
        nav = re.search(r'<nav class="nav-links"[^>]*>(.*?)</nav>', html, re.S)[1]
        evidence = nav.split('data-i18n="navEvidence"')[1].split('data-i18n="navWrite"')[0]
        self.assertIn('href="#measured-flow"', evidence)
        flow = re.search(r'<section id="measured-flow"[^>]*>(.*?)</section>', html, re.S)[1]
        architecture = re.search(r'<section id="architecture"[^>]*>(.*?)</section>', html, re.S)[1]
        self.assertEqual(html.count('id="research-flow-content"'), 1)
        self.assertIn('id="research-flow-content"', flow)  # legacy deep links remain valid
        self.assertNotIn('id="research-flow-content"', architecture)
        self.assertIn('href="#measured-flow"', architecture)
        self.assertIn('id="performance-content"', architecture)

    def test_numbered_sidebar_follows_document_order(self):
        html = (ROOT / "index.html").read_text()
        nav = re.search(r'<nav class="nav-links"[^>]*>(.*?)</nav>', html, re.S)[1]
        links = re.findall(r'<a href="#([^\"]+)"[^>]*><span class="nav-index">([^<]+)</span>', nav)
        main = re.search(r'<main id="main-content"[^>]*>(.*?)</main>', html, re.S)[1]
        sections = re.findall(r'<section\b[^>]*\bid="([^\"]+)"', main)
        self.assertEqual(sections, [section for section, _ in CHAPTERS])
        self.assertEqual(links, [(section, f"{number:02d}")
                                 for number, section in enumerate(sections, 1)] + [("flow-explorer", "EX")])
        self.assertIn('href="#results" data-i18n="backTop"', main)

    def test_all_localized_chapter_headings_match_sidebar_numbers(self):
        html = (ROOT / "index.html").read_text()
        translations = (ROOT / "web/i18n.js").read_text()
        for number, (section, key) in enumerate(CHAPTERS, 1):
            if key is None:
                self.assertIn('id="cmp-kicker">01 ·', html)
                continue
            with self.subTest(section=section):
                self.assertRegex(html, rf'data-i18n(?:-text)?="{key}">(?:<[^>]+>[^<]*</[^>]+>)?{number:02d} ·')
                values = re.search(rf'"{key}":\s*\[(.*?)\]', translations, re.S)[1]
                labels = re.findall(r'"([^\"]+)"', values)
                self.assertEqual(len(labels), 3)
                self.assertTrue(all(label.startswith(f"{number:02d} ·") for label in labels), labels)
        tool_labels = re.search(r'"navInteractive":\s*\[(.*?)\]', translations, re.S)[1]
        self.assertEqual(len(re.findall(r'"([^\"]+)"', tool_labels)), 3)


if __name__ == "__main__":
    unittest.main()
