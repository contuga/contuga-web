"""contuga URL Configuration

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/1.11/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  url(r'^$', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  url(r'^$', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.conf.urls import url, include
    2. Add a URL to urlpatterns:  url(r'^blog/', include('blog.urls'))
"""

from django.conf import settings
from django.conf.urls.i18n import i18n_patterns
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from django.views import generic
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from rest_framework.authtoken import views as authtoken_views
from rest_framework.routers import DefaultRouter

from contuga.contrib.accounts.views import AccountViewSet
from contuga.contrib.analytics.views import AnalyticsViewSet
from contuga.contrib.budgets.views import BudgetViewSet
from contuga.contrib.categories.views import CategoryRuleViewSet, CategoryViewSet
from contuga.contrib.currencies.views import CurrencyViewSet, ExchangeRateViewSet
from contuga.contrib.goals.views import GoalViewSet
from contuga.contrib.imports.views import ImportBatchViewSet
from contuga.contrib.investments import views as investments_views
from contuga.contrib.receipts.views import AIProviderCredentialViewSet
from contuga.contrib.settings.views import SettingsViewSet
from contuga.contrib.tags.views import TagViewSet
from contuga.contrib.transactions.views import TransactionViewSet
from contuga.contrib.users.views import UserViewSet

from . import views

router = DefaultRouter()
router.register(r"transactions", TransactionViewSet, basename="transaction")
router.register(r"currencies", CurrencyViewSet, basename="currency")
router.register(r"exchange-rates", ExchangeRateViewSet, basename="exchange-rate")
router.register(r"accounts", AccountViewSet, basename="account")
router.register(r"categories", CategoryViewSet, basename="category")
router.register(r"category-rules", CategoryRuleViewSet, basename="category-rule")
router.register(r"tags", TagViewSet, basename="tag")
router.register(r"users", UserViewSet, basename="user")
router.register(r"settings", SettingsViewSet, basename="settings")
router.register(
    r"ai-credentials", AIProviderCredentialViewSet, basename="ai-credential"
)
router.register(r"analytics", AnalyticsViewSet, basename="analytics")
router.register(r"portfolios", investments_views.PortfolioViewSet, basename="portfolio")
router.register(
    r"instruments", investments_views.InstrumentViewSet, basename="instrument"
)
router.register(r"trades", investments_views.TradeViewSet, basename="trade")
router.register(r"payments", investments_views.PaymentViewSet, basename="payment")
router.register(
    r"investment-analytics",
    investments_views.InvestmentAnalyticsViewSet,
    basename="investment-analytics",
)
router.register(r"budgets", BudgetViewSet, basename="budget")
router.register(r"goals", GoalViewSet, basename="goal")
router.register(r"imports", ImportBatchViewSet, basename="import")

urlpatterns = i18n_patterns(
    path("categories/", include(("contuga.contrib.categories.urls", "categories"))),
    path("tags/", include(("contuga.contrib.tags.urls", "tags"))),
    path("budgets/", include(("contuga.contrib.budgets.urls", "budgets"))),
    path("goals/", include(("contuga.contrib.goals.urls", "goals"))),
    path("imports/", include(("contuga.contrib.imports.urls", "imports"))),
    path("trading212/", include(("contuga.contrib.trading212.urls", "trading212"))),
    path("etoro/", include(("contuga.contrib.etoro.urls", "etoro"))),
    path("investments/", include(("contuga.contrib.investments.urls", "investments"))),
    path("dashboard/", include(("contuga.contrib.dashboard.urls", "dashboard"))),
    path(
        "notifications/",
        include(("contuga.contrib.notifications.urls", "notifications")),
    ),
    path(
        "transactions/", include(("contuga.contrib.transactions.urls", "transactions"))
    ),
    path("currencies/", include(("contuga.contrib.currencies.urls", "currencies"))),
    path("accounts/", include(("contuga.contrib.accounts.urls", "accounts"))),
    path("users/", include(("contuga.contrib.users.urls", "users"))),
    path("settings/ai/", include(("contuga.contrib.receipts.urls", "receipts"))),
    path("settings/", include(("contuga.contrib.settings.urls", "settings"))),
    path("admin/", admin.site.urls),
    path("api/", include(router.urls)),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path(
        "api/docs/",
        SpectacularSwaggerView.as_view(url_name="schema"),
        name="swagger-ui",
    ),
    path("api/auth/", include("rest_framework.urls")),
    path("api/token/", authtoken_views.obtain_auth_token),
    path(
        "browserconfig.xml",
        generic.TemplateView.as_view(
            template_name="browserconfig.xml", content_type="text/xml"
        ),
        name="browserconfig",
    ),
    path("manifest.json", views.ManifestView.as_view(), name="manifest"),
    path("analytics", include(("contuga.contrib.analytics.urls", "analytics"))),
    path("i18n/", include("django.conf.urls.i18n")),
    path("", include(("contuga.contrib.pages.urls", "pages"))),
)

urlpatterns += [path("sitemap.xml", views.SitemapView.as_view(), name="sitemap")]


if settings.DEBUG:
    import debug_toolbar  # NOQA

    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
    urlpatterns += [path("__debug__/", include(debug_toolbar.urls))]
