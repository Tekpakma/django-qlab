# django-qlab v0.6.0

- Computed fields add application-defined values to queries and CSV or JSON exports. Resolvers receive a page or export block at a time and can load related data in batches.
- The bundled query builder offers computed fields for selection and local sorting on a single page. Filters, server-side ordering, grouping and aggregation require database fields or supported aggregation aliases.
- Django system checks report invalid computed field registrations. QLab caches validated resolver instances per model.

## Upgrade notes

Metadata field objects now include a boolean `computed` property. Update clients with strict metadata schemas to accept it. Computed fields have an empty `allowed_operations` list.

Run `python manage.py check --tag models` as part of deployment if your server does not run Django's checks. See the [computed field guide](../README.md#computed-fields) for resolver permissions, shared instances and export behavior.

There are no new database migrations in this release.
