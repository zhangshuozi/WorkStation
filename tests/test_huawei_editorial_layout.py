import sys
import unittest
from pathlib import Path

scripts = Path(__file__).resolve().parents[1] / "plugins/screenshot-problems/skills/make-paper/scripts"
sys.path.insert(0, str(scripts))
from authoring.huawei_editorial import clean_solution, layout_ok


class HuaweiEditorialTest(unittest.TestCase):
    def test_remove_card_and_language_notes_preserving_code(self):
        block = "```python\n### Python\nprint('hot100')\n```"
        expected = "## 代码实现\n\n#code-switcher\n" + block + "\n#code-switcher\n"
        old = expected.replace("#code-switcher", "### Python\n\n递归回溯。\n\n#code-switcher", 1)
        old += '#hot100-card {\n  href: "/codenote/hot100",\n}\n'
        self.assertFalse(layout_ok(old))
        self.assertEqual(clean_solution(old), expected)
        self.assertTrue(layout_ok(expected))

    def test_legacy_interleaved_languages(self):
        source = "## 代码实现\n### Python\n```python\npass\n```\n### C++\n```cpp\nint x;\n```\n"
        updated = clean_solution(source)
        self.assertTrue(layout_ok(updated))
        self.assertEqual(updated.count("#code-switcher"), 2)
        self.assertEqual(clean_solution(updated), updated)
