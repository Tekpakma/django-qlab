import csv
import io

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.core.management.base import SystemCheckError
from django.db import connection, models
from django.test import override_settings
from django.test.utils import CaptureQueriesContext, isolate_apps

from qlab.computed import ComputedField, get_computed_fields
from qlab.models import QueryRunHistory
from qlab.settings import qlab_settings
from tests.testapp.computed import (
    DeviceLabel,
    Exploding,
    MetaKeys,
    TeamName,
    TooShort,
)
from tests.testapp.models import Device, Team

QUERY = "/qlab/api/query/"
EXPORT = "/qlab/api/query/export/"
METADATA = "/qlab/api/metadata/"
SUGGEST = "/qlab/api/suggest/"


@pytest.fixture
def computed(settings, monkeypatch):
    """Registers computed fields on Device: as dotted path, as class and as instance."""
    calls = []
    resolve = DeviceLabel.resolve

    def record_call(self, rows, request):
        calls.append(
            {"rows": len(rows), "keys": sorted(rows[0]), "user": request.user.username}
        )
        return resolve(self, rows, request)

    monkeypatch.setattr(DeviceLabel, "resolve", record_call)
    settings.QLAB_SETTINGS = {
        **settings.QLAB_SETTINGS,
        "COMPUTED_FIELDS": {
            "testapp.Device.device_label": "tests.testapp.computed.DeviceLabel",
            "TestApp.device.team_name": TeamName,
            "testapp.Device.meta_keys": MetaKeys(),
        },
    }
    return calls


def run(client, url=QUERY, **payload):
    payload.setdefault("model", "Device")
    return client.post(url, payload, format="json")


def rows_of(response):
    assert response.status_code == 200, response.content
    return response.json()["results"]


# --- Selecting --------------------------------------------------------------------


def test_computed_field_is_selected_like_a_model_field(client, devices, computed):
    rows = rows_of(
        run(client, select_fields=["id", "name", "device_label"], order_by=["name"])
    )
    teams = {d.name: d.team_id for d in devices}
    assert [(r["name"], r["device_label"]) for r in rows] == [
        (name, f"{name} ({teams[name]})") for name in sorted(teams)
    ]


def test_columns_only_the_resolver_needs_are_not_returned(client, devices, computed):
    rows = rows_of(run(client, select_fields=["device_label"]))
    assert all(set(row) == {"id", "device_label"} for row in rows)
    # ...but the resolver did get them, together with the primary key
    assert computed[0]["keys"] == ["id", "name", "team"]


def test_required_columns_are_returned_when_selected(client, devices, computed):
    rows = rows_of(run(client, select_fields=["name", "device_label"]))
    assert all(set(row) == {"id", "name", "device_label"} for row in rows)


def test_resolver_only_receives_its_declared_fields_and_pk(client, devices, computed):
    rows = rows_of(run(client, select_fields=["status", "device_label", "meta_keys"]))
    assert computed[0]["keys"] == ["id", "name", "team"]
    assert all("status" in row and row["meta_keys"] == ["k"] for row in rows)


def test_resolver_is_called_once_per_page_with_all_rows(client, devices, computed):
    rows_of(run(client, select_fields=["device_label"], page_size=3, order_by=["id"]))
    rows_of(
        run(
            client, select_fields=["device_label"], page_size=3, page=2, order_by=["id"]
        )
    )
    assert [call["rows"] for call in computed] == [3, 2]
    assert {call["user"] for call in computed} == {"tester"}


def test_a_batched_resolver_needs_one_query_for_the_page(client, devices, computed):
    with CaptureQueriesContext(connection) as queries:
        rows = rows_of(run(client, select_fields=["name", "team_name"]))
    team_lookups = [q for q in queries if 'FROM "testapp_team"' in q["sql"]]
    assert len(team_lookups) == 1
    assert {r["name"]: r["team_name"] for r in rows} == {
        "alpha": "Ops",
        "alpine": "Ops",
        "beta": "Dev",
        "gamma": "Dev",
        "delta": None,
    }


def test_values_stay_with_their_rows_when_sorting_and_paging(client, devices, computed):
    response = run(
        client,
        select_fields=["name", "team_name"],
        order_by=["-name"],
        page_size=2,
        page=2,
        count="none",
    )
    assert [(r["name"], r["team_name"]) for r in rows_of(response)] == [
        ("beta", "Dev"),
        ("alpine", "Ops"),
    ]


def test_several_computed_fields_do_not_see_each_others_values(
    client, devices, computed
):
    rows = rows_of(
        run(client, select_fields=["device_label", "team_name", "meta_keys"])
    )
    assert all(
        set(row) == {"id", "device_label", "team_name", "meta_keys"} for row in rows
    )
    assert all(row["meta_keys"] == ["k"] for row in rows)


