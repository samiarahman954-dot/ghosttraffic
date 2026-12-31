"""v0.12.157 — profile bulk delete endpoint + UI.

Chef: "profile select all and one by one select kore delete kora
jabe amon option add kor" — chef doesn't want to delete the DB
file every time he migrates to a new country mix.
"""
from __future__ import annotations

import pathlib


ROUTES_PY = pathlib.Path("src/ghosttraffic/api/routes.py")
API_TS = pathlib.Path("ui/renderer/api.ts")
PROFILES_TSX = pathlib.Path("ui/renderer/components/Profiles.tsx")


def test_profiles_delete_endpoint_registered():
    src = ROUTES_PY.read_text(encoding="utf-8")
    assert '@router.post("/profiles/delete")' in src
    assert "def profiles_delete" in src


def test_profiles_delete_accepts_ids_list():
    src = ROUTES_PY.read_text(encoding="utf-8")
    assert "class ProfileDeleteIn" in src
    assert "ids: list[str]" in src
    assert "delete_all: bool" in src


def test_profiles_delete_handles_delete_all():
    src = ROUTES_PY.read_text(encoding="utf-8")
    # delete_all branch wipes every profile
    assert "if body.delete_all:" in src
    assert "sql_delete(Profile)" in src


def test_profiles_delete_rejects_invalid_uuids():
    """Garbage UUIDs are silently skipped, not errors."""
    src = ROUTES_PY.read_text(encoding="utf-8")
    assert "_uuid.UUID(sid)" in src
    assert "except (ValueError, TypeError):" in src


def test_api_client_has_profiles_delete():
    src = API_TS.read_text(encoding="utf-8")
    assert "profilesDelete:" in src
    assert "'/profiles/delete'" in src


def test_ui_has_select_all_checkbox():
    src = PROFILES_TSX.read_text(encoding="utf-8")
    assert "toggleAll" in src
    assert 'checked={allSelected}' in src


def test_ui_has_per_row_checkbox():
    src = PROFILES_TSX.read_text(encoding="utf-8")
    assert "toggleOne" in src
    assert "selected.has(p.id)" in src


def test_ui_has_delete_selected_button():
    src = PROFILES_TSX.read_text(encoding="utf-8")
    assert "doDeleteSelected" in src
    assert "Delete Selected" in src


def test_ui_has_delete_all_button_with_double_confirm():
    src = PROFILES_TSX.read_text(encoding="utf-8")
    assert "doDeleteAll" in src
    # Must ask twice before wiping everything
    assert src.count("confirm(") >= 3  # 1 for selected + 2 for delete-all


def test_ui_delete_api_called_with_body():
    src = PROFILES_TSX.read_text(encoding="utf-8")
    assert "api.profilesDelete({" in src
    assert "ids: Array.from(selected)" in src
    assert "delete_all: true" in src
