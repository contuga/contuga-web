from rest_framework import relations

# The field that says whose an object is, by model; the first one found wins.
OWNER_FIELDS = ("author", "owner", "user")


def owner_field(model):
    names = {field.name for field in model._meta.get_fields()}
    return next((name for name in OWNER_FIELDS if name in names), None)


class OwnedRelationsMixin:
    """Limits every writable related field to objects the request's user owns,
    so the API can't point a user's data at someone else's: a transaction in
    another user's account, an account in their currency, and so on. Models
    without an owner, such as users, are left alone."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        request = self.context.get("request")
        if request is None or not request.user.is_authenticated:
            return

        for field in self.fields.values():
            if field.read_only:
                continue
            if isinstance(field, relations.ManyRelatedField):
                field = field.child_relation
            if not isinstance(field, relations.RelatedField) or field.queryset is None:
                continue

            owner = owner_field(field.queryset.model)
            if owner is not None:
                field.queryset = field.queryset.filter(**{owner: request.user})
