"""Questions about the statistics: the AI provider chooses an analysis, and it
is calculated here. Sent for that are the question and the names of the user's
categories, tags and accounts: no transactions, amounts or balances."""

from django.conf import settings
from django.utils import timezone
from django.utils.translation import gettext as _

from contuga.contrib.ai import exceptions
from contuga.contrib.ai.providers import get_provider
from contuga.contrib.ai.rate_limit import hit_rate_limit

from . import prompts
from . import query as q
from . import text
from .labels import describe
from .run import compared_period, run

MAX_QUESTION_LENGTH = 500


def understand(provider, question, choices, today):
    answer = provider.answer(
        prompts.SYSTEM_PROMPT,
        prompts.build_prompt(question, choices, today),
        q.SCHEMA,
        q.SCHEMA_NAME,
    )
    return q.parse(answer, choices, today)


def ask(user, question):
    """The answers to draw, one per query, and the sealed figures to have them
    described with, if there are any. Raises an AIError when the provider
    isn't set up or fails, and CannotAnswer for other questions."""
    if not hit_rate_limit("ask-rate", user, settings.ASK_RATE_LIMIT):
        raise exceptions.RateLimited(_("Too many requests. Try again later."))

    queries = understand(
        get_provider(user), question, q.Choices.for_user(user), timezone.localdate()
    )
    answers, analyses = [], []
    for query in queries:
        understood = describe(
            query, None if query.compare == q.NONE else compared_period(query)
        )
        results = run(user, query)
        answers.append(
            {"title": query.title, "understood": understood, "results": results}
        )
        # Single transactions are shown, but never sent.
        if results and query.group_by != q.TRANSACTION:
            analyses.append(text.figures(query, understood, results))
    return {
        "answers": answers,
        "figures": text.seal(user, question, analyses) if analyses else "",
    }
