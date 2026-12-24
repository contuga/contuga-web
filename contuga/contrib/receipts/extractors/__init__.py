"""The AI providers' clients, able to read receipts."""

from contuga.contrib.ai import constants
from contuga.contrib.ai.providers import (
    FAKE,
    get_provider,
    get_provider_for_credential,
)

EXTRACTOR_CLASSES = {
    constants.CLAUDE: "contuga.contrib.receipts.extractors.claude.ClaudeExtractor",
    constants.GEMINI: "contuga.contrib.receipts.extractors.gemini.GeminiExtractor",
    constants.OPENAI_COMPATIBLE: (
        "contuga.contrib.receipts.extractors.openai_compatible."
        "OpenAICompatibleExtractor"
    ),
    FAKE: "contuga.contrib.receipts.extractors.fake.FakeExtractor",
}


def get_extractor_for_credential(credential):
    return get_provider_for_credential(credential, EXTRACTOR_CLASSES)


def get_extractor(user):
    return get_provider(user, EXTRACTOR_CLASSES)
