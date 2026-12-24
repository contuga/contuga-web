from django.test import TestCase

from . import constants
from .models import Page, PageSection


class PageTestCase(TestCase):
    def setUp(self):
        self.page = Page.objects.create(
            type=constants.HOME_TYPE,
            title="Welcome",
            slug="welcome",
            background="background.png",
        )

    def test_str_is_the_title(self):
        self.assertEqual(str(self.page), "Welcome")

    def test_page_sections_are_the_pages_own(self):
        section = PageSection.objects.create(
            page=self.page, image="a.png", text="First"
        )
        other_page = Page.objects.create(
            type=constants.ANALYTICS_TYPE,
            title="Other",
            slug="other",
            background="background.png",
        )
        PageSection.objects.create(page=other_page, image="b.png", text="Second")

        self.assertEqual(list(self.page.page_sections), [section])


class PageSectionTestCase(TestCase):
    def setUp(self):
        page = Page.objects.create(
            type=constants.HOME_TYPE,
            title="Welcome",
            slug="welcome",
            background="background.png",
        )
        self.section = PageSection.objects.create(
            page=page, image="a.png", text="First"
        )

    def test_str_is_the_text(self):
        self.assertEqual(str(self.section), "First")

    def test_the_image_is_on_the_right_by_default(self):
        self.assertTrue(self.section.is_image_on_right)

    def test_the_image_can_be_on_the_left(self):
        self.section.image_position = constants.LEFT

        self.assertFalse(self.section.is_image_on_right)
