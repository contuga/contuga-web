from contuga.contrib.currencies.models import Currency
from contuga.contrib.currencies.rates import get_rate_history


class Converter:
    """Converts amounts, given by ISO code, into the target currency with the
    user's exchange rates on the given dates. Before a currency's first rate
    its earliest one is used, unless exact is set. Amounts without a rate
    convert to None, and their currencies are listed in missing."""

    def __init__(self, user, target, dates, exact=False):
        self.target = target
        self.missing = set()
        self.codes = {}
        self.history = {}
        if target is None:
            return
        for pk, code in Currency.objects.filter(author=user).values_list("pk", "code"):
            self.codes.setdefault(code.upper(), pk)
        self.history = get_rate_history(
            user, target, sorted(set(dates)), before_first_rate=not exact
        )

    @property
    def code(self):
        return self.target.representation if self.target else ""

    def __call__(self, amount, code, day):
        if amount is None or self.target is None:
            return None
        if self.target.code and code.upper() == self.target.code.upper():
            return amount
        rate = self.history.get(day, {}).get(self.codes.get(code.upper()))
        if rate is None:
            self.missing.add(code.upper())
            return None
        return amount * rate
