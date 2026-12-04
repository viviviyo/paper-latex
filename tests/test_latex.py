#!/usr/bin/env python3
"""paper-latex 回归测试：环境配对、引用/标签、表格列数、转义字符、无编译器时的诚实降级。

    python tests/test_latex.py
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
sys.path.insert(0, str(_ROOT / "scripts"))

import lint_tex  # noqa: E402
import run_case  # noqa: E402

_TMP = Path(tempfile.mkdtemp(prefix="paper_latex_test_"))

BS = chr(92)
GOOD = (
    BS + "documentclass{article}\n"
    + BS + "begin{document}\n"
    + BS + "section{Intro}" + BS + "label{sec:intro}\n"
    + "See Section~" + BS + "ref{sec:intro} and " + BS + "cite{smith2020}.\n"
    + BS + "begin{tabular}{lc}\nA & B " + BS * 2 + "\n1 & 2 " + BS * 2 + "\n" + BS + "end{tabular}\n"
    + BS + "end{document}\n"
)
BAD = (
    BS + "documentclass{article}\n"
    + BS + "begin{document}\n"
    + BS + "section{Intro}" + BS + "label{sec:intro}\n"
    + "See Section~" + BS + "ref{sec:method}.\n"
    + BS + "begin{tabular}{lcc}\nA & B & C " + BS * 2 + "\n1 & 2 " + BS * 2 + "\n" + BS + "end{tabular}\n"
    + BS + "begin{itemize}\n" + BS + "item one\n"
    + BS + "end{document}\n"
)
BIB = "@article{smith2020,\n  title={P},\n  year={2020}\n}\n"


def _write(d: Path, name: str, text: str) -> Path:
    p = d / name
    p.write_text(text, encoding="utf-8")
    return p


class T1Lint(unittest.TestCase):
    def setUp(self) -> None:
        self.d = Path(tempfile.mkdtemp(dir=_TMP))

    def test_good_file_has_no_errors(self) -> None:
        p = _write(self.d, "ok.tex", GOOD)
        errs = [i for i in lint_tex.lint_file(p) if i["severity"] == "error"]
        self.assertEqual(errs, [])

    def test_undefined_ref(self) -> None:
        p = _write(self.d, "bad.tex", BAD)
        codes = {i["code"] for i in lint_tex.lint_file(p)}
        self.assertIn("undefined_ref", codes)

    def test_unclosed_environment(self) -> None:
        p = _write(self.d, "bad.tex", BAD)
        codes = {i["code"] for i in lint_tex.lint_file(p)}
        self.assertTrue("env_unclosed" in codes or "env_mismatch" in codes)

    def test_table_column_mismatch(self) -> None:
        p = _write(self.d, "bad.tex", BAD)
        codes = {i["code"] for i in lint_tex.lint_file(p)}
        self.assertIn("table_col_mismatch", codes)

    def test_table_ampersand_not_flagged_as_unescaped(self) -> None:
        p = _write(self.d, "ok.tex", GOOD)
        codes = [i["code"] for i in lint_tex.lint_file(p)]
        self.assertNotIn("unescaped_char", codes)

    def test_unescaped_percent(self) -> None:
        p = _write(self.d, "p.tex", GOOD.replace("See Section", "100% gain. See Section"))
        codes = {i["code"] for i in lint_tex.lint_file(p)}
        self.assertIn("unescaped_percent", codes)

    def test_unescaped_char_not_hidden_by_escaped_occurrence(self) -> None:
        p = _write(
            self.d,
            "mixed.tex",
            GOOD.replace("See Section", "Use " + BS + "_ and then bad_. See Section"),
        )
        issues = lint_tex.lint_file(p)
        char_issues = [i for i in issues if i["code"] == "unescaped_char"]
        self.assertEqual([i["line"] for i in char_issues], [4])

    def test_item_body_is_scanned_for_unescaped_char(self) -> None:
        p = _write(self.d, "item.tex", BAD.replace(BS + "item one", BS + "item one_two"))
        issues = lint_tex.lint_file(p)
        char_issues = [i for i in issues if i["code"] == "unescaped_char"]
        self.assertEqual([i["line"] for i in char_issues], [10])

    def test_escaped_special_chars_are_not_flagged(self) -> None:
        p = _write(
            self.d,
            "escaped.tex",
            GOOD.replace(
                "See Section",
                "Use " + BS + "&, " + BS + "#, and " + BS + "_. See Section",
            ),
        )
        codes = {i["code"] for i in lint_tex.lint_file(p)}
        self.assertNotIn("unescaped_char", codes)

    def test_missing_bib_entry(self) -> None:
        d = Path(tempfile.mkdtemp(dir=_TMP))
        tex = _write(d, "m.tex", GOOD)
        bib = _write(d, "r.bib", BIB)
        self.assertEqual(lint_tex.check_citations([tex], [bib]), [])
        tex2 = _write(d, "m2.tex", GOOD.replace("smith2020", "ghost2099"))
        self.assertTrue(lint_tex.check_citations([tex2], [bib]))

    def test_brace_unbalanced(self) -> None:
        p = _write(self.d, "b.tex", GOOD + BS + "caption{broken\n")
        codes = {i["code"] for i in lint_tex.lint_file(p)}
        self.assertIn("brace_unbalanced", codes)


class T2Run(unittest.TestCase):
    def _case(self, with_tex: bool = True) -> Path:
        d = Path(tempfile.mkdtemp(dir=_TMP))
        (d / "case.json").write_text(
            json.dumps({"case_id": "lx-1", "output_contract": {"issues": "", "compile": ""}}),
            encoding="utf-8")
        if with_tex:
            _write(d, "main.tex", BAD)
            _write(d, "refs.bib", BIB)
        return d

    def test_no_tex_fails_honestly(self) -> None:
        case = self._case(with_tex=False)
        res = run_case.run(case, case / "out")
        self.assertEqual(res["status"], "failed")
        self.assertTrue(res["error"])

    def test_issues_and_summary(self) -> None:
        case = self._case()
        res = run_case.run(case, case / "out")
        self.assertGreater(res["summary"]["total"], 0)
        self.assertTrue(res["issues"])

    def test_compile_reported_honestly_when_absent(self) -> None:
        case = self._case()
        res = run_case.run(case, case / "out")
        c = res["compile"]
        if not c.get("attempted"):
            self.assertIn("reason", c)
            self.assertTrue(any("编译" in u for u in res["uncertainty"]))

    def test_fixes_md_written(self) -> None:
        case = self._case()
        out = case / "out"
        run_case.run(case, out)
        self.assertTrue((out / "fixes.md").is_file())

    def test_contract_echoed(self) -> None:
        case = self._case()
        res = run_case.run(case, case / "out")
        self.assertIn("output_contract_echo", res)
        for k in ("issues", "compile"):
            self.assertIn(k, res["output_contract_echo"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
