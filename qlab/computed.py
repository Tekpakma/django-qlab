"""
Computed (read-only) fields for QLab queries.

Not every value a table needs is a column: a link derived from several tables, a label
built from a JSON document, a censored copy of a field. A computed field is declared per
model and resolved for one page of rows at a time, so it can load what it needs with a few
queries instead of one per row.

Register computed fields in ``QLAB_SETTINGS`` (``"app_label.Model.field"`` -> class, instance
or dotted path)::

    QLAB_SETTINGS = {
        "COMPUTED_FIELDS": {
            "shop.Order.customer_url": "shop.qlab.CustomerUrl",
        },
    }

and implement them::

    class CustomerUrl(ComputedField):
        requires = ("customer",)

        def resolve(self, rows, request):
            names = dict(Customer.objects.filter(pk__in={r["customer"] for r in rows})
                         .values_list("pk", "slug"))
            return [f"/customers/{names.get(r['customer'])}/" for r in rows]

Clients select the field like any other (``"select_fields": ["id", "customer_url"]``). It
cannot be filtered, sorted or aggregated on, because it does not exist in the database.
"""

import re
from collections.abc import Mapping
from functools import lru_cache
from typing import Optional

from django.apps import apps
from django.conf import settings
from django.core.checks import Error
from django.core.exceptions import FieldDoesNotExist, ImproperlyConfigured
from django.utils.module_loading import import_string

_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class ComputedField:
    """
    Base class of a computed field.

    Subclass it, list the model field paths the value is derived from in ``requires`` and
    implement ``resolve``. Instances are shared across requests. Keep them stateless.

    Attributes:
        requires: Model field paths (``"scope"``, ``"team__name"``) that ``resolve`` reads.
            They are fetched together with the selected fields, but only returned to the
            client if it selected them itself. They may point at fields that are hidden
            through ``EXCLUDED_FIELDS``. Use the request to enforce access permissions
            before returning any values derived from protected data.
        type: Field type reported by the metadata endpoint, e.g. ``"string"``.
        label: Human readable name; defaults to the field name.
        help_text: Optional description reported by the metadata endpoint.
    """

    requires: tuple = ()
    type: str = "string"
    label: Optional[str] = None
    help_text: str = ""

    def resolve(self, rows: list, request) -> list:
        """
        Return the value for every row of the current page.

        Args:
            rows: Copies of the row dicts, in output order, containing only the values
                of ``requires`` and the primary key (under the name of the pk field).
            request: The DRF request, e.g. for per-user results.

        Returns:
            A list with exactly one value per row, in the same order.
        """
        raise NotImplementedError(
            f"{type(self).__name__} must implement resolve(rows, request)."
        )


def _load(key: str, value) -> ComputedField:
    if isinstance(value, str):
        try:
            value = import_string(value)
        except Exception as exc:
            raise ImproperlyConfigured(
                f"QLAB_SETTINGS['COMPUTED_FIELDS']['{key}']: cannot import '{value}': {exc}"
            ) from exc
    if isinstance(value, type) and issubclass(value, ComputedField):
        try:
            value = value()
        except Exception as exc:
            raise ImproperlyConfigured(
                f"QLAB_SETTINGS['COMPUTED_FIELDS']['{key}']: cannot instantiate "
                f"{value.__name__}: {exc}"
            ) from exc
    if not isinstance(value, ComputedField):
        raise ImproperlyConfigured(
            f"QLAB_SETTINGS['COMPUTED_FIELDS']['{key}'] must be a ComputedField "
            "(class, instance or dotted path)."
        )
    return value


