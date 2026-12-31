#!/usr/bin/env python3
"""
Create Author Response Pub

Generic script to create author response publications for The Unjournal.
Creates a draft pub, imports content, and connects to the evaluation summary.

Usage:
    python create_author_response.py --config author_response_config.json
    python create_author_response.py --config author_response_config.json --publish

Configuration JSON format:
{
    "pubpub": {
        "email": "...",
        "password": "...",
        "community_url": "https://unjournal.pubpub.org",
        "community_id": "d28e8e57-7f59-486b-9395-b548158a27d6"
    },
    "paper": {
        "title": "Paper title",
        "authors": ["Author 1", "Author 2"]
    },
    "evaluation_summary_slug": "evalsumsomething",
    "author_response": {
        "slug": "authorsresponsesomething",
        "title": "Authors' response to Unjournal evaluations of \"Paper title\"",
        "description": "Author response description",
        "content_file": "path/to/content.md"
    }
}
"""

import sys
import json
import argparse
import re
import uuid
from pathlib import Path
from typing import Dict, Optional
from dataclasses import dataclass

# Add parent directory to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from pypubpub import Pubshelper_v6

try:
    from .content_integrity import (
        ContentIntegrityError,
        ContentSource,
        assert_source_in_text,
        extract_prosemirror_text,
        make_content_source,
        write_manifest,
    )
except ImportError:
    from content_integrity import (
        ContentIntegrityError,
        ContentSource,
        assert_source_in_text,
        extract_prosemirror_text,
        make_content_source,
        write_manifest,
    )


@dataclass
class AuthorResponseConfig:
    """Configuration for creating an author response."""
    slug: str
    title: str
    description: str
    content_markdown: str
    evaluation_summary_slug: str
    paper_title: str
    paper_authors: list
    content_source: ContentSource
    manifest_path: str


