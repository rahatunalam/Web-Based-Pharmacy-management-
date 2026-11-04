from functools import wraps

from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden
from django.shortcuts import redirect
from django.utils.html import escape

READ = 'read'     # open the feature's pages (GET)
WRITE = 'write'   # also save / create / edit / delete (POST); includes read
RW = (READ, WRITE)

# Every feature a role can be given: (key, label, landing url name, group, levels it supports)
FEATURES = [
    ('dashboard',             'Dashboard',             'dashboard',             'Admin', (READ,)),
    ('salesman',              'Add Salesman',          'add_salesman',          'Admin', RW),
    ('company',               'Add/Edit Company',      'add_edit_company',      'Admin', RW),
    ('medicine_type',         'Medicine Type',         'medicine_types',        'Admin', RW),
    ('pro_customer',          'Pro Customers',         'pro_customer',          'Admin', RW),
    ('pro_customer_report',   'Customer Report',       'pro_customer_report',   'Admin', (READ,)),
    ('edit_medicine',         'Edit Medicines',        'edit_medicine',         'Admin', RW),
    ('edit_invoice_medicine', 'Edit Invoice Medicine', 'edit_invoice_medicine', 'Admin', RW),
    ('sales_report',          'Sales Report',          'sales_report',          'Admin', (READ,)),
    ('sales_history',         'Sales History',         'sales_history',         'Admin', (READ,)),
    ('set_short_quantity',    'Set Short Quantity',    'short_medicine',        'Admin', (WRITE,)),
    ('short_order',           'Create Order',          'short_order_list',      'Admin', RW),
    ('sale_medicines',        'Sale Medicines',        'sale_medicines',        'Sales', RW),
    ('wholesale',             'Wholesale',             'wholesale',             'Sales', RW),
    ('pro_customer_sale',     'Pro Customer Sale',     'pro_customer_sale',     'Sales', RW),
    ('update_medicine',       'Buy Medicine',          'update_medicine',       'Sales', RW),
    ('medicine_list',         'Medicine List',         'medicine_list',         'Sales', (READ,)),
    ('short_medicine',        'Short Medicine',        'short_medicine',        'Sales', (READ,)),
]
FEATURE_KEYS = [key for key, *_ in FEATURES]
FEATURE_LEVELS = {key: levels for key, _label, _url, _group, levels in FEATURES}
FEATURE_LABELS = {key: label for key, label, *_ in FEATURES}

# Users without a role keep the access salesmen always had
DEFAULT_SALESMAN_ACCESS = {
    'sale_medicines': WRITE, 'wholesale': WRITE, 'pro_customer_sale': WRITE,
    'update_medicine': WRITE, 'medicine_list': READ, 'short_medicine': READ,
}


def user_access(user):
    """{feature key: 'read' | 'write'} for the user. Superusers (admin) get write on everything."""
    if not user or not user.is_authenticated:
        return {}
    if user.is_superuser:
        return {key: max(FEATURE_LEVELS[key], key=RW.index) for key in FEATURE_KEYS}
    user_role = getattr(user, 'user_role', None)
    if user_role is None:
        return dict(DEFAULT_SALESMAN_ACCESS)
    permissions = user_role.role.permissions or {}
    if isinstance(permissions, list):            # roles saved before read/write existed
        permissions = {key: WRITE for key in permissions}
    return {key: level for key, level in permissions.items() if key in FEATURE_LEVELS and level in RW}


def user_features(user):
    """Feature keys the user can open (read or write)."""
    return set(user_access(user))


def user_write_features(user):
    """Feature keys the user can change data in."""
    return {key for key, level in user_access(user).items() if level == WRITE}


def home_url_name(user):
    """First page the user is allowed to open, used after login / on denied access."""
    features = user_features(user)
    for key, _label, url_name, _group, _levels in FEATURES:
        if key in features:
            return url_name
    return None


def feature_required(*keys):
    """Allow the view when the user has any of the given features.
    Opening a page (GET) needs read or write; saving (POST) needs write."""
    def decorator(view):
        @wraps(view)
        @login_required
        def wrapper(request, *args, **kwargs):
            access = user_access(request.user)
            needs_write = request.method not in ('GET', 'HEAD', 'OPTIONS')
            if any(key in access and (not needs_write or access[key] == WRITE) for key in keys):
                return view(request, *args, **kwargs)
            if needs_write and any(key in access for key in keys):
                return _read_only_response(keys)
            home = home_url_name(request.user)
            if home and request.method == 'GET' and not _is_ajax(request):
                return redirect(f'pharmacy:{home}')
            return HttpResponseForbidden('You do not have permission to use this feature.')
        return wrapper
    return decorator


def superuser_required(view):
    @wraps(view)
    @login_required
    def wrapper(request, *args, **kwargs):
        if not request.user.is_superuser:
            return HttpResponseForbidden('Only the admin can manage roles.')
        return view(request, *args, **kwargs)
    return wrapper


def _read_only_response(keys):
    label = escape(FEATURE_LABELS[keys[0]])
    return HttpResponseForbidden(
        '<div style="font-family:Inter,Arial,sans-serif; max-width:460px; margin:80px auto; padding:28px;'
        ' border:1px solid #DEE7E4; border-radius:16px; text-align:center; color:#152826;">'
        '<h2 style="margin:0 0 8px;">View-only access</h2>'
        f'<p style="color:#5C6F6C;">Your role can view <b>{label}</b> but cannot save changes. '
        'Ask the admin for write access.</p>'
        '<a href="javascript:history.back()" style="color:#0E8074; font-weight:700;">← Go back</a></div>'
    )


def _is_ajax(request):
    return request.headers.get('x-requested-with') == 'XMLHttpRequest'
