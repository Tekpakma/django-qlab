from django.apps import AppConfig
from django.core.checks import Tags, register
from django.core.signals import setting_changed


class QLabConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "qlab"
    verbose_name = "QLab"

    def ready(self):
        # Connect the post_migrate handler that fills the ModelRegistry.
        from qlab import signals  # noqa: F401
        from qlab.computed import check_computed_fields, clear_computed_fields_cache

        register(check_computed_fields, Tags.models)
        setting_changed.connect(clear_computed_fields_cache)
