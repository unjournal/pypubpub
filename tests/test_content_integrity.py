"""Unit tests for source-preserving evaluation and response imports."""

import sys
from pathlib import Path
import tempfile
import unittest


AUTOMATION_DIR = Path(__file__).resolve().parents[1] / "scripts" / "pubpub_automation"
if str(AUTOMATION_DIR) not in sys.path:
    sys.path.insert(0, str(AUTOMATION_DIR))

from content_integrity import (
    ContentIntegrityError,
    assert_source_in_html,
    assert_source_in_text,
    extract_prosemirror_text,
    make_content_source,
    render_source_text_as_html,
    write_manifest,
)
from package_assembler import EvaluationData, EvaluationPackageData, PackageAssembler, PaperMetadata
from create_author_response import AuthorResponseCreator
from scripts.add_evaluation_to_package import load_evaluation_source


SOURCE_TEXT = """# Evaluation report

## Diagnostic suggestions

1. Check experimental compliance before interpreting price variation.
2. Test promotional salience and stockout dynamics.

The complete report must retain this concluding paragraph exactly.
"""


class ContentIntegrityTests(unittest.TestCase):
    def test_source_text_survives_html_rendering(self) -> None:
        source = make_content_source(SOURCE_TEXT, identifier="fixture.md")
        html = "<h2>Detailed review</h2>" + render_source_text_as_html(SOURCE_TEXT)

        assert_source_in_html(source, html, context="fixture pre-import")

    def test_abbreviated_text_is_rejected(self) -> None:
        source = make_content_source(SOURCE_TEXT, identifier="fixture.md")
        abbreviated = "Diagnostic suggestions: check compliance and stockouts."

        with self.assertRaisesRegex(ContentIntegrityError, "does not contain the complete declared source"):
            assert_source_in_text(source, abbreviated, context="fixture post-import")

    def test_package_assembler_requires_declared_source(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source_path = Path(directory) / "evaluation.md"
            source_path.write_text(SOURCE_TEXT, encoding="utf-8")
            assembler = PackageAssembler()

            prepared, sources = assembler.prepare_evaluations([
                EvaluationData(
                    ratings={},
                    review_source_path=source_path,
                    review_source_type="markdown",
                )
            ])

            self.assertEqual(prepared[0].review_text, SOURCE_TEXT)
            self.assertEqual(sources[0].source_path, str(source_path))

            with self.assertRaisesRegex(ContentIntegrityError, "not an exact excerpt"):
                assembler.prepare_evaluations([
                    EvaluationData(
                        ratings={},
                        review_source_path=source_path,
                        review_source_type="markdown",
                        summary="A newly written summary.",
                    )
                ])

            with self.assertRaisesRegex(ContentIntegrityError, "undeclared pasted summary"):
                assembler.prepare_evaluations([
                    EvaluationData(ratings={}, review_text="Shortened review")
                ])

    def test_assembled_package_retains_the_declared_report(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source_path = Path(directory) / "evaluation.md"
            source_path.write_text(SOURCE_TEXT, encoding="utf-8")
            package = PackageAssembler().assemble_from_data(
                EvaluationPackageData(
                    paper=PaperMetadata(title="Test paper", authors=["Test author"]),
                    evaluations=[
                        EvaluationData(
                            ratings={"overall_assessment": 80},
                            review_source_path=source_path,
                            review_source_type="markdown",
                            summary="The complete report must retain this concluding paragraph exactly.",
                        )
                    ],
                )
            )

            self.assertIn(SOURCE_TEXT, package["evaluations"][0])
            self.assertEqual(len(package["content_sources"]), 1)

    def test_author_response_converter_preserves_all_source_lines(self) -> None:
        creator = object.__new__(AuthorResponseCreator)
        source = make_content_source(SOURCE_TEXT, identifier="author-response.md")

        document = creator._markdown_to_prosemirror(SOURCE_TEXT)
        assert_source_in_text(
            source,
            extract_prosemirror_text(document),
            context="author response fixture",
        )

    def test_inline_evaluation_config_is_rejected(self) -> None:
        with self.assertRaisesRegex(ContentIntegrityError, "Inline evaluation_text"):
            load_evaluation_source({"evaluation_text": "A shortened version"})

    def test_manifest_records_hashes_not_source_text(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = make_content_source(SOURCE_TEXT, identifier="fixture.md")
            manifest_path = write_manifest(Path(directory), [source], package_title="Test paper")
            manifest = manifest_path.read_text(encoding="utf-8")

            self.assertIn(source.source_sha256, manifest)
            self.assertNotIn(SOURCE_TEXT, manifest)
