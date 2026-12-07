from django.test import SimpleTestCase
from django.urls import reverse
from drf_spectacular.drainage import GENERATOR_STATS
from drf_spectacular.generators import SchemaGenerator


class APISchemaTestCase(SimpleTestCase):
    def setUp(self):
        GENERATOR_STATS.reset()

    def test_schema_generates_without_warnings_or_errors(self):
        with GENERATOR_STATS.silence():
            SchemaGenerator().get_schema(request=None, public=True)

        self.assertEqual(
            (dict(GENERATOR_STATS._warn_cache), dict(GENERATOR_STATS._error_cache)),
            ({}, {}),
        )

    def test_object_paths_take_a_uuid(self):
        schema = SchemaGenerator().get_schema(request=None, public=True)

        path = reverse("budget-detail", args=["00000000-0000-0000-0000-000000000000"])
        operation = schema["paths"][
            path.replace("00000000-0000-0000-0000-000000000000", "{pk}")
        ]["get"]
        self.assertEqual(
            operation["parameters"][0]["schema"], {"type": "string", "format": "uuid"}
        )