class AuthorResponseCreator:
    """Creates author response publications in PubPub."""

    def __init__(
        self,
        email: str,
        password: str,
        community_url: str = "https://unjournal.pubpub.org",
        community_id: str = "d28e8e57-7f59-486b-9395-b548158a27d6"
    ):
        """Initialize creator with PubPub credentials."""
        self.pubhelper = Pubshelper_v6(
            community_url=community_url,
            community_id=community_id,
            email=email,
            password=password
        )
        self.community_url = community_url
        self.logged_in = False

    def login(self):
        """Login to PubPub."""
        if not self.logged_in:
            self.pubhelper.login()
            self.logged_in = True

    def create_author_response(
        self,
        config: AuthorResponseConfig,
        publish: bool = False
    ) -> Dict:
        """
        Create author response pub in PubPub.

        Args:
            config: Author response configuration
            publish: If True, create a release (publish). If False, keep as draft.

        Returns:
            Dict with created pub info
        """
        # Validate the full source before PubPub state changes.
        doc_content = self._markdown_to_prosemirror(config.content_markdown)
        assert_source_in_text(
            config.content_source,
            extract_prosemirror_text(doc_content),
            context="Author response pre-import verification",
        )
        self.login()

        print(f"\n{'='*60}")
        print("Creating Author Response Pub")
        print(f"{'='*60}")
        print(f"Paper: {config.paper_title}")
        print(f"Slug: {config.slug}")
        print(f"Mode: {'PUBLISH' if publish else 'DRAFT'}")

        # Step 1: Create the pub
        print("\n1. Creating pub...")
        try:
            new_pub = self.pubhelper.create_pub(
                slug=config.slug,
                title=config.title,
                description=config.description
            )
            pub_id = new_pub['id']
            actual_slug = new_pub.get('slug', config.slug)
            print(f"   Created pub: {pub_id}")
            print(f"   Slug: {actual_slug}")
        except Exception as e:
            if "already exists" in str(e).lower() or "duplicate" in str(e).lower():
                # Try alternative slug
                alt_slug = config.slug + "-2"
                print(f"   Slug exists, trying: {alt_slug}")
                new_pub = self.pubhelper.create_pub(
                    slug=alt_slug,
                    title=config.title,
                    description=config.description
                )
                pub_id = new_pub['id']
                actual_slug = new_pub.get('slug', alt_slug)
                print(f"   Created pub: {pub_id}")
            else:
                raise

        # Step 2: Import content
        print("\n2. Adding content...")
        self.pubhelper.replace_pub_text(
            pubId=pub_id,
            attributes={},
            content=doc_content,
            publishRelease=False
        )
        response = self.pubhelper.get_pub_text(pub_id)
        document = response.get('doc', response) if isinstance(response, dict) else response
        assert_source_in_text(
            config.content_source,
            extract_prosemirror_text(document),
            context="Author response post-import verification",
        )
        print("   Content added successfully!")

        # Step 3: Connect to evaluation summary
        print("\n3. Connecting to evaluation summary...")
        try:
            eval_summary = self.pubhelper.getPubByIdorSlug(config.evaluation_summary_slug)
            eval_summary_id = eval_summary.get('id')
            print(f"   Found evaluation summary: {eval_summary_id}")

            connection = self.pubhelper.connect_pub(
                srcPubId=pub_id,
                targetPubId=eval_summary_id,
                relationType="reply",
                pubIsParent=False,
                approvedByTarget=True
            )
            print("   Connected successfully!")
        except Exception as e:
            print(f"   Warning: Could not connect to evaluation summary: {e}")
            print("   You may need to connect manually in PubPub.")

        # Step 4: Set attributions (authors)
        print("\n4. Setting attributions...")
        # Note: Without specific PubPub user IDs, we cannot set attributions programmatically
        # The authors would need to be invited or have existing accounts
        print("   Note: Author attributions should be set manually in PubPub")
        print(f"   Authors: {', '.join(config.paper_authors)}")

        # Step 5: Publish if requested
        if publish:
            print("\n5. Creating release (publishing)...")
            # Note: PubPub API would need a release creation call
            # For now, we just note that it needs to be done manually
            print("   Note: Please create a release manually in PubPub to publish")

        # Summary
        print(f"\n{'='*60}")
        print("Author Response Created Successfully!")
        print(f"{'='*60}")
        print(f"\nDraft URL: {self.community_url}/pub/{actual_slug}/draft")
        print(f"Public URL (after release): {self.community_url}/pub/{actual_slug}")

        if not publish:
            print("\nThis is a DRAFT - not publicly visible.")
            print("To publish: Go to PubPub editor and create a release.")

        return {
            'pub_id': pub_id,
            'slug': actual_slug,
            'draft_url': f"{self.community_url}/pub/{actual_slug}/draft",
            'public_url': f"{self.community_url}/pub/{actual_slug}",
            'evaluation_summary_slug': config.evaluation_summary_slug,
            'content_integrity_manifest': config.manifest_path,
        }

    def _markdown_to_prosemirror(self, markdown_text: str) -> list:
        """Create a lossless ProseMirror representation of the source Markdown.

        Do not use a partial Markdown parser here. It is easy for a parser to
        drop footnote definitions, nested lists, or unfamiliar syntax. PubPub
        may style the source later, but this import path preserves every source
        line first.
        """
        content = []
        for line in markdown_text.splitlines():
            if line.strip():
                content.append(self._create_verbatim_paragraph(line))
        if not content:
            raise ContentIntegrityError("Author response source is empty")
        return content

    def _create_verbatim_paragraph(self, text: str) -> dict:
        """Create a paragraph without interpreting Markdown punctuation."""
        return {
            "type": "paragraph",
            "attrs": {
                "id": self._generate_id(),
                "class": None,
                "textAlign": None,
                "rtl": None,
                "suggestionId": None,
                "suggestionTimestamp": None,
                "suggestionUserId": None,
                "suggestionDiscussionId": None,
                "suggestionKind": None,
                "suggestionOriginalAttrs": None,
            },
            "content": [{"type": "text", "text": text}],
        }

    def _extract_footnote_definitions(self, markdown_text: str) -> dict:
        """Extract footnote definitions from markdown."""
        footnote_defs = {}
        for match in re.finditer(r'^\[\^(\d+)\]:\s*(.+?)(?=\n\[\^|\n---|\Z)', markdown_text, re.MULTILINE | re.DOTALL):
            num = match.group(1)
            text = match.group(2).strip()
            # Convert markdown formatting to HTML for footnote content
            text = re.sub(r'\*\*(.+?)\*\*', r'<strong>\1</strong>', text)
            text = re.sub(r'\*(.+?)\*', r'<em>\1</em>', text)
            # Convert URLs to links
            text = re.sub(r'(https?://[^\s<>]+)', r'<a href="\1">\1</a>', text)
            footnote_defs[num] = text
        return footnote_defs

    def _generate_id(self) -> str:
        """Generate a PubPub-style ID."""
        return 'n' + uuid.uuid4().hex[:11]

    def _create_footnote_node(self, content_html: str) -> dict:
        """Create a native PubPub footnote node."""
        return {
            "type": "footnote",
            "attrs": {
                "id": self._generate_id(),
                "href": None,
                "value": f'<p id="{self._generate_id()}" data-reactroot="">{content_html}</p>',
                "structuredValue": "",
                "suggestionId": None,
                "suggestionTimestamp": None,
                "suggestionUserId": None,
                "suggestionDiscussionId": None,
                "suggestionKind": None,
                "suggestionOriginalAttrs": None
            }
        }

    def _parse_inline_with_footnotes(self, text: str, footnote_defs: dict) -> list:
        """Parse text with inline formatting AND footnotes."""
        content = []

        # Split on footnote references
        parts = re.split(r'(\[\^\d+\])', text)

        for part in parts:
            if not part:
                continue

            # Check if this is a footnote reference
            fn_match = re.match(r'\[\^(\d+)\]', part)
            if fn_match:
                num = fn_match.group(1)
                if num in footnote_defs:
                    content.append(self._create_footnote_node(footnote_defs[num]))
            else:
                # Regular text - handle bold/italic
                if part.strip():
                    subparts = re.split(r'(\*\*[^*]+\*\*|\*[^*]+\*)', part)
                    for subpart in subparts:
                        if not subpart:
                            continue
                        if subpart.startswith('**') and subpart.endswith('**'):
                            content.append({
                                "type": "text",
                                "marks": [{"type": "strong"}],
                                "text": subpart[2:-2]
                            })
                        elif subpart.startswith('*') and subpart.endswith('*'):
                            content.append({
                                "type": "text",
                                "marks": [{"type": "em"}],
                                "text": subpart[1:-1]
                            })
                        elif subpart:
                            content.append({"type": "text", "text": subpart})

        return content if content else [{"type": "text", "text": ""}]

    def _create_paragraph(self, text: str, footnote_defs: dict = None) -> dict:
        """Create a paragraph node with proper footnotes."""
        if footnote_defs is None:
            footnote_defs = {}
        return {
            "type": "paragraph",
            "attrs": {
                "id": self._generate_id(),
                "class": None,
                "textAlign": None,
                "rtl": None,
                "suggestionId": None,
                "suggestionTimestamp": None,
                "suggestionUserId": None,
                "suggestionDiscussionId": None,
                "suggestionKind": None,
                "suggestionOriginalAttrs": None
            },
            "content": self._parse_inline_with_footnotes(text, footnote_defs)
        }

    def _create_heading(self, text: str, level: int, footnote_defs: dict = None) -> dict:
        """Create a heading node."""
        if footnote_defs is None:
            footnote_defs = {}
        return {
            "type": "heading",
            "attrs": {
                "level": level,
                "fixedId": "",
                "id": self._generate_id(),
                "textAlign": None,
                "rtl": None,
                "suggestionId": None,
                "suggestionTimestamp": None,
                "suggestionUserId": None,
                "suggestionDiscussionId": None,
                "suggestionKind": None,
                "suggestionOriginalAttrs": None
            },
            "content": self._parse_inline_with_footnotes(text, footnote_defs)
        }

    def _convert_markdown_content(self, markdown_text: str, footnote_defs: dict) -> list:
        """Convert markdown content to ProseMirror with footnotes."""
        doc_content = []
        lines = markdown_text.strip().split('\n')
        i = 0

        while i < len(lines):
            line = lines[i]

            if not line.strip():
                i += 1
                continue

            # Headings
            if line.startswith('### '):
                doc_content.append(self._create_heading(line[4:].strip(), 3, footnote_defs))
            elif line.startswith('## '):
                doc_content.append(self._create_heading(line[3:].strip(), 2, footnote_defs))
            elif line.startswith('# '):
                doc_content.append(self._create_heading(line[2:].strip(), 1, footnote_defs))

            # Horizontal rule
            elif line.strip() == '---':
                doc_content.append({"type": "horizontal_rule"})

            # Block quote
            elif line.startswith('> '):
                quote_lines = [line[2:]]
                i += 1
                while i < len(lines) and lines[i].startswith('> '):
                    quote_lines.append(lines[i][2:])
                    i += 1
                doc_content.append({
                    "type": "blockquote",
                    "content": [self._create_paragraph(' '.join(quote_lines), footnote_defs)]
                })
                continue

            # Unordered list
            elif line.startswith('- '):
                list_items = []
                while i < len(lines) and lines[i].startswith('- '):
                    item_text = lines[i][2:].strip()
                    list_items.append({
                        "type": "list_item",
                        "content": [self._create_paragraph(item_text, footnote_defs)]
                    })
                    i += 1
                doc_content.append({
                    "type": "bullet_list",
                    "content": list_items
                })
                continue

            # Ordered list
            elif line and line[0].isdigit() and '. ' in line[:4]:
                list_items = []
                while i < len(lines) and lines[i] and lines[i][0].isdigit() and '. ' in lines[i][:4]:
                    dot_pos = lines[i].find('. ')
                    item_text = lines[i][dot_pos + 2:].strip()
                    list_items.append({
                        "type": "list_item",
                        "content": [self._create_paragraph(item_text, footnote_defs)]
                    })
                    i += 1
                doc_content.append({
                    "type": "ordered_list",
                    "attrs": {"order": 1},
                    "content": list_items
                })
                continue

            # Regular paragraph - collect consecutive lines
            else:
                para_lines = [line.strip()]
                i += 1
                while i < len(lines):
                    next_line = lines[i]
                    if not next_line.strip():
                        break
                    if next_line.startswith(('#', '-', '>', '---')):
                        break
                    if next_line[0].isdigit() and '. ' in next_line[:4]:
                        break
                    para_lines.append(next_line.strip())
                    i += 1
                doc_content.append(self._create_paragraph(' '.join(para_lines), footnote_defs))
                continue

            i += 1

        return doc_content


