"""Helpers for participation-profile document and section aggregation."""


def normalize_section_name(value):
    """Normalize configured section labels using the capture form's fallback."""
    return str(value or "General").strip() or "General"


def profile_sections(profiles):
    """Return the set union of section labels assigned through profiles."""
    sections = set()
    for profile in profiles or []:
        for section in getattr(profile, "secciones_json", None) or []:
            sections.add(normalize_section_name(section))
    return sections


def aggregate_templates(legacy_templates, profiles):
    """Combine legacy role templates and profile templates without duplicates."""
    templates_by_id = {}
    for template in legacy_templates or []:
        templates_by_id[template.id] = template
    for profile in profiles or []:
        for template in getattr(profile, "plantillas", None) or []:
            templates_by_id[template.id] = template
    return list(templates_by_id.values())


def filter_fields_by_sections(fields, sections):
    """Keep fields whose existing section value belongs to the assigned profiles."""
    allowed = set(sections or [])
    return [
        field for field in fields
        if normalize_section_name((getattr(field, "configuracion_json", None) or {}).get("section")) in allowed
    ]
