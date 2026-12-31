#!/usr/bin/env python3
"""
Add an evaluation to an existing evaluation package on PubPub.

This is a GENERAL-PURPOSE script that reads configuration from a JSON file.

Usage:
    python add_evaluation_to_package.py --config path/to/evaluation_config.json

The config file should contain:
- evaluator.is_public must be JSON true for a named byline. Supply name,
  affiliation and an identity-checked verified_orcid (legacy key: orcid).
  For a new named contributor with an iD, use PubPub's name-based attribution.
  PubPub does not accept userId and orcid together.
- ratings data
- evaluation_text_file pointing to the reviewed UTF-8 source
- target package slug
"""

from __future__ import annotations

import re
import sys
import os
import json
import argparse
import tempfile
from pathlib import Path
from datetime import datetime

# Add parent directory to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent))

try:
    from pubpub_automation.evaluator_consent import assert_not_revealed, may_be_named
    from pubpub_automation.content_integrity import (
        ContentIntegrityError,
        ContentSource,
        assert_source_in_html,
        assert_source_in_text,
        extract_prosemirror_text,
        make_content_source,
        render_source_text_as_html,
        write_manifest,
    )
except ImportError:
    # Support direct execution as ``python scripts/add_evaluation_to_package.py``.
    sys.path.insert(0, str(Path(__file__).parent / "pubpub_automation"))
    from evaluator_consent import assert_not_revealed, may_be_named
    from content_integrity import (
        ContentIntegrityError,
        ContentSource,
        assert_source_in_html,
        assert_source_in_text,
        extract_prosemirror_text,
        make_content_source,
        render_source_text_as_html,
        write_manifest,
    )

def load_config(config_path: str) -> dict:
    """Load evaluation configuration from JSON file."""
    with open(config_path, 'r', encoding='utf-8') as f:
        return json.load(f)


def load_evaluation_source(config: dict) -> ContentSource:
    """Load a file-backed evaluator report and record its provenance.

    Inline ``evaluation_text`` is intentionally rejected. It is too easy to
    confuse a manually pasted abstract or model-produced summary with the
    evaluator's report. Use a reviewed source file instead.
    """
    if config.get('evaluation_text'):
        raise ContentIntegrityError(
            "Inline evaluation_text is not permitted. Set evaluation_text_file to "
            "the evaluator's reviewed source file."
        )

    source_path_value = config.get('evaluation_text_file')
    if not source_path_value:
        raise ContentIntegrityError("evaluation_text_file is required for a public evaluation import")

    source_path = Path(source_path_value)
    if not source_path.is_file():
        raise ContentIntegrityError(f"Evaluation source file does not exist: {source_path}")

    source_bytes = source_path.read_bytes()
    try:
        source_text = source_bytes.decode('utf-8')
    except UnicodeDecodeError as error:
        raise ContentIntegrityError(
            f"Evaluation source must be UTF-8 text or Markdown: {source_path}"
        ) from error

    return make_content_source(
        source_text,
        identifier=str(source_path),
        source_path=source_path,
        source_bytes=source_bytes,
    )


def generate_ratings_table_html(ratings: dict) -> str:
    """Generate HTML table for ratings."""
    RATING_CATEGORIES = [
        ('overall_assessment', 'Overall assessment'),
        ('claims_evidence', 'Claims, strength, characterization of evidence'),
        ('advancing_knowledge', 'Advancing knowledge and practice'),
        ('methods', 'Methods: Justification, reasonableness, validity, robustness'),
        ('logic_communication', 'Logic & communication'),
        ('open_collaborative', 'Open, collaborative, replicable'),
        ('real_world_relevance', 'Real-world relevance'),
        ('relevance_to_global_priorities', 'Relevance to global priorities'),
    ]

    rows = ['<table>', '  <tr>']
    rows.append('    <th><strong>Category</strong></th>')
    rows.append('    <th><strong>Rating (0-100)</strong></th>')
    rows.append('    <th><strong>90% CI</strong></th>')
    rows.append('  </tr>')

    for key, label in RATING_CATEGORIES:
        if key in ratings:
            r = ratings[key]
            if isinstance(r, dict):
                mid = r.get('mid', '')
                lower = r.get('lower', '')
                upper = r.get('upper', '')
                ci = f"({lower}, {upper})" if lower and upper else ''
            else:
                mid = r
                ci = ''

            rows.append('  <tr>')
            rows.append(f'    <td><strong>{label}</strong></td>')
            rows.append(f'    <td>{mid}</td>')
            rows.append(f'    <td>{ci}</td>')
            rows.append('  </tr>')

    rows.append('</table>')
    return '\n'.join(rows)


