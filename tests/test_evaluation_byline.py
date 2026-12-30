"""Offline tests for native PubPub contributor metadata."""

import unittest
from unittest.mock import Mock

from scripts.add_evaluation_to_package import (
    generate_evaluation_html,
    normalize_orcid,
    public_evaluator,
    set_named_byline,
)


class BylineTests(unittest.TestCase):
    def setUp(self):
        self.helper = Mock()
        self.person = dict(name="Example Person", affiliation="Example", is_public=True)
        self.accounts = {"Example Person": "account"}
        self.orcid = "0000-0002-1825-0097"
        self.row = dict(name="Example Person", isAuthor=True, affiliation="Example")

    def write(self, saved, **fields):
        self.helper.getPubByIdorSlug.side_effect = [
            dict(id="pub", attributions=[]),
            dict(id="pub", attributions=[saved]),
        ]
        set_named_byline(self.helper, "pub", dict(self.person, **fields), self.accounts)

    def test_verified_id_in_native_byline(self):
        row = dict(self.row, orcid=self.orcid)
        self.write(row, verified_orcid="https://orcid.org/" + self.orcid)
        self.helper.set_attributions_multiple.assert_called_once_with(
            pubId="pub", attributions=[row]
        )

    def test_legacy_field_and_unlinked_name(self):
        self.accounts.clear()
        row = dict(self.row, orcid=self.orcid)
        self.write(row, orcid=self.orcid)
        self.helper.set_attributions_multiple.assert_called_once_with(
            pubId="pub", attributions=[row]
        )

    def test_linked_user_without_supplied_id(self):
        row = dict(userId="account", affiliation="Example", isAuthor=True)
        self.write(row)
        self.helper.set_attributions_multiple.assert_called_once_with(
            pubId="pub", attributions=[row]
        )

    def test_silent_drop_or_wrong_person_fails(self):
        for row in [self.row, dict(self.row, name="Other", orcid=self.orcid)]:
            with self.assertRaises(RuntimeError):
                self.write(row, orcid=self.orcid)

    def test_no_duplicate_on_existing_author(self):
        self.helper.getPubByIdorSlug.return_value = dict(id="pub", attributions=[self.row])
        with self.assertRaises(RuntimeError):
            set_named_byline(self.helper, "pub", self.person, self.accounts)
        self.helper.set_attributions_multiple.assert_not_called()

    def test_only_explicit_opt_in(self):
        for consent in (None, False, "false", "true", 1):
            person = dict(self.person, is_public=consent, orcid=self.orcid)
            html = generate_evaluation_html({"evaluator": person}, "Source")
            self.assertNotIn("Example", html)
            self.assertNotIn(self.orcid, html)
            with self.assertRaises(ValueError):
                set_named_byline(self.helper, "pub", person, self.accounts)
        self.assertFalse(self.helper.mock_calls)

    def test_validation_before_import(self):
        self.assertEqual(normalize_orcid("0000-0002-1694-233x"), "0000-0002-1694-233X")
        for bad in ("invalid", "0000-0002-1825-0098", "0000-0002-1694-233X"):
            with self.assertRaises(ValueError):
                public_evaluator(dict(self.person, orcid=bad, verified_orcid=self.orcid))
