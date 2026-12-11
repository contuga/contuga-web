from django.contrib import messages
from django.contrib.auth import mixins
from django.http import Http404, HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse_lazy
from django.utils.translation import ngettext
from django.views import generic
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import permissions
from rest_framework import serializers as drf_serializers
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from contuga import views
from contuga.mixins import OnlyAuthoredByCurrentUserMixin

from . import filters, forms, models, rules, serializers


class CategoryCreateView(mixins.LoginRequiredMixin, generic.CreateView):
    model = models.Category
    fields = ("name", "transaction_type", "description")

    def form_valid(self, form):
        form.instance.author = self.request.user
        self.object = form.save()
        return HttpResponseRedirect(self.get_success_url())


class CategoryListView(
    OnlyAuthoredByCurrentUserMixin, mixins.LoginRequiredMixin, views.FilteredListView
):
    model = models.Category
    paginate_by = 20
    filterset_class = filters.CategoryFilterSet


class CategoryDetailView(
    OnlyAuthoredByCurrentUserMixin, mixins.LoginRequiredMixin, generic.DetailView
):
    model = models.Category

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .prefetch_related(
                "transactions",
                "transactions__income_counterpart",
                "transactions__account",
                "transactions__account__currency",
            )
            .prefetch_related("transactions__tags")
        )


class CategoryUpdateView(
    OnlyAuthoredByCurrentUserMixin, mixins.LoginRequiredMixin, generic.UpdateView
):
    model = models.Category
    form_class = forms.CategoryUpdateForm
    template_name = "categories/category_update_form.html"

    def form_valid(self, form):
        form.instance.author = self.request.user
        self.object = form.save()
        return HttpResponseRedirect(self.get_success_url())


class CategoryDeleteView(
    OnlyAuthoredByCurrentUserMixin, mixins.LoginRequiredMixin, generic.DeleteView
):
    model = models.Category
    success_url = reverse_lazy("categories:list")


class CategoryRuleListView(mixins.LoginRequiredMixin, generic.TemplateView):
    template_name = "categories/categoryrule_list.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user_rules = (
            models.CategoryRule.objects.filter(author=self.request.user)
            .select_related("category", "account")
            .prefetch_related("tags")
        )
        context["rules"] = user_rules.filter(source=models.CategoryRule.MANUAL)
        context["learned_rules"] = user_rules.filter(
            source=models.CategoryRule.LEARNED
        ).order_by("pattern")

        try_form = forms.TryRuleForm(self.request.GET or None)
        if try_form.is_valid():
            context["tried"] = rules.match(
                self.request.user,
                try_form.cleaned_data["description"],
                try_form.cleaned_data["transaction_type"],
            )
        context["try_form"] = try_form
        return context


class CategoryRuleFormMixin:
    model = models.CategoryRule
    form_class = forms.CategoryRuleForm
    success_url = reverse_lazy("categories:rules")

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "user": self.request.user}


class CategoryRuleCreateView(
    mixins.LoginRequiredMixin, CategoryRuleFormMixin, generic.CreateView
):
    def get_initial(self):
        # "Always categorise like this" from a transaction prefills the rule.
        initial = super().get_initial()
        for name in ("pattern", "transaction_type", "category"):
            if name in self.request.GET:
                initial[name] = self.request.GET[name]
        if "tags" in self.request.GET:
            initial["tags"] = self.request.GET.getlist("tags")
        return initial

    def form_valid(self, form):
        # New rules go last.
        form.instance.priority = rules.next_priority(self.request.user)
        return super().form_valid(form)


class CategoryRuleUpdateView(
    OnlyAuthoredByCurrentUserMixin,
    mixins.LoginRequiredMixin,
    CategoryRuleFormMixin,
    generic.UpdateView,
):
    pass


class CategoryRuleDeleteView(
    OnlyAuthoredByCurrentUserMixin, mixins.LoginRequiredMixin, generic.DeleteView
):
    model = models.CategoryRule
    success_url = reverse_lazy("categories:rules")


class CategoryRuleActionView(mixins.LoginRequiredMixin, generic.View):
    """Reorders, switches on or off, or keeps a learned rule as a manual one."""

    http_method_names = ("post",)

    def post(self, request, pk, action):
        rule = get_object_or_404(models.CategoryRule, pk=pk, author=request.user)
        if action in ("up", "down"):
            rules.move(rule, -1 if action == "up" else 1)
        elif action == "toggle":
            rule.is_enabled = not rule.is_enabled
            rule.save(update_fields=["is_enabled"])
        elif action == "keep":
            rule.source = models.CategoryRule.MANUAL
            rule.priority = rules.next_priority(request.user)
            rule.save(update_fields=["source", "priority"])
        else:
            raise Http404
        return redirect("categories:rules")


