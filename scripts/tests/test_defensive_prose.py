"""Behavioral invariants for lexical triage and incremental review, not prose scores."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "check_defensive_prose.py"
SPEC = importlib.util.spec_from_file_location("defensive_prose", SCRIPT)
dp = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(dp)


class DefensiveProseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.path = self.root / "含空格 paper.tex"

    def tearDown(self):
        self.temp.cleanup()

    def write(self, text, name=None):
        path = self.root / name if name else self.path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def scan(self, text, **kw):
        return dp.scan(self.write(text), **kw)

    def reviewed(self, report):
        return {"schema_version": 1, "decisions": [dict(id=c["id"], fingerprint=c["fingerprint"],
                action="keep", reason="The supplied condition limits the stated guarantee.")
                for c in report["candidates"] if c["tier"] == 1]}

    def test_tail_and_middle_priorities(self):
        report = self.scan("This does not imply consistency. The construction uses independent draws. "
                           "The displayed expectation determines its scale. The variance completes the analysis.")
        self.assertEqual(report["counts"]["tier2"], 1)
        report = self.scan("The construction uses independent draws. This does not imply consistency.")
        self.assertEqual(report["counts"]["tier1"], 1)

    def test_advantage_not_automatic_failure(self):
        report = self.scan("The argument requires no fourth moment and its constants are independent of the dimension.")
        self.assertEqual(report["counts"]["tier1"], 0)
        self.assertEqual(report["counts"]["tier2"], 1)
        self.assertTrue(dp.verify(report)["ok"])

    def test_mixed_advantage_and_defense_is_reviewed(self):
        report = self.scan("The argument requires no fourth moment but does not imply uniform validity.")
        self.assertEqual(report["counts"]["tier1"], 1)

    def test_science_negative_can_be_retained(self):
        report = self.scan("This estimator is not a consistent estimator on the specified class.")
        self.assertFalse(dp.verify(report)["ok"])
        self.assertTrue(dp.verify(report, self.reviewed(report))["ok"])
        self.assertFalse(dp.verify(report, self.reviewed(report))["semantic_correctness_certified"])

    def test_audit_context_not_word_blacklist(self):
        self.assertEqual(self.scan("The peer review literature measures agreement.")["counts"]["tier1"], 0)
        report = self.scan("This example has not undergone external peer review or machine verification.")
        self.assertEqual(report["counts"]["tier1"], 1)
        self.assertTrue(dp.verify(report, self.reviewed(report))["ok"])

    def test_disclosure_context(self):
        path = self.write("# Disclosure\n\nThe assistant is not an author.\n\n# Results\n\nThis does not imply optimality.", "paper.md")
        report = dp.scan(path)
        self.assertEqual(report["candidates"][0]["role"], "disclosure")
        self.assertEqual(report["candidates"][0]["tier"], 2)
        self.assertEqual(report["candidates"][1]["tier"], 1)

    def test_math_comments_code_and_bibliography_skipped(self):
        report = self.scan(r"""% This does not imply consistency.
The identity $\text{does not imply}$ is given by Eq. \ref{not-a}.

\begin{equation}
\text{This is not a proof.}
\end{equation}

\begin{verbatim}
This does not establish a bound.
\end{verbatim}