def markdown_to_html(text: str) -> str:
    """Render source Markdown without dropping or rewriting any source text.

    The importer receives escaped source text with explicit line breaks. This
    is intentionally conservative: preserving every evaluator-authored token
    is more important than applying a partial Markdown renderer that can lose
    malformed lists, links, or nested formatting.
    """
    return render_source_text_as_html(text)


def normalize_orcid(value):
    """Accept an iD or registry URL and check the ISO 7064 check digit."""
    if not value:
        return ""
    match = re.fullmatch(
        r"(?:https?://orcid\.org/)?([0-9]{4}-[0-9]{4}-[0-9]{4}-[0-9]{3}[0-9X])/?",
        value.strip(), re.IGNORECASE,
    )
    if not match:
        raise ValueError("Invalid ORCID format")
    identifier = match[1].upper()
    total = 0
    for digit in identifier.replace("-", "")[:-1]:
        total = (total + int(digit)) * 2
    if identifier[-1] != "0123456789X"[(12 - total % 11) % 11]:
        raise ValueError("Invalid ORCID check digit")
    return identifier


def public_evaluator(evaluator):
    """Use the same opt-in for generated HTML, slug, title and attribution."""
    name = (evaluator.get("name") or "").strip()
    if not may_be_named(name, evaluator.get("is_public")):
        return {}
    verified = normalize_orcid(evaluator.get("verified_orcid"))
    supplied = normalize_orcid(evaluator.get("orcid"))
    if verified and supplied and verified != supplied:
        raise ValueError("Conflicting ORCIDs")
    return dict(evaluator, name=name, orcid=verified or supplied)


def set_named_byline(helper, pub_id, evaluator, known_authors):
    """Create a byline on the new evaluation only, then verify the stored row."""
    public = public_evaluator(evaluator)
    if not public:
        raise ValueError("Named attribution requires explicit consent")
    name, orcid = public["name"], public["orcid"]
    user_id = known_authors.get(name)

    def read_rows():
        pub = helper.getPubByIdorSlug(pub_id)
        if pub.get("id") != pub_id or not isinstance(pub.get("attributions"), list):
            raise RuntimeError("Could not verify the draft's contributors")
        return pub["attributions"]

    # Never replace a linked account or append a second byline on a retry.
    if any(row.get("isAuthor") for row in read_rows()):
        raise RuntimeError("Draft already has an author. Review contributors in place.")
    if orcid:
        identity = {"name": name, "orcid": orcid}
    else:
        print("ORCID unavailable. Check contributor metadata before release.")
        identity = {"userId": user_id} if user_id else {"name": name}
    author = dict(identity, isAuthor=True, affiliation=public.get("affiliation") or "")
    helper.set_attributions_multiple(pubId=pub_id, attributions=[author])
    rows = [row for row in read_rows() if row.get("isAuthor")]
    key = "name" if "name" in identity else "userId"
    if len(rows) != 1 or rows[0].get(key) != identity[key]:
        raise RuntimeError("Could not verify the saved byline. Inspect the existing draft.")
    if orcid and normalize_orcid(rows[0].get("orcid")) != orcid:
        raise RuntimeError("Saved ORCID missing or different. Inspect the existing draft.")


def generate_evaluation_html(config: dict, eval_text: str) -> str:
    """Generate full evaluation HTML for import."""
    evaluator = public_evaluator(config.get('evaluator', {}))
    name = evaluator.get('name', 'Anonymous')
    affiliation = evaluator.get('affiliation', '')
    orcid = evaluator.get('orcid', '')

    ratings = config.get('ratings', {})
    paper_title = config.get('paper_title', 'Untitled Paper')

    # Convert evaluation text to HTML
    text_html = markdown_to_html(eval_text) if eval_text else ''

    html = f'''<!DOCTYPE html>
<html>
<head><meta charset="UTF-8"><title>Evaluation by {name}</title></head>
<body>

<h1>Evaluation of "{paper_title}"</h1>

<p><strong>Evaluator:</strong> {name}</p>
'''

    if affiliation:
        html += f'<p><strong>Affiliation:</strong> {affiliation}</p>\n'
    if orcid:
        html += f'<p><strong>ORCID:</strong> <a href="https://orcid.org/{orcid}">{orcid}</a></p>\n'

    if ratings:
        html += f'''
<h2>Ratings</h2>
{generate_ratings_table_html(ratings)}
'''

    if text_html:
        html += f'''
<h2>Detailed Review</h2>
{text_html}
'''

    html += '''
</body>
</html>
'''
    return html


