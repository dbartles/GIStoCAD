"""CAD layer lineweights, expressed in hundredths of a millimetre."""

# Valid DXF R2010 lineweights; zero is a CAD hairline, not zero-sized geometry.
VALID_LINEWEIGHTS = (0, 5, 9, 13, 15, 18, 20, 25, 30, 35, 40, 50,
                     53, 60, 70, 80, 90, 100, 106, 120, 140, 158, 200, 211)
LINEWEIGHT_CATEGORIES = ('active', 'private', 'abandoned', 'labels')
CAD_DEFAULT = 'cad_default'


def validate_lineweights(settings, override=False):
    """Return errors; None means CAD default globally or inheritance per asset."""
    if settings is None:
        return []
    if not isinstance(settings, dict):
        return ['Lineweights must be an object.']
    errors = []
    for key, value in settings.items():
        if key not in LINEWEIGHT_CATEGORIES:
            errors.append(f'Unknown lineweight category: {key}.')
        elif value is None or (override and value == CAD_DEFAULT):
            continue
        elif isinstance(value, bool) or not isinstance(value, int) or value not in VALID_LINEWEIGHTS:
            errors.append(f'Invalid {key} lineweight: {value!r}.')
    return errors


def resolve_lineweight(global_settings, override_settings, category):
    """Return a DXF lineweight or None for the CAD default."""
    value = (override_settings or {}).get(category)
    if value == CAD_DEFAULT:
        return None
    if value is not None:
        return value
    return (global_settings or {}).get(category)