def _validate(model, key: str, name: str, field: ComputedField) -> None:
    from qlab.helpers import find_to_many_relation_paths, resolve_field

    if not _NAME_RE.fullmatch(name):
        raise ImproperlyConfigured(
            f"QLAB_SETTINGS['COMPUTED_FIELDS']['{key}']: '{name}' is not a valid field name."
        )
    try:
        model._meta.get_field(name)
    except FieldDoesNotExist:
        pass
    else:
        raise ImproperlyConfigured(
            f"QLAB_SETTINGS['COMPUTED_FIELDS']['{key}']: {model.__name__} already has a "
            f"field called '{name}'."
        )
    if name == "id":
        raise ImproperlyConfigured(
            f"QLAB_SETTINGS['COMPUTED_FIELDS']['{key}']: 'id' is reserved for the "
            "primary key in query results."
        )
    if not isinstance(field.requires, (list, tuple)) or not all(
        isinstance(path, str) for path in field.requires
    ):
        raise ImproperlyConfigured(
            f"QLAB_SETTINGS['COMPUTED_FIELDS']['{key}']: requires must be a tuple "
            "or list of field paths."
        )
    for path in field.requires:
        if resolve_field(model, path) is None:
            raise ImproperlyConfigured(
                f"QLAB_SETTINGS['COMPUTED_FIELDS']['{key}'] requires '{path}', which is "
                f"not a field of {model.__name__}."
            )
        if find_to_many_relation_paths(model, path):
            raise ImproperlyConfigured(
                f"QLAB_SETTINGS['COMPUTED_FIELDS']['{key}'] requires '{path}', which "
                "crosses a to-many relation."
            )


def _configured_entries():
    configured = getattr(settings, "QLAB_SETTINGS", {}).get("COMPUTED_FIELDS")
    if configured is None:
        return
    if not isinstance(configured, Mapping):
        raise ImproperlyConfigured(
            "QLAB_SETTINGS['COMPUTED_FIELDS'] must be a mapping."
        )
    for key, value in configured.items():
        parts = key.split(".") if isinstance(key, str) else []
        if len(parts) != 3 or not all(parts):
            raise ImproperlyConfigured(
                f"QLAB_SETTINGS['COMPUTED_FIELDS'] key {key!r} must look like "
                "'app_label.Model.field'."
            )
        app_label, model_name, name = parts
        yield (app_label.lower(), model_name.lower()), name, key, value


@lru_cache(maxsize=None)
def get_computed_fields(model) -> dict:
    """Return the cached registry of computed fields for a model."""
    wanted = (model._meta.app_label.lower(), model._meta.model_name)
    fields = {}
    for model_key, name, key, value in _configured_entries():
        if model_key != wanted:
            continue
        if name in fields:
            raise ImproperlyConfigured(
                f"QLAB_SETTINGS['COMPUTED_FIELDS']['{key}']: duplicate field '{name}'."
            )
        field = _load(key, value)
        _validate(model, key, name, field)
        fields[name] = field
    return fields


def clear_computed_fields_cache(*, setting, **kwargs):
    if setting in {"QLAB_SETTINGS", "INSTALLED_APPS"}:
        get_computed_fields.cache_clear()


def check_computed_fields(**kwargs):
    """Validate registrations without accessing the database."""
    errors = []
    models = set()
    try:
        app_labels = {
            config.label.lower(): config.label for config in apps.get_app_configs()
        }
        for (app_label, model_name), _, key, _ in _configured_entries():
            try:
                models.add(
                    apps.get_model(app_labels.get(app_label, app_label), model_name)
                )
            except LookupError:
                errors.append(
                    Error(
                        f"QLAB_SETTINGS['COMPUTED_FIELDS']['{key}']: unknown model.",
                        id="qlab.E001",
                    )
                )
    except ImproperlyConfigured as exc:
        return [Error(str(exc), id="qlab.E001")]

    for model in sorted(models, key=lambda model: model._meta.label_lower):
        try:
            get_computed_fields(model)
        except ImproperlyConfigured as exc:
            errors.append(Error(str(exc), id="qlab.E001"))
    return errors


def get_computed_field_metadata(model) -> list:
    """Metadata entries (shaped like the ones of real fields) of the computed fields."""
    return [
        {
            "name": name,
            "type": field.type,
            "label": field.label or name.replace("_", " ").capitalize(),
            "help_text": field.help_text,
            "null": True,
            "blank": True,
            "required": False,
            "primary_key": False,
            "unique": False,
            "allowed_operations": [],
            "computed": True,
        }
        for name, field in get_computed_fields(model).items()
    ]
