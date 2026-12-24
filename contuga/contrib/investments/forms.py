from datetime import datetime, time
from decimal import Decimal

from django import forms
from django.db.models import Q
from django.utils import formats, timezone
from django.utils.translation import gettext_lazy as _

from contuga.contrib.accounts.models import Account
from contuga.contrib.currencies.models import Currency
from contuga.contrib.tags.models import Tag

from . import constants, manual, reports, services
from .models import Holding, Instrument, Payment, Portfolio, Trade

NEW_ACCOUNT = "new"


class AccountChoiceField(forms.ChoiceField):
    """One of the given accounts, a new one to create, or none."""

    def __init__(self, queryset, new_name, empty_label, **kwargs):
        self.queryset = queryset
        self.new_name = new_name
        super().__init__(
            choices=[
                ("", empty_label),
                (
                    NEW_ACCOUNT,
                    _("Create a new account: %(name)s") % {"name": new_name},
                ),
                *((str(account.pk), str(account)) for account in queryset),
            ],
            required=False,
            **kwargs,
        )

    def clean(self, value):
        value = super().clean(value)
        if value in ("", NEW_ACCOUNT):
            return value or None
        return self.queryset.get(pk=value)


def chosen_account(user, choice, name, currency_code):
    """The account a AccountChoiceField chose, created if it's new."""
    if choice != NEW_ACCOUNT:
        return choice
    return Account.objects.create(
        owner=user,
        name=name,
        currency=services.find_currency(user, currency_code),
    )


