from .permissions import FEATURE_LEVELS, READ, WRITE, user_access


def features(request):
    """Expose the logged-in user's access to every template (used by the sidebar)."""
    access = user_access(getattr(request, 'user', None))
    return {
        'features': set(access),
        'write_features': {key for key, level in access.items() if level == WRITE},
        # Features the role could write in but only has read access to
        'read_only_features': {key for key, level in access.items()
                               if level == READ and WRITE in FEATURE_LEVELS[key]},
    }
