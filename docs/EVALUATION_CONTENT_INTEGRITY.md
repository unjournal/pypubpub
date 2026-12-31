# Evaluation Content Integrity

Evaluation packages must preserve evaluator and author-response writing verbatim. Automation may add structural material such as titles, links, ratings tables, and clearly labelled evaluation-manager discussion. It must not shorten, paraphrase, combine, or otherwise rewrite evaluator or author text.

An automated evaluation-summary excerpt is permitted only when it is an exact excerpt of that evaluator's declared full report. Newly written prose belongs in an explicitly labelled evaluation-manager discussion, not under an evaluator's name.

## Guardrails

The supported publication paths are:

- `scripts/pubpub_automation/create_package_from_data.py` for a new package.
- `scripts/add_evaluation_to_package.py` for an evaluation added to an existing package.
- `scripts/pubpub_automation/create_author_response.py` for an author response.

The legacy `scripts/import_bray_content*.py` files are deliberately disabled. They contain hard-coded historical content and must not be used to update any pub.

All three paths now:

1. Require a declared source before creating a pub. Evaluation and response CLI workflows require a UTF-8 text/Markdown source file. Coda data may be used only when it is explicitly labelled as the `written_evaluation` source field.
2. Record the source path, byte hash, rendered-text hash, character count, and word count in `content_integrity_manifest.json`. The manifest deliberately does not contain the source text.
3. Verify that the generated import document contains the complete source text before uploading.
4. Read PubPub's stored ProseMirror document after import and verify it still contains the complete source text.

If any check fails, treat the pub as an unreleased draft, inspect the source/importer mismatch, and do not publish it. Do not repair a mismatch by pasting an abbreviated replacement into a Python string or configuration file.

## New Packages

Each evaluation needs a `review` file in the configuration. `--output-dir` is required so the run has a durable manifest.

```json
{
  "evaluations": [
    {
      "review": "/absolute/path/to/evaluator-report.md",
      "ratings": {"overall_assessment": {"lower": 60, "mid": 75, "upper": 90}},
      "is_public": false
    }
  ]
}
```

```bash
python scripts/pubpub_automation/create_package_from_data.py --config package.json --draft --output-dir /private/path/to/package-artifacts
```

Markdown and text are passed through without textual rewriting. LaTeX is converted by the deterministic local converter and the manifest records both the original file hash and the converted text hash. Word source files are intentionally unsupported until there is a converter with an equivalent fidelity check.

`EvaluationData(review_text=...)` is accepted only for an external system such as Coda when `source_identifier` explicitly names the original field. Local source files are preferred.

## Add One Evaluation

The configuration must use `evaluation_text_file`; inline `evaluation_text` is rejected. Set `content_integrity_output_dir` to keep the manifest outside the repository when appropriate.

```json
{
  "target_package_slug": "evalsumexample",
  "evaluation_text_file": "/absolute/path/to/evaluator-report.md",
  "content_integrity_output_dir": "/private/path/to/package-artifacts"
}
```

The report is escaped into paragraphs rather than passed through a partial Markdown parser. This conservative choice prevents malformed lists, links, or nested markup from disappearing. It may leave Markdown punctuation visible; formatting can be improved only after the post-import source check remains green.

`summary` and `claims_assessment` configuration fields are intentionally not added to the individual-evaluation pub. The tool posts the full declared report and ratings only.

## Author Responses

Author-response configurations must use `author_response.content_file`; inline `content_text` is rejected. Source lines are stored losslessly in the ProseMirror document and checked both before and after the PubPub write. The same manifest setting applies at the top level:

```json
{
  "content_integrity_output_dir": "/private/path/to/package-artifacts",
  "author_response": {"content_file": "response.md"}
}
```

## Review Before Release

Check the manifest beside the generated package artifacts and confirm that its source hashes correspond to the intended files. A successful source-preservation check does not replace normal editorial review: confirm consent, anonymity, public/private form fields, ratings, and links separately.

## Tests

Run the offline integrity tests without credentials or network access:

```bash
python -m unittest tests.test_content_integrity
```

The test suite covers detection of a shortened report, file-source enforcement, manifest redaction, and evaluator/author-response source preservation.