def test_computed_fields_work_together_with_filters(client, devices, computed):
    rows = rows_of(
        run(
            client,
            select_fields=["name", "team_name"],
            filter_fields={
                "and_operation": [{"field": "status", "op": "is", "value": "running"}]
            },
        )
    )
    assert sorted(r["name"] for r in rows) == ["alpha", "beta", "delta"]


def test_computed_fields_of_other_models_are_ignored(client, devices, computed):
    rows = rows_of(run(client, model="Team", select_fields=["name"], order_by=["name"]))
    assert [r["name"] for r in rows] == ["Dev", "Ops"]
    response = run(client, model="Team", select_fields=["device_label"])
    assert response.status_code == 400


# --- Not usable everywhere ----------------------------------------------------------


@pytest.mark.parametrize(
    "extra",
    [
        {
            "filter_fields": {
                "and_operation": [
                    {"field": "device_label", "op": "is", "value": "alpha (1)"}
                ]
            }
        },
        {"order_by": ["device_label"]},
        {"order_by": ["-device_label"]},
        {"aggregations": [{"field": "device_label", "function": "count"}]},
    ],
)
def test_computed_fields_cannot_be_filtered_sorted_or_aggregated(
    client, devices, computed, extra
):
    response = run(client, select_fields=["name"], **extra)
    assert response.status_code == 400
    assert response.json()["errors"][0]["code"] == "VALUE_ERROR_COMPUTED_FIELD"


def test_computed_fields_cannot_be_selected_in_an_aggregation(
    client, devices, computed
):
    response = run(
        client,
        select_fields=["status", "device_label"],
        aggregations=[{"function": "count"}],
    )
    assert response.status_code == 400
    assert response.json()["errors"][0]["code"] == "VALUE_ERROR_COMPUTED_FIELD"


def test_suggest_does_not_offer_values_of_computed_fields(client, devices, computed):
    response = client.post(
        SUGGEST, {"model": "Device", "field": "device_label"}, format="json"
    )
    assert response.status_code == 400


# --- Metadata -----------------------------------------------------------------------


def test_metadata_lists_computed_fields(client, devices, computed):
    response = client.post(METADATA, {"model": "Device"}, format="json")
    assert response.status_code == 200
    fields = {f["name"]: f for f in response.json()["fields"]}

    label = fields["device_label"]
    assert label["computed"] is True
    assert label["type"] == "string"
    assert label["label"] == "Device label"
    assert label["help_text"] == "Name and team id"
    assert label["allowed_operations"] == []
    assert fields["team_name"]["label"] == "Team name"
    assert fields["meta_keys"]["type"] == "json"
    # real fields are not marked
    assert fields["name"]["computed"] is False


def test_metadata_without_computed_fields_is_unchanged(client, devices):
    response = client.post(METADATA, {"model": "Device"}, format="json")
    assert not any(f["computed"] for f in response.json()["fields"])


# --- Hidden fields ---------------------------------------------------------------------


def test_a_computed_field_may_read_a_field_that_is_excluded(
    client, devices, computed, monkeypatch
):
    monkeypatch.setitem(
        qlab_settings.settings, "EXCLUDED_FIELDS", ["testapp.Device.meta"]
    )

    rows = rows_of(run(client, select_fields=["meta_keys"]))
    assert all(row["meta_keys"] == ["k"] and "meta" not in row for row in rows)
    # the field itself stays hidden
    assert run(client, select_fields=["meta"]).status_code == 400


# --- Export --------------------------------------------------------------------------


def test_export_csv_contains_computed_columns(client, devices, computed):
    response = run(
        client, EXPORT, select_fields=["name", "team_name"], order_by=["name"]
    )
    text = b"".join(response.streaming_content).decode("utf-8").lstrip("\ufeff")
    rows = list(csv.DictReader(io.StringIO(text)))
    assert [(r["name"], r["team_name"]) for r in rows] == [
        ("alpha", "Ops"),
        ("alpine", "Ops"),
        ("beta", "Dev"),
        ("delta", ""),
        ("gamma", "Dev"),
    ]
    assert "meta" not in rows[0]


def test_export_resolves_computed_fields_in_chunks(client, devices, computed):
    Device.objects.bulk_create(
        [Device(name="extra", status="running") for _ in range(1996)]
    )
    response = run(
        client, EXPORT, select_fields=["device_label"], format="json", order_by=["id"]
    )
    assert [call["rows"] for call in computed] == [2000]
    body = b"".join(response.streaming_content).decode("utf-8")
    assert body.count("device_label") == 2001
    assert [call["rows"] for call in computed] == [2000, 1]