class CategoryRuleSuggestView(mixins.LoginRequiredMixin, generic.View):
    """The category and tags the first matching rule suggests for a
    transaction being entered. An empty object when nothing matches."""

    http_method_names = ("get",)

    def get(self, request):
        form = forms.SuggestRuleForm(request.user, request.GET)
        rule = form.is_valid() and rules.match(
            request.user,
            form.cleaned_data["description"],
            form.cleaned_data["transaction_type"],
            account=form.cleaned_data["account"],
            amount=form.cleaned_data["amount"],
        )
        if not rule:
            return JsonResponse({})
        return JsonResponse(
            {
                "rule": rule.pk,
                "category": str(rule.category.pk),
                "category_name": rule.category.name,
                "tags": [tag.name for tag in rule.tags.all()],
            }
        )


class CategoryRuleApplyView(mixins.LoginRequiredMixin, generic.TemplateView):
    """Shows what the rules would change in existing transactions; a POST
    changes the transactions that were shown."""

    template_name = "categories/categoryrule_apply.html"

    def get_form(self, data):
        return forms.ApplyRulesForm(data or None)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        form = self.get_form(self.request.GET)
        context["form"] = form
        if form.is_valid():
            context["changes"] = rules.plan(
                self.request.user, form.transactions(self.request.user)
            )
        return context

    def post(self, request):
        form = self.get_form(request.POST)
        if not form.is_valid():
            return redirect("categories:rule-apply")
        # Only what the user saw: the rules may have matched more since.
        shown = form.transactions(request.user).filter(
            pk__in=request.POST.getlist("transactions")
        )
        changes = rules.plan(request.user, shown)
        rules.apply(changes)
        messages.success(
            request,
            ngettext(
                "%(count)d transaction was categorised.",
                "%(count)d transactions were categorised.",
                len(changes),
            )
            % {"count": len(changes)},
        )
        return redirect("categories:rules")


class CategoryViewSet(viewsets.ModelViewSet):
    serializer_class = serializers.CategorySerializer
    http_method_names = ("get", "post", "put", "patch", "delete")

    def get_permissions(self):
        permission_classes = super().get_permissions()
        permission_classes.append(permissions.IsAuthenticated())
        return permission_classes

    def get_queryset(self):
        # drf-spectacular introspects views with an anonymous user.
        if getattr(self, "swagger_fake_view", False):
            return models.Category.objects.none()
        return models.Category.objects.filter(author=self.request.user)

    def perform_create(self, serializer):
        serializer.save(author=self.request.user)


class CategoryRuleViewSet(viewsets.ModelViewSet):
    """Rules that suggest a category and tags from a transaction's
    description. Manual rules come first, by priority, then the ones
    learned from receipts."""

    serializer_class = serializers.CategoryRuleSerializer
    permission_classes = (permissions.IsAuthenticated,)
    http_method_names = ("get", "post", "put", "patch", "delete")

    def get_queryset(self):
        # drf-spectacular introspects views with an anonymous user.
        if getattr(self, "swagger_fake_view", False):
            return models.CategoryRule.objects.none()
        return (
            models.CategoryRule.objects.filter(author=self.request.user)
            # "manual" sorts after "learned"; the manual rules come first.
            .order_by("-source", "priority", "created_at").prefetch_related("tags")
        )

    def perform_create(self, serializer):
        extra = {}
        if "priority" not in serializer.validated_data:
            extra["priority"] = rules.next_priority(self.request.user)
        serializer.save(author=self.request.user, **extra)

    @extend_schema(
        parameters=[
            OpenApiParameter("description", str, required=True),
            OpenApiParameter(
                "transaction_type", str, required=True, enum=["income", "expenditure"]
            ),
            OpenApiParameter("account", str, description="The account's id."),
            OpenApiParameter("amount", float),
        ],
        responses=serializers.SuggestRuleSerializer,
    )
    @action(detail=False)
    def suggest(self, request):
        """The rule that categorises a transaction with these details."""
        form = forms.SuggestRuleForm(request.user, request.query_params)
        if not form.is_valid():
            raise drf_serializers.ValidationError(form.errors)
        rule = rules.match(request.user, **form.cleaned_data)
        return Response(
            serializers.SuggestRuleSerializer(
                {"rule": rule}, context=self.get_serializer_context()
            ).data
        )

    @extend_schema(
        request=serializers.ApplyRulesSerializer,
        responses=serializers.AppliedRulesSerializer,
    )
    @action(detail=False, methods=["post"])
    def apply(self, request):
        """Categorises existing transactions by the rules. Transfers and
        transactions without a description are left alone."""
        params = serializers.ApplyRulesSerializer(data=request.data)
        params.is_valid(raise_exception=True)
        dry_run = params.validated_data.pop("dry_run")
        changes = rules.plan(
            request.user, rules.candidates(request.user, **params.validated_data)
        )
        if not dry_run:
            rules.apply(changes)
        return Response(
            serializers.AppliedRulesSerializer(
                {"applied": not dry_run, "changes": changes},
                context=self.get_serializer_context(),
            ).data
        )