def assert_config_respects_consent(config: dict, eval_html: str) -> None:
    """Stop if the text, title, slug or description names a withheld evaluator."""
    if public_evaluator(config.get('evaluator', {})):
        return
    assert_not_revealed(
        config.get('evaluator_number', 1),
        [config.get('evaluator', {}).get('name')],
        [eval_html, config.get('title'), config.get('slug'), config.get('description')],
    )


def verify_imported_source(pubhelper: Pubshelper_v6, pub_id: str, source: ContentSource) -> None:
    """Check the PubPub document after import, before the pub is released."""
    response = pubhelper.get_pub_text(pub_id)
    document = response.get('doc', response) if isinstance(response, dict) else response
    assert_source_in_text(
        source,
        extract_prosemirror_text(document),
        context="Post-import PubPub verification",
    )


def main():
    """Main function to add evaluation to existing package."""
    parser = argparse.ArgumentParser(
        description='Add an evaluation to an existing PubPub evaluation package'
    )
    parser.add_argument(
        '--config', '-c',
        required=True,
        help='Path to JSON configuration file'
    )
    parser.add_argument(
        '--dry-run',
        action='store_true',
        help='Print what would be done without making changes'
    )

    args = parser.parse_args()

    # Load configuration
    print(f"Loading config from: {args.config}")
    config = load_config(args.config)

    # Get credentials
    email = os.environ.get('UNJOURNAL_EMAIL') or config.get('email')
    password = os.environ.get('UNJOURNAL_PASSWORD') or os.environ.get('PASSWORD') or config.get('password')

    if not email or not password:
        print("ERROR: Please set UNJOURNAL_EMAIL and UNJOURNAL_PASSWORD")
        sys.exit(1)

    community_url = config.get('community_url', "https://unjournal.pubpub.org")
    community_id = config.get('community_id', "d28e8e57-7f59-486b-9395-b548158a27d6")

    # Extract info from config
    evaluator = public_evaluator(config.get('evaluator', {}))
    evaluator_name = evaluator.get('name', 'Anonymous')
    paper_title = config.get('paper_title', 'Untitled Paper')
    target_slug = config.get('target_package_slug')

    if not target_slug:
        print("ERROR: 'target_package_slug' is required in config")
        sys.exit(1)

    print("="*80)
    print("ADDING EVALUATION TO EXISTING PACKAGE")
    print("="*80)
    print(f"\nPaper: {paper_title}")
    print(f"Evaluator: {evaluator_name}")
    print(f"Target package: {target_slug}")
    if config.get('summary') or config.get('claims_assessment'):
        print(
            "Note: summary and claims_assessment are not added to the individual "
            "evaluation pub. Publish only the full declared source plus ratings."
        )

    # Finish source validation before logging in or creating an irreversible pub shell.
    source = load_evaluation_source(config)
    eval_text = source.rendered_text
    eval_html = generate_evaluation_html(config, eval_text)
    assert_source_in_html(source, eval_html, context="Pre-import evaluation verification")
    assert_config_respects_consent(config, eval_html)

    manifest_dir = Path(config.get('content_integrity_output_dir', Path(args.config).parent))
    manifest_path = write_manifest(
        manifest_dir,
        [source],
        package_title=paper_title,
    )
    print(f"Content-integrity manifest: {manifest_path}")

    if args.dry_run:
        print("\n*** DRY RUN - No changes will be made ***")

    from pypubpub import Pubshelper_v6
    from pypubpub.utils import generate_slug
    from pypubpub.utility.people import authors as known_authors

    # Initialize and login
    print("\nInitializing PubPub connection...")
    pubhelper = Pubshelper_v6(
        community_url=community_url,
        community_id=community_id,
        email=email,
        password=password
    )

    print("Logging in...")
    pubhelper.login()
    print("✓ Logged in successfully")

    # Step 1: Get the existing evaluation summary pub
    print("\n" + "-"*40)
    print("Step 1: Getting existing evaluation summary...")
    print("-"*40)

    summary_pub = pubhelper.getPubByIdorSlug(target_slug)
    if not summary_pub:
        print(f"ERROR: Could not find pub with slug '{target_slug}'")
        sys.exit(1)

    summary_pub_id = summary_pub['id']
    print(f"✓ Found summary pub: {summary_pub['title']}")
    print(f"  ID: {summary_pub_id}")
    print(f"  Slug: {summary_pub['slug']}")

    if args.dry_run:
        print("\n*** DRY RUN - Would create evaluation pub and connect ***")
        pubhelper.logout()
        return 0

    # Step 2: Create new evaluation pub
    print("\n" + "-"*40)
    print("Step 2: Creating new evaluation pub...")
    print("-"*40)

    # Generate slug
    slug_base = config.get('slug') or generate_slug(f"eval-{paper_title[:30]}-{evaluator_name}")
    eval_slug = f"{slug_base}-{datetime.now().strftime('%Y%m')}"

    # Title
    eval_title = config.get('title') or f"Evaluation of '{paper_title}' by {evaluator_name}"

    # Description (max 280 chars)
    short_desc = config.get('description') or f"Evaluation by {evaluator_name}"
    short_desc = short_desc[:280]

    print(f"  Title: {eval_title}")
    print(f"  Slug: {eval_slug}")

    # Create the pub
    new_eval_pub = pubhelper.create_pub(
        slug=eval_slug,
        title=eval_title,
        description=short_desc
    )

    new_eval_pub_id = new_eval_pub['id']
    print(f"✓ Created evaluation pub: {new_eval_pub_id}")

    # Step 3: Import evaluation content
    print("\n" + "-"*40)
    print("Step 3: Importing evaluation content...")
    print("-"*40)

    # Save to temp file and upload
    with tempfile.NamedTemporaryFile(mode='w', suffix='.html', delete=False, encoding='utf-8') as f:
        f.write(eval_html)
        temp_html_path = f.name

    try:
        print(f"  Uploading HTML file...")
        file_url = pubhelper.upload_file(temp_html_path)
        file_size = os.path.getsize(temp_html_path)

        print(f"  Importing to pub...")
        pubhelper.import_to_pub(new_eval_pub_id, file_url, 'evaluation.html', file_size)
        verify_imported_source(pubhelper, new_eval_pub_id, source)
        print(f"✓ Content imported successfully")
    finally:
        os.unlink(temp_html_path)

    # Step 4: Set author attribution
    print("\n" + "-"*40)
    print("Step 4: Setting author attribution...")
    print("-"*40)

    evaluator_number = config.get("evaluator_number", 1)
    if evaluator:
        set_named_byline(pubhelper, new_eval_pub_id, evaluator, known_authors)
        print("Verified saved author attribution")
    else:
        # Anonymous evaluator - use generic Evaluator N
        print(f"  Anonymous evaluator - using Evaluator {evaluator_number}")
        generic_id = known_authors.get(f"Evaluator {evaluator_number}")

        if generic_id:
            try:
                pubhelper.set_attribution(
                    pubId=new_eval_pub_id,
                    userId=generic_id,
                    isAuthor=True
                )
                print(f"✓ Set Evaluator {evaluator_number} as author")
            except Exception as e:
                print(f"⚠ Warning: Could not set attribution: {e}")
        else:
            print(f"⚠ No user ID for Evaluator {evaluator_number}")
            print("  Check generic accounts in pypubpub/utility/people.py")

    # Step 5: Connect evaluation to summary
    print("\n" + "-"*40)
    print("Step 5: Connecting evaluation to summary...")
    print("-"*40)

    connection = pubhelper.connect_pub(
        srcPubId=new_eval_pub_id,
        targetPubId=summary_pub_id,
        relationType="supplement",
        pubIsParent=False,
        approvedByTarget=True
    )
    print(f"✓ Connected evaluation to summary")
    print(f"  Edge ID: {connection.get('id', 'unknown')}")

    # Summary
    print("\n" + "="*80)
    print("COMPLETE!")
    print("="*80)

    eval_url = f"{community_url}/pub/{eval_slug}"
    print(f"\n✓ New evaluation pub created:")
    print(f"  URL: {eval_url}")
    print(f"  ID: {new_eval_pub_id}")

    print(f"\n✓ Connected to evaluation summary:")
    print(f"  URL: {community_url}/pub/{target_slug}")

    print("\n" + "-"*40)
    print("NEXT STEPS (Manual):")
    print("-"*40)
    print("1. Review the new evaluation pub and verify content")
    print("2. Review the saved byline and ORCID or confirm anonymity")
    print("3. Update the evaluation summary to include:")
    print("   - Link to new evaluation in the 'Evaluations' section")
    print("   - Evaluator's ratings in the comparison tables")
    print("   - Summary in the 'Evaluation Summaries' section")
    print("4. Add ratings to Coda/external databases")

    # Print ratings for manual entry
    ratings = config.get('ratings', {})
    if ratings:
        print("\n" + "-"*40)
        print("RATINGS FOR SUMMARY UPDATE:")
        print("-"*40)
        for key, val in ratings.items():
            if isinstance(val, dict):
                print(f"  {key}: {val.get('mid', '')} (CI: {val.get('lower', '')}-{val.get('upper', '')})")
            else:
                print(f"  {key}: {val}")

    # Logout
    print("\nLogging out...")
    pubhelper.logout()
    print("✓ Done")

    return 0


if __name__ == '__main__':
    sys.exit(main())
