from django.utils.translation import gettext_lazy as _

TRADING212 = "trading212"
ETORO = "etoro"
MANUAL = "manual"

PROVIDER_CHOICES = (
    (TRADING212, "Trading 212"),
    (ETORO, "eToro"),
    (MANUAL, _("Manual")),
)

BUY = "buy"
SELL = "sell"

SIDE_CHOICES = ((BUY, _("Buy")), (SELL, _("Sell")))

DIVIDEND = "dividend"
INTEREST = "interest"

PAYMENT_KIND_CHOICES = ((DIVIDEND, _("Dividend")), (INTEREST, _("Interest")))

# GICS sectors: https://www.msci.com/our-solutions/indexes/gics
ENERGY = 10
MATERIALS = 15
INDUSTRIALS = 20
CONSUMER_DISCRETIONARY = 25
CONSUMER_STAPLES = 30
HEALTH_CARE = 35
FINANCIALS = 40
INFORMATION_TECHNOLOGY = 45
COMMUNICATION_SERVICES = 50
UTILITIES = 55
REAL_ESTATE = 60

SECTOR_CHOICES = (
    (ENERGY, _("Energy")),
    (MATERIALS, _("Materials")),
    (INDUSTRIALS, _("Industrials")),
    (CONSUMER_DISCRETIONARY, _("Consumer discretionary")),
    (CONSUMER_STAPLES, _("Consumer staples")),
    (HEALTH_CARE, _("Health care")),
    (FINANCIALS, _("Financials")),
    (INFORMATION_TECHNOLOGY, _("Information technology")),
    (COMMUNICATION_SERVICES, _("Communication services")),
    (UTILITIES, _("Utilities")),
    (REAL_ESTATE, _("Real estate")),
)
