from django import template

register = template.Library()


@register.filter
def dictget(mapping, key):
    """{{ some_dict|dictget:key }} — None when the value isn't a dict or the key is missing."""
    return mapping.get(key) if isinstance(mapping, dict) else None
