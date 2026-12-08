import re

from django.contrib.staticfiles import finders
from django.test import SimpleTestCase


class FormCheckContrastTest(SimpleTestCase):
    """An unticked box, radio button or switch needs an outline people can see."""

    def setUp(self):
        with open(finders.find('css/app.css'), encoding='utf-8') as handle:
            self.css = re.sub(r'\s+', ' ', handle.read())

    def test_unticked_controls_use_the_secondary_text_colour_for_their_outline(self):
        self.assertIn(
            '.form-check-input:where(:not(:checked)) '
            '{ border-color: var(--bs-secondary-color); }',
            self.css,
        )

    def test_the_rule_does_not_outrank_bootstraps_focus_and_validation_colours(self):
        # :where() adds no specificity. A bare :not() here would beat
        # .form-check-input:focus and .form-check-input.is-invalid.
        self.assertNotIn('.form-check-input:not(', self.css)