class InstrumentForm(forms.ModelForm):
    class Meta:
        model = Instrument
        fields = ("sector", "tags")

    def __init__(self, user, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["tags"].queryset = Tag.objects.filter(author=user)
        self.fields["tags"].required = False


class AnalyticsFilterForm(forms.Form):
    HELD = "held"
    SOLD = "sold"

    start_date = forms.DateField(
        label=_("Start date"),
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    end_date = forms.DateField(
        label=_("End date"),
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    unit = forms.ChoiceField(
        label=_("Group by"),
        choices=reports.UNIT_CHOICES,
        initial=reports.MONTHS,
        required=False,
    )
    portfolio = forms.ModelChoiceField(
        label=_("Portfolio"), queryset=Portfolio.objects.none(), required=False
    )
    instrument = forms.ModelChoiceField(
        label=_("Instrument"), queryset=Instrument.objects.none(), required=False
    )
    sector = forms.ChoiceField(label=_("Sector"), required=False)
    tag = forms.ModelChoiceField(
        label=_("Tag"), queryset=Tag.objects.none(), required=False
    )
    held = forms.ChoiceField(
        label=_("Status"),
        choices=(("", _("All")), (HELD, _("Held now")), (SOLD, _("Sold out"))),
        required=False,
    )

    def __init__(self, user, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["portfolio"].queryset = Portfolio.objects.filter(owner=user)
        self.fields["instrument"].queryset = Instrument.objects.filter(owner=user)
        self.fields["tag"].queryset = Tag.objects.filter(
            author=user, instruments__isnull=False
        ).distinct()
        self.fields["sector"].choices = [
            ("", _("All")),
            *constants.SECTOR_CHOICES,
            (reports.NO_SECTOR, _("No sector")),
        ]

    def clean(self):
        cleaned_data = super().clean()
        start_date, end_date = cleaned_data.get("start_date"), cleaned_data.get(
            "end_date"
        )
        if start_date and end_date and start_date > end_date:
            self.add_error(
                "start_date", _("The start date cannot be after the end date.")
            )
        return cleaned_data

    def filters(self):
        data = self.cleaned_data if self.is_valid() else {}
        sector = data.get("sector") or None
        if sector and sector != reports.NO_SECTOR:
            sector = int(sector)
        held = data.get("held")
        return reports.Filters(
            start_date=data.get("start_date"),
            end_date=data.get("end_date"),
            unit=data.get("unit") or reports.MONTHS,
            portfolio=data.get("portfolio"),
            instrument=data.get("instrument"),
            sector=sector,
            tag=data.get("tag"),
            held={self.HELD: True, self.SOLD: False}.get(held),
        )


class PortfolioForm(forms.ModelForm):
    accounts = forms.ModelMultipleChoiceField(
        label=_("Accounts"),
        queryset=Account.objects.none(),
        required=False,
        help_text=_(
            "The portfolio's cash, one account per currency. Trades are booked "
            "in the account in their currency."
        ),
    )

    class Meta:
        model = Portfolio
        fields = ("name", "currency")

    def __init__(self, user, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["currency"].queryset = Currency.objects.filter(author=user)
        self.fields["currency"].required = True
        free = Q(portfolio__isnull=True)
        if not self.instance._state.adding:
            free |= Q(portfolio=self.instance)
            self.initial["accounts"] = list(self.instance.accounts.all())
        self.fields["accounts"].queryset = (
            Account.objects.filter(owner=user).filter(free).select_related("currency")
        )

    def clean_accounts(self):
        accounts = self.cleaned_data["accounts"]
        codes = [account.currency.code.upper() for account in accounts]
        if any(not code for code in codes) or len(codes) != len(set(codes)):
            raise forms.ValidationError(
                _("Choose one account per currency, each with an ISO code.")
            )
        return accounts

    def save(self):
        portfolio = super().save()
        portfolio.accounts.exclude(pk__in=self.cleaned_data["accounts"]).update(
            portfolio=None
        )
        self.cleaned_data["accounts"].update(portfolio=portfolio)
        return portfolio


class TradeForm(forms.ModelForm):
    date = forms.DateField(
        label=_("Date"), widget=forms.DateInput(attrs={"type": "date"})
    )
    ticker = forms.CharField(
        label=_("Ticker"),
        max_length=50,
        required=False,
        help_text=_("For an instrument that isn't in the list yet."),
    )
    name = forms.CharField(label=_("Name"), max_length=254, required=False)
    currency_code = forms.CharField(
        label=_("Currency"),
        max_length=3,
        required=False,
        help_text=_("The ISO code of the currency it trades in, such as EUR."),
    )

    class Meta:
        model = Trade
        fields = ("instrument", "side", "quantity", "price", "fees")

    def __init__(self, portfolio, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.portfolio = portfolio
        self.user = portfolio.owner
        self.fields["instrument"].queryset = Instrument.objects.filter(owner=self.user)
        self.fields["instrument"].required = False
        self.fields["fees"].required = False
        if not self.instance._state.adding:
            self.initial["date"] = timezone.localdate(self.instance.executed_at)
        else:
            self.initial.setdefault("date", timezone.localdate())
            self.initial.setdefault("side", constants.BUY)

    def clean_quantity(self):
        quantity = self.cleaned_data["quantity"]
        if quantity <= 0:
            raise forms.ValidationError(_("Enter a quantity above zero."))
        return quantity

    def clean_price(self):
        price = self.cleaned_data["price"]
        if price < 0:
            raise forms.ValidationError(_("Enter a price of zero or more."))
        return price

    def clean_fees(self):
        fees = self.cleaned_data["fees"] or Decimal(0)
        if fees < 0:
            raise forms.ValidationError(_("Enter fees of zero or more."))
        return fees

    def clean(self):
        cleaned_data = super().clean()
        instrument = cleaned_data.get("instrument")
        ticker = cleaned_data.get("ticker", "").strip()
        if instrument is None and not ticker:
            self.add_error("instrument", _("Choose an instrument or enter a ticker."))
            return cleaned_data
        if instrument is None:
            instrument = Instrument.objects.filter(
                owner=self.user, ticker=ticker
            ).first()
        if instrument is None:
            code = cleaned_data.get("currency_code", "").strip().upper()
            if len(code) != 3 or not code.isalpha():
                self.add_error(
                    "currency_code", _("Enter the instrument's three-letter currency.")
                )
                return cleaned_data
            instrument = Instrument(
                owner=self.user,
                ticker=ticker,
                name=cleaned_data.get("name", "").strip() or ticker,
                currency_code=code,
            )
        # Not in cleaned_data: model validation would refuse an unsaved one.
        self.chosen_instrument = instrument

        day = cleaned_data.get("date")
        quantity = cleaned_data.get("quantity")
        side = cleaned_data.get("side")
        new = instrument._state.adding
        if day and quantity and side == constants.SELL and not new:
            available = manual.held(
                self.portfolio,
                instrument,
                end_of(day),
                exclude=None if self.instance._state.adding else self.instance,
            )
            if quantity > available:
                self.add_error(
                    "quantity",
                    _("Only %(held)s were held on that day.")
                    % {"held": formats.number_format(available.normalize())},
                )
        elif side == constants.SELL and new:
            self.add_error("quantity", _("Nothing of this instrument was held."))
        return cleaned_data

    def save(self):
        trade = self.instance
        instrument = self.chosen_instrument
        if instrument._state.adding:
            instrument.save()
        trade.instrument = instrument
        trade.portfolio = self.portfolio
        day = self.cleaned_data["date"]
        if trade._state.adding or timezone.localdate(trade.executed_at) != day:
            trade.executed_at = end_of(day)
        manual.save_trade(trade)
        return trade


class PaymentForm(forms.ModelForm):
    date = forms.DateField(
        label=_("Date"), widget=forms.DateInput(attrs={"type": "date"})
    )

    class Meta:
        model = Payment
        fields = ("kind", "instrument", "amount", "withheld_tax", "currency_code")
        labels = {"currency_code": _("Currency")}
        help_texts = {
            "currency_code": _("The ISO code of the currency, such as EUR."),
            "withheld_tax": _("Tax taken before it was paid, if any."),
        }

    def __init__(self, portfolio, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.portfolio = portfolio
        self.fields["instrument"].queryset = Instrument.objects.filter(
            owner=portfolio.owner
        )
        if not self.instance._state.adding:
            self.initial["date"] = timezone.localdate(self.instance.paid_at)
        else:
            self.initial.setdefault("date", timezone.localdate())
            if portfolio.currency and portfolio.currency.code:
                self.initial["currency_code"] = portfolio.currency.code

    def clean_currency_code(self):
        code = self.cleaned_data["currency_code"].strip().upper()
        if len(code) != 3 or not code.isalpha():
            raise forms.ValidationError(_("Enter a three-letter currency code."))
        return code

    def clean_amount(self):
        amount = self.cleaned_data["amount"]
        if amount <= 0:
            raise forms.ValidationError(_("Enter an amount above zero."))
        return amount

    def clean(self):
        cleaned_data = super().clean()
        if cleaned_data.get("kind") == constants.DIVIDEND and not cleaned_data.get(
            "instrument"
        ):
            self.add_error("instrument", _("Choose the instrument that paid it."))
        return cleaned_data

    def save(self):
        payment = self.instance
        payment.portfolio = self.portfolio
        day = self.cleaned_data["date"]
        if payment._state.adding or timezone.localdate(payment.paid_at) != day:
            payment.paid_at = end_of(day)
        manual.save_payment(payment)
        return payment


class PriceForm(forms.ModelForm):
    class Meta:
        model = Holding
        fields = ("current_price",)

    def clean_current_price(self):
        price = self.cleaned_data["current_price"]
        if price < 0:
            raise forms.ValidationError(_("Enter a price of zero or more."))
        return price


PriceFormSet = forms.modelformset_factory(Holding, form=PriceForm, extra=0)


SectorFormSet = forms.modelformset_factory(Instrument, fields=("sector",), extra=0)


def end_of(day):
    """Trades entered by date sort after those already on it."""
    return timezone.make_aware(datetime.combine(day, time(23, 59)))
