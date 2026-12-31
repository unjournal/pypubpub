"""Evaluators are named only with their agreement. All names here are invented."""

import contextlib
import io
import json
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
for path in (SCRIPTS, SCRIPTS / "pubpub_automation", SCRIPTS / "coda_integration"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import create_packages_from_coda as coda
import create_package_from_data as direct
from package_assembler import EvaluationData, EvaluationPackageData, PackageAssembler, PaperMetadata
from template_generator import TemplateGenerator
from scripts.add_evaluation_to_package import assert_config_respects_consent

NAMES = ["Zelda Quimby", "Orrin Fasthwaite"]
CODES = ["bluefinch77", "greyheron42"]


def row(i, summary="A careful and complete report."):
    return {"paper_name": "Invented paper", "paper_link": "https://example.org/p",
            "evaluator_name": NAMES[i], "evaluator_code": CODES[i], "summary": summary,
            "ratings": {"overall_assessment": {"lower": 1, "mid": 2, "upper": 3}},
            "comments": {"overall": "Fine."}}


class CodaPackageTests(unittest.TestCase):
    def run_package(self, rows=None, **kwargs):
        """Run the real script with fake Coda and PubPub; return all it would send or print."""
        rows = rows or [row(0), row(1)]
        self.created = []

        def fake_package(**kw):
            self.created.append(kw)
            return types.SimpleNamespace(
                eval_summ_pub={"id": "s", "slug": "s"},
                activePubs=[(str(i), {"slug": f"e{i}"}) for i in range(len(rows))])

        creator = object.__new__(coda.CodaToPubPubCreator)
        creator.email = creator.password = creator.community_id = "x"
        creator.community_url = "https://example.org"
        creator.coda_fetcher = mock.Mock()
        creator.coda_fetcher.get_evaluations_for_paper.return_value = rows
        creator._pubhelper = mock.Mock()
        out = io.StringIO()
        with mock.patch("pypubpub.Pubv6.EvaluationPackage", fake_package), contextlib.redirect_stdout(out):
            result = creator.create_package("Invented", **kwargs)
        docs = [c.kwargs["doc"] for c in creator._pubhelper.replace_pub_text.call_args_list]
        self.assertEqual(len(docs), len(rows) + 1)
        return json.dumps([docs, result["content"], self.created[0]["evaluations"]], default=str), out.getvalue()

    def assert_absent(self, text, identifiers):
        for identifier in identifiers:
            self.assertNotIn(identifier, text)

    def test_draft_never_names_anyone_even_if_signed(self):
        sent, printed = self.run_package(draft_mode=True, signed_evaluators=NAMES)
        self.assert_absent(sent + printed, NAMES + CODES)
        self.assertIn("Evaluator 2", sent)

    def test_final_without_agreement_names_no_one_and_flags_it(self):
        sent, printed = self.run_package(draft_mode=False)
        self.assert_absent(sent + printed, NAMES + CODES)
        self.assertEqual(printed.count("CHECK:"), 2)

    def test_final_names_only_the_evaluator_who_agreed(self):
        sent, printed = self.run_package(draft_mode=False, signed_evaluators=["zelda  quimby"])
        self.assertIn(NAMES[0], sent)
        self.assert_absent(sent + printed, [NAMES[1]] + CODES)

    def test_name_or_code_inside_text_stops_before_any_pub_is_created(self):
        for text in (f"Signed, {NAMES[1].upper()}", f"My code is {CODES[1]}."):
            with self.subTest(text=text), self.assertRaises(ValueError) as caught:
                self.run_package([row(0), row(1, text)], draft_mode=False)
            self.assertEqual(self.created, [])
            self.assert_absent(str(caught.exception), NAMES + CODES)

    def test_paper_listing_gives_counts_not_names(self):
        creator = object.__new__(coda.CodaToPubPubCreator)
        creator.coda_fetcher = mock.Mock()
        creator.coda_fetcher.get_evaluations_for_paper.return_value = [row(0), row(1)]
        info = creator.get_paper_info("Invented")
        self.assert_absent(str(info), NAMES + CODES)
        self.assertEqual(info["names_on_file"], 2)


class TemplateTests(unittest.TestCase):
    def render(self, is_public):
        evaluation = {"name": NAMES[0], "affiliation": "Invented Institute", "orcid": "0000-0000-0000-0000",
                      "ratings": {"overall_assessment": 5}, "is_public": is_public}
        package = TemplateGenerator().generate_complete_package({"title": "T"}, [evaluation])
        return package["summary"] + package["evaluations"][0]

    def test_only_exact_true_shows_identity(self):
        for value in (None, False, "yes", "False", 1):
            with self.subTest(value=value):
                text = self.render(value)
                for detail in (NAMES[0], "Invented Institute", "0000-0000"):
                    self.assertNotIn(detail, text)
        self.assertIn(NAMES[0], self.render(True))
        self.assertIn("Invented Institute", self.render(True))


class DirectPackageTests(unittest.TestCase):
    def test_html_names_only_with_agreement_and_not_in_draft(self):
        creator = object.__new__(direct.EvaluationPackageCreator)
        creator.template_generator = TemplateGenerator()
        for is_public, draft, shown in ((True, False, True), (True, True, False), ("yes", False, False), (False, False, False)):
            with self.subTest(is_public=is_public, draft=draft):
                evaluation = EvaluationData(ratings={}, evaluator_name=NAMES[0], is_public=is_public)
                html = creator._generate_evaluation_html({"title": "T"}, evaluation, 1, draft)
                self.assertEqual(NAMES[0] in html, shown)

    def test_assembler_stops_if_report_names_withheld_evaluator(self):
        data = EvaluationPackageData(PaperMetadata("T", []), [EvaluationData(
            ratings={}, review_text=f"Report by {NAMES[0]}.", source_identifier="fixture", evaluator_name=NAMES[0])])
        with self.assertRaises(ValueError):
            PackageAssembler().assemble_from_data(data)
        data.evaluations[0].is_public = True
        self.assertIn(NAMES[0], PackageAssembler().assemble_from_data(data)["summary"])


class AddEvaluationTests(unittest.TestCase):
    def test_title_slug_and_description_cannot_name_withheld_evaluator(self):
        base = {"evaluator": {"name": NAMES[0], "is_public": False}}
        assert_config_respects_consent(base, "<p>Report</p>")
        for extra in ({"title": f"Evaluation by {NAMES[0]}"}, {"slug": "eval-zelda-quimby"}, {"description": NAMES[0]}):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                assert_config_respects_consent({**base, **extra}, "")
        assert_config_respects_consent(
            {"evaluator": {"name": NAMES[0], "is_public": True}, "title": NAMES[0]}, "")


if __name__ == "__main__":
    unittest.main()
