from .permissions import can_view, can_do, DEFAULT_MENU_LEVELS


def user_permissions(request):
    """
    Menyediakan helper permission di semua template Django.
    """
    if not request.user.is_authenticated:
        return {'can_view': lambda key: False, 'can_do': lambda key, act: False}

    user = request.user
    perms = {}
    for key in DEFAULT_MENU_LEVELS.keys():
        perms[key] = can_view(user, key)

    return {
        'user_perms': perms,
        'can_view_menu': lambda key: can_view(user, key),
        'can_do_action': lambda key, act: can_do(user, key, act),
    }