# --- Registration errors ---------------------------------------------------------------


def test_a_resolver_must_return_one_value_per_row(client, devices, settings):
    settings.QLAB_SETTINGS = {
        **settings.QLAB_SETTINGS,
        "COMPUTED_FIELDS": {"testapp.Device.short": TooShort},
    }
    with pytest.raises(ImproperlyConfigured, match="one value per row"):
        run(client, QUERY, select_fields=["short"])


def test_a_resolver_failing_in_the_first_export_chunk_returns_a_json_error(
    client, devices, settings
):
    settings.QLAB_SETTINGS = {
        **settings.QLAB_SETTINGS,
        "COMPUTED_FIELDS": {"testapp.Device.short": TooShort},
    }
    response = run(client, EXPORT, select_fields=["short"])
    assert response.status_code == 500
    assert "one value per row" in response.content.decode("utf-8")


def test_unexpected_resolver_errors_are_not_exposed_to_the_client(
    client, devices, settings
):
    settings.QLAB_SETTINGS = {
        **settings.QLAB_SETTINGS,
        "COMPUTED_FIELDS": {"testapp.Device.boom": Exploding},
    }
    response = run(client, EXPORT, select_fields=["boom"])
    assert response.status_code == 500
    assert "SELECT secret" not in response.content.decode("utf-8")
    assert "computed fields" in response.content.decode("utf-8")
    assert not QueryRunHistory.objects.filter(
        error_message__contains="SELECT secret"
    ).exists()


@pytest.mark.parametrize(
    "entry, message",
    [
        ({"Device.label": TeamName}, "must look like"),
        ({"testapp.Device.name": TeamName}, "already has a field"),
        ({"testapp.Device.1bad": TeamName}, "not a valid field name"),
        ({"testapp.Device.label": object}, "must be a ComputedField"),
        ({"testapp.Device.label": "tests.testapp.nope.Missing"}, "cannot import"),
        ({"testapp.Missing.label": TeamName}, "unknown model"),
        (
            {"testapp.Team.label": "tests.testapp.computed.MetaKeys"},
            "not a field of Team",
        ),
    ],
)
@pytest.mark.django_db
def test_a_wrong_registration_fails_the_django_system_check(settings, entry, message):
    settings.QLAB_SETTINGS = {**settings.QLAB_SETTINGS, "COMPUTED_FIELDS": entry}
    with pytest.raises(SystemCheckError, match=rf"qlab\.E001.*{message}"):
        call_command("check", tags=["models"])


def test_a_resolver_may_not_require_a_to_many_relation(settings):
    class Bad(TeamName):
        requires = ("device__name",)

    settings.QLAB_SETTINGS = {
        **settings.QLAB_SETTINGS,
        "COMPUTED_FIELDS": {"testapp.Team.names": Bad},
    }
    with pytest.raises(ImproperlyConfigured, match="to-many"):
        get_computed_fields(Team)


def test_computed_registry_is_cached_until_settings_change(settings, computed):
    first = get_computed_fields(Device)
    assert get_computed_fields(Device) is first

    with override_settings(
        QLAB_SETTINGS={**settings.QLAB_SETTINGS, "COMPUTED_FIELDS": {}}
    ):
        assert get_computed_fields(Device) == {}

    restored = get_computed_fields(Device)
    assert restored.keys() == first.keys()
    assert restored["device_label"] is not first["device_label"]


@isolate_apps("tests.testapp")
def test_id_is_reserved_even_when_the_primary_key_has_a_different_name(settings):
    class CustomPK(models.Model):
        key = models.CharField(primary_key=True, max_length=50)

        class Meta:
            app_label = "testapp"

    settings.QLAB_SETTINGS = {
        **settings.QLAB_SETTINGS,
        "COMPUTED_FIELDS": {"testapp.CustomPK.id": TeamName},
    }
    with pytest.raises(ImproperlyConfigured, match="'id' is reserved"):
        get_computed_fields(CustomPK)


def test_resolvers_cannot_mutate_response_rows_or_other_resolver_inputs(
    client, devices, settings, computed
):
    class MutatingResolver(ComputedField):
        requires = ("meta",)

        def resolve(self, rows, request):
            return [row.pop("meta").pop("k") for row in rows]

    settings.QLAB_SETTINGS = {
        **settings.QLAB_SETTINGS,
        "COMPUTED_FIELDS": {
            **settings.QLAB_SETTINGS["COMPUTED_FIELDS"],
            "testapp.Device.mutating": MutatingResolver,
        },
    }
    rows = rows_of(run(client, select_fields=["meta", "mutating", "meta_keys"]))
    assert all(
        row["meta_keys"] == ["k"] and row["meta"]["k"] == row["mutating"]
        for row in rows
    )