\begin{thebibliography}{9}
\bibitem{x} This does not establish a bound.
\end{thebibliography}
""")
        self.assertEqual(report["counts"]["tier1"], 0)
        self.assertEqual(report["counts"]["tier2"], 0)

    def test_markdown_code_and_comment_skipped(self):
        path = self.write("```text\nThis does not imply a bound.\n```\n\n<!-- This is not a proof. -->\n\nThe `not` token is a string.", "p.md")
        self.assertEqual(dp.scan(path)["candidates"], [])

    def test_math_environment_variants_and_remote_changes(self):
        for environment in ["alignat", "flalign*", "eqnarray", "aligned"]:
            math = "\\begin{" + environment + "}\n\\text{This does not imply a bound.} &= 1\n\\end{" + environment + "}"
            text = "This does not establish uniform validity.\n\nAnother paragraph.\n\n" + math
            report = self.scan(text)
            self.assertEqual(len(report["candidates"]), 1)
            self.write(text.replace("&= 1", "&= 2"))
            self.assertFalse(dp.verify(report, self.reviewed(report))["ok"])

    def test_percent_content_in_code_is_not_a_comment_for_hashing(self):
        text = "This does not establish uniform validity.\n\nAnother paragraph.\n\n\\begin{verbatim}\n% output_format = 1\n\\end{verbatim}"
        report = self.scan(text)
        self.write(text.replace("output_format = 1", "output_format = 2"))
        self.assertFalse(dp.verify(report, self.reviewed(report))["ok"])

    def test_protected_block_with_blank_lines_invalidates_review(self):
        for block, name in [("\\begin{verbatim}\nalpha = 1\n\nbeta = 2\n\\end{verbatim}", "p.tex"),
                            ("```python\nalpha = 1\n\nbeta = 2\n```", "p.md"),
                            ("\\begin{alignat}\nx &= 1\n\ny &= 2\n\\end{alignat}", "m.tex")]:
            text = "This does not establish consistency.\n\nAnother paragraph.\n\n" + block
            path = self.write(text, name)
            report = dp.scan(path)
            path.write_text(text.replace("= 2", "= 3"), encoding="utf-8")
            self.assertFalse(dp.verify(report, self.reviewed(report))["ok"])

    def test_markdown_longer_closing_fences_and_code_spans(self):
        for text in ["```text\nThis does not establish consistency.\n````",
                     "~~~text\nThis does not establish consistency.\n~~~~",
                     "The ``not a `simple` expression`` token is literal."]:
            path = self.write(text, "p.md")
            self.assertEqual(dp.scan(path)["candidates"], [])

    def test_unclosed_markdown_fence_runs_to_end(self):
        path = self.write("```text\nThis does not establish consistency.", "p.md")
        self.assertEqual(dp.scan(path)["candidates"], [])

    def test_bibliography_entries_skipped_without_hiding_next_section(self):
        path = self.write("# References\n\nSmith. This does not establish consistency.\n\n# Discussion\n\nThis does not imply optimality.", "p.md")
        report = dp.scan(path)
        self.assertEqual(len(report["candidates"]), 1)
        self.assertIn("optimality", report["candidates"][0]["text"])
        report = self.scan("\\begin{filecontents*}{refs.bib}\n@article{x,title={This does not imply optimality.}}\n\\end{filecontents*}")
        self.assertEqual(report["candidates"], [])

    def test_multparagraph_quote_role_and_context(self):
        report = self.scan("\\begin{quote}\nFirst quoted paragraph.\n\nThe proof is not an estimator.\n\\end{quote}\n\nThis does not establish consistency.")
        self.assertEqual(report["candidates"][0]["role"], "quotation")
        self.assertEqual(report["candidates"][0]["tier"], 2)
        self.assertEqual(report["candidates"][1]["role"], "body")
        self.assertTrue(report["candidates"][0]["neighbors"])

    def test_sentence_split_ignores_math_and_abbreviations(self):
        report = self.scan("This does not imply a bound. In Fig. 2, $x=1.2$ is fixed. "
                           "The diagram shows the sample. The scale is supplied.")
        self.assertEqual(report["candidates"][0]["tier"], 2)
        self.assertFalse(report["candidates"][0]["paragraph_end"])

    def test_chinese_negation(self):
        report = self.scan("结果给出了方差表达式。这不意味着一致收敛。")
        self.assertEqual(report["counts"]["tier1"], 1)

    def test_repeated_group_and_group_decision(self):
        report = self.scan("The estimate requires no fourth moment.\n\n"
                           "The estimate requires no fourth moment.")
        self.assertEqual(report["counts"]["groups"], 1)
        self.assertEqual(report["counts"]["tier1"], 2)
        group = report["groups"][0]
        review = {"schema_version": 1, "decisions": [dict(id=group["id"], fingerprint=group["fingerprint"],
                   action="keep", reason="These are separate self-contained summaries with the same valid assumption scope.")]}
        self.assertTrue(dp.verify(report, review)["ok"])
        c = report["candidates"][0]
        review["decisions"].append(dict(id=c["id"], fingerprint=c["fingerprint"], action="delete", reason="Duplicate here."))
        result = dp.verify(report, review)
        self.assertEqual(len(result["pending"]), 1)

    def test_paragraph_merge_changes_group(self):
        report = self.scan("This does not imply optimality.\n\nThis does not imply optimality.")
        self.write("This does not imply optimality. This does not imply optimality.")
        result = dp.verify(report, self.reviewed(report))
        self.assertFalse(result["ok"])
        self.assertEqual(result["counts"]["groups"], 0)

    def test_safe_wrapping_reuses_review(self):
        report = self.scan("A fixed family of estimators is analyzed. This does not imply uniform validity.\n\nThe analysis ends here.")
        self.write("A fixed family of estimators is analyzed.\nThis does not imply uniform validity.   \n\nThe analysis ends here.")
        self.assertTrue(dp.verify(report, self.reviewed(report))["ok"])

    def test_comment_only_line_reuses_review(self):
        report = self.scan("A fixed family is analyzed. This does not imply uniform validity.\n\nThe analysis ends here.")
        self.write("% editorial note\nA fixed family is analyzed. This does not imply uniform validity.\n\n% another note\nThe analysis ends here.")
        self.assertTrue(dp.verify(report, self.reviewed(report))["ok"])

    def test_inline_comment_not_safely_discarded(self):
        original = "This does not imply uniform validity.\n\nA sample is taken."
        report = self.scan(original)
        self.write(original.replace("uniform validity", "uniform% join\nvalidity"))
        self.assertFalse(dp.verify(report, self.reviewed(report))["ok"])

    def test_punctuation_and_quantifier_changes_require_review(self):
        for replacement in ["This does not imply uniform validity!", "This does not imply pointwise validity."]:
            report = self.scan("This does not imply uniform validity.")
            self.write(replacement)
            self.assertFalse(dp.verify(report, self.reviewed(report))["ok"])

    def test_unchanged_distant_paragraph_reuses_review(self):
        text = "This does not imply uniform validity.\n\nA separate discussion follows.\n\nThe background is brief.\n\nClosing remarks."
        report = self.scan(text)
        self.write(text.replace("The background is brief.", "The background is now concise."))
        self.assertTrue(dp.verify(report, self.reviewed(report))["ok"])

    def test_neighbor_change_requires_review(self):
        text = "This does not imply uniform validity.\n\nA separate discussion follows."
        report = self.scan(text)
        self.write(text.replace("separate", "connected"))
        self.assertFalse(dp.verify(report, self.reviewed(report))["ok"])

    def test_remote_definition_math_and_macro_change_require_review(self):
        for before, after in [("Define T as the median.", "Define T as the mean."),
                              ("The scale is $n^{-1}$.", "The scale is $n^{-2}$."),
                              (r"\newcommand{\a}{A}", r"\newcommand{\a}{B}")]:
            text = "This does not imply uniform validity.\n\nA discussion follows.\n\n" + before
            report = self.scan(text)
            self.write(text.replace(before, after))
            self.assertFalse(dp.verify(report, self.reviewed(report))["ok"])

    def test_removed_candidate_needs_no_bookkeeping(self):
        report = self.scan("This does not imply uniform validity.")
        self.write("The result is pointwise.")
        self.assertTrue(dp.verify(report)["ok"])

    def test_new_candidate_not_covered_by_old_review(self):
        report = self.scan("The result is pointwise.")
        self.write("This does not imply uniform validity.")
        self.assertFalse(dp.verify(report)["ok"])

    def test_static_include_root_resolution_and_input_change(self):
        self.write("This does not imply uniform validity.", "sections/one.tex")
        self.write("A separate appendix.", "two.tex")
        report = self.scan(r"\input{sections/one}" + "\n\n" + r"\input{two}")
        self.assertTrue(report["coverage"]["complete"])
        self.assertEqual(len(report["coverage"]["files"]), 3)
        self.write("An appendix definition: define X as a scalar.", "two.tex")
        self.assertFalse(dp.verify(report, self.reviewed(report))["ok"])

    def test_missing_dynamic_cycle_and_escape_inputs_fail_closed(self):
        for text in [r"\input{missing}", r"\input{\chapter}", r"\input{../outside}", r"\input missing", r"\subfile{chapter}"]:
            self.assertFalse(self.scan(text)["coverage"]["complete"])
        self.write(r"\input{loop}", "loop.tex")
        report = self.scan(r"\input{loop}")
        self.assertFalse(report["coverage"]["complete"])
        self.assertFalse(dp.verify(report)["ok"])

    def test_line_selection_keeps_neighbor_context_and_source_lines(self):
        text = "This does not imply uniform validity.\n\nA separate discussion follows.\n\nThis does not establish optimality."
        report = self.scan(text, lines=(5, 5))
        self.assertEqual(len(report["candidates"]), 1)
        self.assertEqual(report["candidates"][0]["line"], 5)
        self.write(text.replace("separate", "connected"))
        self.assertFalse(dp.verify(report, self.reviewed(report))["ok"])

    def test_invalid_review_and_incomplete_input(self):
        report = self.scan("This does not establish optimality.")
        review = self.reviewed(report)
        review["decisions"][0]["reason"] = "  "
        self.assertFalse(dp.verify(report, review)["ok"])
        review["decisions"] *= 2
        with self.assertRaises(ValueError):
            dp.verify(report, review)
        self.assertFalse(dp.scan(self.root / "absent.tex")["coverage"]["complete"])

    def test_safe_report_location_and_no_manuscript_mutation(self):
        original = "This does not establish optimality."
        self.write(original)
        before = self.path.read_bytes()
        result = subprocess.run([sys.executable, str(SCRIPT), "scan", str(self.path), "--output", str(self.root/"scan.json")], capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertFalse((self.root/"REVIEW.json").exists())
        with self.assertRaises(ValueError):
            dp.save_report(SCRIPT.parent.parent / "private.json", {})
        with self.assertRaises(ValueError):
            dp.save_report(self.path, {})

    def test_zero_tier1_cli_verify_without_review(self):
        report = self.scan("The result requires no boundedness assumption.")
        dp.save_report(self.root/"scan.json", report)
        result = subprocess.run([sys.executable, str(SCRIPT), "verify", str(self.root/"scan.json")], capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