def load_config(config_path: str) -> Dict:
    """Load configuration from JSON file."""
    with open(config_path, 'r') as f:
        return json.load(f)


def main():
    """CLI entry point."""
    parser = argparse.ArgumentParser(
        description='Create author response pub in PubPub',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__
    )
    parser.add_argument(
        '--config', '-c',
        required=True,
        help='Path to JSON configuration file'
    )
    parser.add_argument(
        '--publish', '-p',
        action='store_true',
        help='Create release (publish) after creating draft'
    )

    args = parser.parse_args()

    # Load configuration
    config = load_config(args.config)

    # Load a file-backed author response. Inline content is deliberately not
    # accepted because it has no independently reviewable source provenance.
    ar_config = config['author_response']
    if ar_config.get('content_text'):
        raise ContentIntegrityError(
            "Inline content_text is not permitted. Set content_file to the authors' "
            "reviewed response source."
        )
    if 'content_file' not in ar_config:
        raise ContentIntegrityError("Configuration must include author_response.content_file")

    content_path = Path(ar_config['content_file'])
    if not content_path.is_absolute():
        content_path = Path(args.config).parent / content_path
    if not content_path.is_file():
        raise ContentIntegrityError(f"Author response source file does not exist: {content_path}")

    source_bytes = content_path.read_bytes()
    try:
        content_markdown = source_bytes.decode('utf-8')
    except UnicodeDecodeError as error:
        raise ContentIntegrityError(
            f"Author response source must be UTF-8 text or Markdown: {content_path}"
        ) from error
    content_source = make_content_source(
        content_markdown,
        identifier=str(content_path),
        source_path=content_path,
        source_bytes=source_bytes,
    )
    manifest_dir = Path(config.get('content_integrity_output_dir', Path(args.config).parent))
    manifest_path = write_manifest(
        manifest_dir,
        [content_source],
        package_title=config['paper']['title'],
    )

    # Build response config
    response_config = AuthorResponseConfig(
        slug=ar_config['slug'],
        title=ar_config['title'],
        description=ar_config.get('description', ''),
        content_markdown=content_markdown,
        evaluation_summary_slug=config['evaluation_summary_slug'],
        paper_title=config['paper']['title'],
        paper_authors=config['paper'].get('authors', []),
        content_source=content_source,
        manifest_path=str(manifest_path),
    )

    # Create the author response
    creator = AuthorResponseCreator(
        email=config['pubpub']['email'],
        password=config['pubpub']['password'],
        community_url=config['pubpub'].get('community_url', 'https://unjournal.pubpub.org'),
        community_id=config['pubpub'].get('community_id', 'd28e8e57-7f59-486b-9395-b548158a27d6')
    )

    result = creator.create_author_response(response_config, publish=args.publish)

    print(f"\n✓ Author response created: {result['slug']}")
    return result


if __name__ == '__main__':
    main()
