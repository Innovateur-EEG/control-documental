"""Regression tests for participation-profile aggregation helpers."""

from types import SimpleNamespace

from app.utils.perfiles import (
    aggregate_templates,
    filter_fields_by_sections,
    normalize_section_name,
    profile_sections,
)


def test_profile_sections_are_aggregated_as_a_set_union():
    profiles = [
        SimpleNamespace(secciones_json=["A", "B", "F", "G"]),
        SimpleNamespace(secciones_json=["B", "C", "D", "G"]),
    ]
    assert profile_sections(profiles) == {"A", "B", "C", "D", "F", "G"}


def test_empty_or_missing_section_uses_general_fallback():
    assert normalize_section_name(None) == "General"
    assert normalize_section_name("  ") == "General"
    assert profile_sections([SimpleNamespace(secciones_json=[None, " A "])]) == {"General", "A"}


def test_fields_are_filtered_by_existing_section_values():
    fields = [
        SimpleNamespace(configuracion_json={"section": "A"}),
        SimpleNamespace(configuracion_json={"section": "B"}),
        SimpleNamespace(configuracion_json={}),
    ]
    assert filter_fields_by_sections(fields, {"A", "General"}) == [fields[0], fields[2]]


def test_legacy_and_profile_templates_are_aggregated_without_duplicates():
    legacy = SimpleNamespace(id=1)
    shared = SimpleNamespace(id=2)
    profile_only = SimpleNamespace(id=3)
    profiles = [
        SimpleNamespace(plantillas=[shared, profile_only]),
        SimpleNamespace(plantillas=[shared]),
    ]
    result = aggregate_templates([legacy, shared], profiles)
    assert {template.id for template in result} == {1, 2, 3}
    assert len(result) == 3
