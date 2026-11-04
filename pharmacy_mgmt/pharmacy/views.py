from decimal import Decimal, InvalidOperation
from itertools import groupby
import zoneinfo

import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from django.http import HttpResponse, HttpResponseForbidden

from django.http import JsonResponse
from django.shortcuts import render,redirect,get_object_or_404
from django.urls import reverse
from django.contrib.auth import authenticate,login,logout
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Q, Max, Sum,Count,F
from django.db.models.functions import TruncMonth,TruncYear
from django.template import context
from django.utils import timezone
from django.contrib.auth.models import User
from django.contrib import messages
from .forms import LoginForm
from .models import Medicine,Sale,Wholesale,Purchase,ProCustomer,ProCustomerSale,Company,Invoice,Role,UserRole,ShortMedicineSetting,PurchaseOrder,PurchaseOrderItem,MedicineType,SaleInvoice
from .permissions import FEATURES,FEATURE_KEYS,READ,WRITE,feature_required,superuser_required,user_features,user_write_features,home_url_name
from datetime import timedelta,date
import calendar
import json

# Create your views here.
# Login view
def login_view(request):
    form = LoginForm()

    if request.method == "POST":
        username = request.POST.get('username')
        password = request.POST.get('password')
        user = authenticate(request,username=username,password=password)

        if user is not None:
            login(request,user)

            # Admin lands on the dashboard, everyone else on their first permitted page
            home = home_url_name(user)
            if home:
                return redirect(f'pharmacy:{home}')
            logout(request)
            return render(request, "pharmacy/login.html", {"error": "Your role has no features assigned. Contact the admin."})
        
        return render( request,"pharmacy/login.html",{"error": "Invalid username or password"})
        
    return render(request, 'pharmacy/login.html')

@feature_required('dashboard')
def dashboard(request):
    # ── KPI Cards ──────────────────────────────────────────

    # Total revenue from all sales (final price after discount)
    total_sales = float(Sale.objects.aggregate(total=Sum('final_price'))['total'] or 0
)
    # Total stock value (quantity × price per unit for every medicine)
    total_stock_value = float(Medicine.objects.aggregate(total=Sum(F('quantity')*F('price_per_unit')))['total'] or 0)

    # Net profit = revenue - stock cost
    net_profit = total_sales - total_stock_value

    # Count medicines at or below the admin's short quantity
    short_qty = ShortMedicineSetting.get().short_quantity
    low_stock_count = Medicine.objects.filter(quantity__lte=short_qty).count()

    # ── Donut Chart — stock distribution by medicine ────────
    # Groups sold quantity by medicine name
    distribution_qs = Sale.objects.values('medicine__name').annotate(units=Sum('quantity_sold')).order_by('-units')[:6]

    distribution_chart = {
        'labels': [row['medicine__name'] for row in distribution_qs],
        'values': [row['units'] for row in distribution_qs],
    }

    # ── Bar Chart — monthly sale quantity ───────────────────
    monthly_sales_qs = Sale.objects.annotate(month=TruncMonth('sold_at')).values('month').annotate(units=Sum('quantity_sold')).order_by('month')
    monthly_chart={
        'labels': [row['month'].strftime('%b %Y') for row in monthly_sales_qs],
        'values': [row['units'] for row in monthly_sales_qs],
    }

    # ── Line Chart — yearly revenue trend ──────────────────
    yearly_qs = Sale.objects.annotate(year=TruncYear('sold_at')).values('year').annotate(revenue=Sum('final_price')).order_by('year')
    yearly_chart = {
        'labels': [row['year'].strftime('%Y') for row in yearly_qs],
        'values': [float(row['revenue']) for row in yearly_qs],
    }

    # ── Low stock medicines for the alert card ──────────────
    low_stock_items = Medicine.objects.filter(quantity__lte=short_qty).order_by('quantity')

    # ── Top selling medicines ───────────────────────────────
    top_medicines = Sale.objects.values('medicine__name').annotate(units=Sum('quantity_sold')).order_by('-units')[:5]

    context = {
        'total_sales':       total_sales,
        'total_stock_value': total_stock_value,
        'net_profit':        net_profit,
        'low_stock_count':   low_stock_count,
        'low_stock_items':   low_stock_items,
        'top_medicines':     top_medicines,

        # Serialize to JSON so Chart.js can read them in the template
        'distribution_chart': json.dumps(distribution_chart),
        'monthly_chart':      json.dumps(monthly_chart),
        'yearly_chart':       json.dumps(yearly_chart),
    }
    return render(request,'pharmacy/index.html',context)

# Logout view
def logout_view(request):
    logout(request)
    return redirect('pharmacy:login') # redirct to login function

# Add Medicine
@login_required
def add_medicine(request):
    """Add Medicine was replaced by Buy Medicine; old links land on the Buy Medicine form."""
    return redirect('pharmacy:buy_medicine_new')

@login_required
def get_companies(request):
    companies = Company.objects.all().order_by('company')
    return JsonResponse({
        'companies': [{'id': c.pk, 'name': c.company, 'discount': str(c.discount_price)} for c in companies]
    })

"""@login_required
def add_company_ajax(request):
    if request.method != 'POST':
        return JsonResponse({'success':False,'error': 'Invalid request.'})
    name = request.POST.get('company_name','').strip()
    discount_raw = request.POST.get('discount', '0').strip() or '0'
    if not name:
        return JsonResponse({'success': False, 'error': 'Company name is required.'})

    try:
        discount = Decimal(discount_raw)
    except InvalidOperation:
        return JsonResponse({'success': False, 'error': 'Discount must be a valid number.'})

    if discount < 0 or discount > 100:
        return JsonResponse({'success': False, 'error': 'Discount must be between 0 and 100.'})

    company = Company.objects.filter(company__iexact=name).first()

    if company:
        # Company already exists: update its discount to the newly entered value
        company.discount_price = discount
        company.save()
    else:
        company = Company.objects.create(company=name, discount_price=discount)

    return JsonResponse({'success': True, 'id': company.pk, 'name': company.company,'discount': str(company.discount_price),})"""

@feature_required('company')
def add_edit_company(request):
    error =None
    success = None

    if request.method == 'POST':
        name     = request.POST.get('company_name', '').strip()
        discount = request.POST.get('discount', '0').strip()

        if not name:
            error = 'Company name is required.'
        else:
            try:
                discount = float(discount)
                if discount < 0 or discount > 100:
                    error = 'Discount must be between 0 and 100.'
                elif Company.objects.filter(company__iexact=name).exists():
                    error = f"'{name}' is already registered."
                else:
                    Company.objects.create(
                        company=name,
                        discount_price=discount,
                    )
                    success = f"'{name}' added successfully."
            except ValueError:
                error = 'Discount must be a valid number.'

    companies = Company.objects.all().order_by('company')
    return render(request, 'pharmacy/add-company.html', {
        'companies': companies,
        'error':     error,
        'success':   success,
    })

@feature_required('company')
def edit_company_save(request, pk):
    company = get_object_or_404(Company,pk=pk)

    if request.method == 'POST':
        name = request.POST.get('company_name', '').strip()
        discount = request.POST.get('discount', '0').strip()
        errors = []
        if not name:
            errors.append('Company name is required.')
        try:
            discount = float(discount)
            if discount < 0 or discount > 100:
                errors.append('Discount must be between 0 and 100.')
        except ValueError:
            errors.append('Discount must be a valid number.')

        if errors:
            companies = Company.objects.all().order_by('company')
            return render(request, 'pharmacy/add-company.html', {
                'companies':  companies,
                'editing_pk': pk,
                'edit_errors': errors,
            })
        
        company.company        = name
        company.discount_price = discount
        company.save()

        return redirect('pharmacy:add_edit_company') 
    
    return redirect('pharmacy:add_edit_company') 

@feature_required('company')
def delete_company(request, pk):
    if request.method == 'POST':
        get_object_or_404(Company, pk=pk).delete()
    return redirect('pharmacy:add_edit_company')

@feature_required('edit_medicine')
def edit_medicine(request):
    
    search = request.GET.get('search', '').strip()
    #invoice = request.GET.get('invoice', '').strip()

    medicines = Medicine.objects.all().order_by('id')

    if search:
        medicines = medicines.filter(name__icontains=search)

    return render(request, 'pharmacy/edit-medicine.html', {
        'medicines': medicines,
        'search': search,
        'medicine_types': MedicineType.objects.all(),
    })

@feature_required('edit_medicine')
def edit_medicine_save(request,pk):
    medicine = get_object_or_404(Medicine, pk=pk)
    if request.method == 'POST':
        name = request.POST.get('name','').strip()
        company = request.POST.get('company','').strip()
        product_type = request.POST.get('product_type','').strip()
        price = request.POST.get('price','').strip()            # sale price
        buy_price = request.POST.get('buy_price','').strip()

        errors = []

        if not name :
            errors.append('Producct name is required.')
        if not company:
            errors.append('Company name is required')
        if not MedicineType.objects.filter(name=product_type).exists():
            errors.append('Select a medicine type.')

        parsed_price = None
        try:
            parsed_price=float(price)
        except(ValueError,TypeError):
            errors.append('Price must be a vlaid number.')

        parsed_buy = None
        try:
            parsed_buy = float(buy_price)
        except(ValueError,TypeError):
            errors.append('Buy price must be a valid number.')

        if errors:
            # Re-render the list with the inline form open
            search    = request.GET.get('search', '').strip()
            medicines = Medicine.objects.all().order_by('name')
            return render(request, 'pharmacy/edit-medicine.html', {
                'medicines':    medicines,
                'search':       search,
                'medicine_types': MedicineType.objects.all(),
                'editing_pk':   pk,
                'edit_errors':  errors,
                'edit_values': {
                    'name':     name,
                    'company':  company,
                    'product_type': product_type,
                    'price':    price,
                    'buy_price': buy_price,
                },
            })
        medicine.name = name
        medicine.company = company
        medicine.product_type = product_type
        medicine.price_per_unit = parsed_price
        medicine.buy_price = parsed_buy
        medicine.total_price = round(parsed_buy*medicine.quantity,2)   # stock value at buy price
        medicine.save()

        return redirect(
            f"{request.build_absolute_uri('/')[:-1]}"
            f"/edit-medicine/?search={name}"
        )
    
    return redirect('pharmacy:edit_medicine')

@feature_required('edit_medicine')
def delete_med(request,pk):
    if request.method == 'POST':
        medicine = get_object_or_404(Medicine, pk=pk)
        #purchase = get_object_or_404(Purchase, pk=pk)
        medicine.delete()
    return redirect('pharmacy:edit_medicine')

@feature_required('edit_invoice_medicine')
def edit_invoice_medicine(request):
    """Same invoice list as Buy Medicine; View opens the invoice where it can be edited."""
    return _invoice_list(request, edit_mode=True)


def _salesman_context(**extra):
    return {
        'salesmen': User.objects.filter(is_superuser=False, is_active=True).select_related('user_role__role'),
        'roles': Role.objects.order_by('name'),
        **extra,
    }

@feature_required('salesman')
def add_salesman(request):

    if request.method == 'POST':
        salesman_name = request.POST.get('salesman_name', '').strip()
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '').strip()
        role_id = request.POST.get('role', '').strip()

        # Check if username already exists
        if User.objects.filter(username=username).exists():
            return render(request, 'pharmacy/add-salesman.html', _salesman_context(
                error=f"Username '{username}' already exists. Choose a different one.",
            ))

        # Create the salesman as a regular Django user
        user = User.objects.create_user(
            username=username,
            password=password,
            first_name=salesman_name,
            is_staff=False,
            is_superuser=False,
        )
        # No role selected → default salesman access
        role = Role.objects.filter(pk=role_id).first() if role_id.isdigit() else None
        if role:
            UserRole.objects.create(user=user, role=role)

        return render(request, 'pharmacy/add-salesman.html', _salesman_context(
            success=f"Salesman '{salesman_name}' added successfully!",
        ))

    return render(request, 'pharmacy/add-salesman.html', _salesman_context(
        editing_pk=int(request.GET['edit']) if request.GET.get('edit', '').isdigit() else None,
    ))


@feature_required('salesman')
def edit_salesman(request, pk):
    """Change a salesman's name, username, role, and (if given) password."""
    user = get_object_or_404(User, pk=pk, is_superuser=False)
    if request.method != 'POST':
        return redirect(f"{reverse('pharmacy:add_salesman')}?edit={pk}")

    name = request.POST.get('salesman_name', '').strip()
    username = request.POST.get('username', '').strip()
    password = request.POST.get('password', '').strip()
    role_id = request.POST.get('role', '').strip()

    error = None
    if not username:
        error = 'Username is required.'
    elif User.objects.filter(username=username).exclude(pk=pk).exists():
        error = f"Username '{username}' already exists. Choose a different one."
    if error:
        return render(request, 'pharmacy/add-salesman.html', _salesman_context(
            editing_pk=pk, edit_error=error,
            edit_values={'salesman_name': name, 'username': username, 'role': role_id},
        ))

    user.first_name = name
    user.username = username
    if password:
        user.set_password(password)
    user.save()
    # No role selected → default salesman access
    role = Role.objects.filter(pk=role_id).first() if role_id.isdigit() else None
    if role:
        UserRole.objects.update_or_create(user=user, defaults={'role': role})
    else:
        UserRole.objects.filter(user=user).delete()
    messages.success(request, f"Salesman '{name or username}' updated.")
    return redirect('pharmacy:add_salesman')


@feature_required('salesman')
def delete_salesman(request, pk):
    if request.method == 'POST':
        # Never let a role user delete the admin account
        user = get_object_or_404(User, pk=pk, is_superuser=False)
        user.delete()
    return redirect('pharmacy:add_salesman')

# Retail (Sale Medicines), pro customer and wholesale sales share these views; `kind` picks the variant.
_SALE_PAGES = {
    SaleInvoice.RETAIL: {
        'feature': 'sale_medicines', 'list': 'pharmacy:sale_medicines', 'new': 'pharmacy:sale_medicines_new',
        'detail': 'pharmacy:sale_invoice_detail', 'print': 'pharmacy:sale_invoice_print',
        'title': 'Sale Medicines', 'button': '＋ Sale Medicine', 'prefix': 'SL', 'sale_type': 'Retail Sale',
        'template': 'pharmacy/sale-medicine.html', 'row_model': Sale},
    SaleInvoice.PRO: {
        'feature': 'pro_customer_sale', 'list': 'pharmacy:pro_customer_sale', 'new': 'pharmacy:pro_customer_sale_new',
        'detail': 'pharmacy:pro_sale_invoice_detail', 'print': 'pharmacy:pro_sale_invoice_print',
        'title': 'Pro Customer Sale', 'button': '＋ Pro Customer Sale', 'prefix': 'PRO', 'sale_type': 'Pro Customer Sale',
        'template': 'pharmacy/pro-customer-sale.html', 'row_model': ProCustomerSale},
    SaleInvoice.WHOLESALE: {
        'feature': 'wholesale', 'list': 'pharmacy:wholesale', 'new': 'pharmacy:wholesale_new',
        'detail': 'pharmacy:wholesale_invoice_detail', 'print': 'pharmacy:wholesale_invoice_print',
        'title': 'Wholesale', 'button': '＋ Wholesale', 'prefix': 'WS', 'sale_type': 'Wholesale',
        'template': 'pharmacy/wholesale.html', 'row_model': Wholesale},
}
_HISTORY_PAGES = {'list': 'pharmacy:sales_history', 'title': 'Sales History'}


def _sale_receipt(invoice, source=None, back_url=None):
    """Session data for receipt.html built from a sale invoice."""
    sold_at = timezone.localtime(invoice.created_at)
    salesman = invoice.salesman
    pro = invoice.pro_customer
    return {
        'sale_type':   _SALE_PAGES[invoice.kind]['sale_type'],
        'source':      source,
        'back_url':    back_url,
        'invoice_no':  invoice.invoice_no,
        'sold_at':     sold_at.strftime('%d %b %Y  %I:%M %p'),
        'salesman':    (salesman.get_full_name() or salesman.username) if salesman else '—',
        'buyer':       invoice.customer_name or None,
        'buyer_phone': pro.phone_number if pro else None,
        'items': [{
            'name':  s.medicine.name,
            'type':  s.medicine.product_type,
            'qty':   s.quantity_sold,
            'price': float(s.price_per_unit),
            'total': float(s.item_total),
        } for s in invoice.lines],
        'subtotal':    float(invoice.subtotal),
        'discount':    float(invoice.discount),
        'final_price': float(invoice.final_price),
    }


def _sale_invoice_list(request, kind):
    """Sale invoices, today's by default. kind=None lists every kind (Sales History)."""
    pages = _SALE_PAGES[kind] if kind else _HISTORY_PAGES
    search = request.GET.get('search', '').strip()
    customer = request.GET.get('customer', '').strip()
    kind_filter = request.GET.get('type', '').strip() if kind is None else kind
    # Today's sales by default; an empty ?date= shows all dates
    day = request.GET.get('date', timezone.localdate().isoformat()).strip()

    invoices = (SaleInvoice.objects.select_related('salesman', 'pro_customer')
                .annotate(item_count=Count('items', distinct=True) + Count('pro_items', distinct=True)
                          + Count('wholesale_items', distinct=True))
                .order_by('-created_at', '-pk'))
    if kind_filter in _SALE_PAGES:
        invoices = invoices.filter(kind=kind_filter)
    if search:
        invoices = invoices.filter(invoice_no__icontains=search)
    if kind is None:
        if customer:
            invoices = invoices.filter(customer_name__icontains=customer)
    elif kind == SaleInvoice.PRO and customer.isdigit():
        invoices = invoices.filter(pro_customer_id=customer)
    elif customer == '__walkin__':
        invoices = invoices.filter(customer_name='')
    elif customer:
        invoices = invoices.filter(customer_name=customer)
    try:
        if day:
            invoices = invoices.filter(created_at__date=date.fromisoformat(day))
    except ValueError:
        day = ''
    invoices = list(invoices)
    for invoice in invoices:
        invoice.detail_url = reverse(_SALE_PAGES[invoice.kind]['detail'], args=[invoice.pk])
        invoice.kind_label = invoice.get_kind_display()

    if kind == SaleInvoice.PRO:
        customers = [(str(c.pk), c.name) for c in ProCustomer.objects.order_by('name')]
    elif kind:
        customers = [(n, n) for n in SaleInvoice.objects.filter(kind=kind).exclude(customer_name='')
                     .values_list('customer_name', flat=True).distinct().order_by('customer_name')]
    else:
        customers = []
    totals = {k: sum((i.final_price for i in invoices if i.kind == k), Decimal('0')) for k in _SALE_PAGES}
    return render(request, 'pharmacy/sale-invoice-list.html', {
        'pages': pages,
        'kind': kind,
        'history': kind is None,
        'kind_choices': SaleInvoice.KIND_CHOICES,
        'kind_filter': kind_filter,
        'invoices': invoices,
        'customers': customers,
        'search': search,
        'selected_customer': customer,
        'date': day,
        'is_today': day == timezone.localdate().isoformat(),
        'grand_total': sum(totals.values(), Decimal('0')),
        'totals': totals,
        'can_sell': bool(kind) and pages['feature'] in user_write_features(request.user),
    })


def _sell(request, kind):
    """Sale entry form: sells the added medicines as one invoice."""
    pages = _SALE_PAGES[kind]
    if request.method != 'POST':
        return render(request, pages['template'])

    should_print = request.POST.get('print', '0') == '1'
    discount_type, discount_value = _overall_discount_from_post(request.POST)
    if kind == SaleInvoice.WHOLESALE:
        # Wholesale discounts are per row only; there is no overall discount
        discount_type, discount_value = SaleInvoice.AMOUNT, Decimal('0')

    errors = []
    customer = None
    customer_name = request.POST.get('customer_name', '').strip()
    if kind == SaleInvoice.PRO:
        customer_id = request.POST.get('customer_id', '')
        customer = ProCustomer.objects.filter(pk=customer_id).first() if customer_id.isdigit() else None
        if not customer:
            errors.append('Please select a pro customer.')
        else:
            customer_name = customer.name
    elif kind == SaleInvoice.WHOLESALE:
        customer_name = request.POST.get('buyer_name', '').strip()
        if not customer_name:
            errors.append('Buyer name is required.')

    lines = []       # (medicine, quantity, price per unit, row discount ৳)
    requested = {}   # medicine pk -> quantity across rows, so stock is checked for the whole sale
    # Rows can be removed before selling, so row numbers may have gaps
    for i in range(int(request.POST.get('total_count', 0) or 0)):
        name = request.POST.get(f'sale_{i}_name', '').strip()
        product_type = request.POST.get(f'sale_{i}_type', '').strip()
        quantity = request.POST.get(f'sale_{i}_quantity', '').strip()
        if not name or not quantity.isdigit() or int(quantity) <= 0:
            continue
        quantity = int(quantity)
        medicines = Medicine.objects.filter(name__iexact=name)
        if product_type:
            medicines = medicines.filter(product_type__iexact=product_type)
        medicine = medicines.order_by('id').first()
        if not medicine:
            errors.append(f"Medicine '{name}' not found.")
            continue
        requested[medicine.pk] = requested.get(medicine.pk, 0) + quantity
        if medicine.quantity < requested[medicine.pk]:
            errors.append(f"Not enough stock for '{name}'. Available: {medicine.quantity}, "
                          f"Requested: {requested[medicine.pk]}")
            continue
        price, row_discount = medicine.price_per_unit, Decimal('0')
        if kind == SaleInvoice.WHOLESALE:
            # Wholesale may set its own price per unit and a discount % per row
            price = _to_decimal(request.POST.get(f'sale_{i}_price')) or medicine.price_per_unit
            pct = min(_to_decimal(request.POST.get(f'sale_{i}_discount'), Decimal('0')), Decimal('100'))
            row_discount = (price * quantity * pct / 100).quantize(Decimal('0.01'))
        lines.append((medicine, quantity, price, row_discount))

    if not lines and not errors:
        errors.append('Add at least one medicine before selling.')
    if errors:
        return render(request, pages['template'], {'errors': errors})

    subtotal = sum((price * qty for _m, qty, price, _d in lines), Decimal('0'))
    # Wholesale rows can carry their own discount; the overall discount applies to what's left
    product_discount = sum((d for *_rest, d in lines), Decimal('0'))
    base = subtotal - product_discount
    if discount_type == SaleInvoice.PERCENT:
        overall = base * discount_value / 100
    else:
        overall = discount_value
    discount = product_discount + min(overall, base).quantize(Decimal('0.01'))
    final_price = subtotal - discount

    with transaction.atomic():
        invoice = SaleInvoice.objects.create(
            invoice_no=SaleInvoice.next_invoice_no(pages['prefix']),
            kind=kind,
            customer_name=customer_name,
            pro_customer=customer,
            salesman=request.user,
            discount_type=discount_type,
            discount_value=discount_value,
            subtotal=subtotal,
            discount=discount,
            final_price=final_price,
        )
        for medicine, quantity, price, row_discount in lines:
            # Rows keep the sale totals too; a wholesale row's item_total is after its own discount, as before
            row = dict(medicine=medicine, salesman=request.user, quantity_sold=quantity, price_per_unit=price,
                       item_total=price * quantity - row_discount,
                       subtotal=subtotal, discount=discount, final_price=final_price, invoice=invoice)
            if kind == SaleInvoice.PRO:
                row['customer'] = customer
            elif kind == SaleInvoice.WHOLESALE:
                row['buyer_name'] = customer_name
            pages['row_model'].objects.create(**row)
            Medicine.objects.filter(pk=medicine.pk).update(quantity=F('quantity') - quantity)

    if should_print:
        request.session['last_receipt'] = _sale_receipt(invoice, back_url=reverse(pages['new']))
        return redirect('pharmacy:receipt')
    messages.success(request, f"Sale {invoice.invoice_no} saved: ৳{final_price:.2f}.")
    return redirect(pages['new'])


def _sale_invoice_detail(request, pk, kind):
    invoice = get_object_or_404(SaleInvoice.objects.select_related('salesman', 'pro_customer'), pk=pk, kind=kind)
    from_history = request.GET.get('from') == 'history'
    items = list(invoice.lines)
    # Wholesale rows store their total after their own discount
    product_discount = sum((s.price_per_unit * s.quantity_sold - s.item_total for s in items), Decimal('0'))
    for s in items:
        s.row_discount = s.price_per_unit * s.quantity_sold - s.item_total
    return render(request, 'pharmacy/sale-invoice.html', {
        'pages': _HISTORY_PAGES if from_history else _SALE_PAGES[kind],
        'print_url': reverse(_SALE_PAGES[kind]['print'], args=[pk]) + ('?from=history' if from_history else ''),
        'invoice': invoice,
        'items': items,
        'product_discount': product_discount,
        'overall_discount': invoice.discount - product_discount,
    })


def _sale_invoice_print(request, pk, kind):
    invoice = get_object_or_404(SaleInvoice, pk=pk, kind=kind)
    back_url = reverse(_SALE_PAGES[kind]['detail'], args=[pk])
    if request.GET.get('from') == 'history':
        back_url += '?from=history'
    request.session['last_receipt'] = _sale_receipt(invoice, back_url=back_url)
    return redirect('pharmacy:receipt')


# Sales History / Sales Report users can open any sale invoice from their lists
@feature_required('sale_medicines')
def sale_medicines(request):
    return _sale_invoice_list(request, SaleInvoice.RETAIL)


@feature_required('sale_medicines')
def sale_medicines_new(request):
    return _sell(request, SaleInvoice.RETAIL)


@feature_required('sale_medicines', 'sales_history', 'sales_report')
def sale_invoice_detail(request, pk):
    return _sale_invoice_detail(request, pk, SaleInvoice.RETAIL)


@feature_required('sale_medicines', 'sales_history', 'sales_report')
def sale_invoice_print(request, pk):
    return _sale_invoice_print(request, pk, SaleInvoice.RETAIL)


@feature_required('pro_customer_sale')
def pro_customer_sale(request):
    return _sale_invoice_list(request, SaleInvoice.PRO)


@feature_required('pro_customer_sale')
def pro_customer_sale_new(request):
    return _sell(request, SaleInvoice.PRO)


@feature_required('pro_customer_sale', 'sales_history', 'sales_report')
def pro_sale_invoice_detail(request, pk):
    return _sale_invoice_detail(request, pk, SaleInvoice.PRO)


@feature_required('pro_customer_sale', 'sales_history', 'sales_report')
def pro_sale_invoice_print(request, pk):
    return _sale_invoice_print(request, pk, SaleInvoice.PRO)


@feature_required('wholesale')
def wholesale(request):
    return _sale_invoice_list(request, SaleInvoice.WHOLESALE)


@feature_required('wholesale')
def wholesale_new(request):
    return _sell(request, SaleInvoice.WHOLESALE)


@feature_required('wholesale', 'sales_history', 'sales_report')
def wholesale_invoice_detail(request, pk):
    return _sale_invoice_detail(request, pk, SaleInvoice.WHOLESALE)


@feature_required('wholesale', 'sales_history', 'sales_report')
def wholesale_invoice_print(request, pk):
    return _sale_invoice_print(request, pk, SaleInvoice.WHOLESALE)


def _sales_totals(row_model, kind, **when):
    """{'amount', 'qty'} for one kind of sale in a period: the amount adds up invoices (each sale once),
    the quantity adds up item rows. `when` uses the rows' sold_at lookups."""
    invoice_when = {key.replace('sold_at', 'created_at', 1): value for key, value in when.items()}
    return {
        'amount': SaleInvoice.objects.filter(kind=kind, **invoice_when).aggregate(t=Sum('final_price'))['t'],
        'qty': row_model.objects.filter(**when).aggregate(q=Sum('quantity_sold'))['q'],
    }

@login_required
def medicine_search(request):
    query = request.GET.get('q','').strip()
    results = []

    if query:
        medicines = Medicine.objects.filter(name__icontains = query).values('name','product_type','quantity','price_per_unit','buy_price','company')[:8]

        for m in medicines:
            original_price = float(m['price_per_unit'])
            discount_price = None
            try:
                company_obj = Company.objects.get(company__iexact=m['company'])
                discount_pct = float(company_obj.discount_price)

                if discount_pct>0:
                    # discount_price stores a percentage e.g. 10 means 10% off
                    discount_amount = original_price * (discount_pct / 100)
                    discount_price  = round(original_price - discount_amount, 2)

            except Company.DoesNotExist:
                pass

            results.append({
                'name': m['name'],
                'product_type': m['product_type'],
                'quantity': m['quantity'],
                'price':         original_price,
                'buy_price':     float(m['buy_price'] or m['price_per_unit']),
                'company':       m['company'],
                'discount_price': discount_price,       # None if no discount
                'discount_pct':   discount_pct if discount_price else 0,
            })
    return JsonResponse({'results': results})

from django.http import JsonResponse

@login_required
def get_medicine_price(request):
    name = request.GET.get('name', '').strip()
    product_type = request.GET.get('type', '').strip()
    try:
        if product_type:
            medicine = Medicine.objects.get(
                name__iexact=name,
                product_type__iexact=product_type
            )
        else:
            # fallback — if no type sent, get the first match
            medicine = Medicine.objects.filter(
                name__iexact=name).first()
            if not medicine:
                return JsonResponse({'found': False})
        return JsonResponse({
            'found': True,
            'price': float(medicine.price_per_unit),
            'stock': medicine.quantity,
            'product_type': medicine.product_type,
        })
    except Medicine.DoesNotExist:
        return JsonResponse({'found': False})
    except Medicine.MultipleObjectsReturned:
        # Should not happen now, but safe fallback
        medicine = Medicine.objects.filter(
            name__iexact=name
        ).first()
        return JsonResponse({
            'found':        True,
            'price':        float(medicine.price_per_unit),
            'stock':        medicine.quantity,
            'product_type': medicine.product_type,
        })

@feature_required('wholesale')
def get_wholesale_price(request):
    name = request.GET.get('name', '').strip()
    product_type = request.GET.get('type', '').strip()
    try:
       # ✅ filter by both name AND type to get exactly one result
        if product_type:
            medicine = Medicine.objects.get(
                name__iexact=name,
                product_type__iexact=product_type
            )
        else:
            # fallback — if no type sent, get the first match
            medicine = Medicine.objects.filter(
                name__iexact=name).first()
            if not medicine:
                return JsonResponse({'found': False})
        return JsonResponse({
            'found': True,
            'price': float(medicine.price_per_unit),
            'stock': medicine.quantity,
            'product_type': medicine.product_type,
        })
    except Medicine.DoesNotExist:
        return JsonResponse({'found': False})
    except Medicine.MultipleObjectsReturned:
        # Should not happen now, but safe fallback
        medicine = Medicine.objects.filter(
            name__iexact=name
        ).first()
        return JsonResponse({
            'found':        True,
            'price':        float(medicine.price_per_unit),
            'stock':        medicine.quantity,
            'product_type': medicine.product_type,
        })
    
def _to_decimal(raw, default=None):
    try:
        value = Decimal(str(raw).strip())
    except (InvalidOperation, TypeError, ValueError):
        return default
    return value if value >= 0 else default


def _overall_discount_from_post(post):
    """(type, value) from the % / ৳ radio and the overall discount input."""
    kind = post.get('overall_discount_type')
    if kind not in (Invoice.PERCENT, Invoice.AMOUNT):
        kind = Invoice.PERCENT
    value = _to_decimal(post.get('overall_discount'), Decimal('0'))
    if kind == Invoice.PERCENT:
        value = min(value, Decimal('100'))
    return kind, value


def _next_buy_invoice_number():
    """Used when no invoice number is typed: INV + yyyymmdd + daily number, e.g. INV20261104001."""
    prefix = f"INV{timezone.localdate():%Y%m%d}"
    last = (Invoice.objects.filter(invoice_number__startswith=prefix)
            .order_by('-invoice_number').values_list('invoice_number', flat=True).first())
    number = int(last[len(prefix):]) + 1 if last and last[len(prefix):].isdigit() else 1
    return f"{prefix}{number:03d}"


@feature_required('update_medicine')
def update_medicine(request):
    """Buy Medicine: list of buy invoices."""
    return _invoice_list(request, edit_mode=False)


def _invoice_list(request, edit_mode):
    search = request.GET.get('search', '').strip()
    company = request.GET.get('company', '').strip()
    status = request.GET.get('status', '').strip()
    day = request.GET.get('date', '').strip()

    invoices = (Invoice.objects.select_related('company')
                .annotate(item_count=Count('purchases'),
                          total=Sum('purchases__total_cost'),
                          total_after=Sum('purchases__total_dis_price'))
                .filter(item_count__gt=0)
                .order_by('-created_at', '-pk'))
    if search:
        invoices = invoices.filter(invoice_number__icontains=search)
    if company.isdigit():
        invoices = invoices.filter(company_id=company)
    if status in (Invoice.PENDING, Invoice.PAID):
        invoices = invoices.filter(payment_status=status)
    try:
        if day:
            invoices = invoices.filter(created_at__date=date.fromisoformat(day))
    except ValueError:
        day = ''
    invoices = list(invoices)
    for invoice in invoices:
        invoice.payable = (invoice.total_after or 0) - invoice.overall_discount(invoice.total_after)

    return render(request, 'pharmacy/buy-medicine-list.html', {
        'invoices': invoices,
        'companies': Company.objects.filter(invoice__purchases__isnull=False).distinct().order_by('company'),
        'search': search,
        'selected_company': company,
        'status': status,
        'date': day,
        'grand_total': sum((i.payable for i in invoices), Decimal('0')),
        'pending_total': sum((i.payable for i in invoices if i.payment_status == Invoice.PENDING), Decimal('0')),
        'can_buy': not edit_mode and 'update_medicine' in user_write_features(request.user),
        'can_edit': 'edit_invoice_medicine' in user_write_features(request.user),
        'edit_mode': edit_mode,
        'list_url': reverse('pharmacy:edit_invoice_medicine' if edit_mode else 'pharmacy:update_medicine'),
    })


@feature_required('update_medicine')
def buy_medicine_new(request):
    """Buy Medicine entry form: adds stock and records the purchases under one invoice."""
    if request.method == 'POST':
        company_name = request.POST.get('company', '').strip()
        invoice_number = request.POST.get('invoice_number', '').strip()
        payment_status = request.POST.get('payment_status')
        if payment_status not in (Invoice.PENDING, Invoice.PAID):
            payment_status = Invoice.PENDING
        discount_type, discount_value = _overall_discount_from_post(request.POST)

        # Rows can be removed before saving, so row numbers may have gaps
        rows = []
        for i in range(int(request.POST.get('total_count', 0) or 0)):
            name = request.POST.get(f'medicine_{i}_name', '').strip()
            type_ = request.POST.get(f'medicine_{i}_type', '').strip()
            quantity = request.POST.get(f'medicine_{i}_quantity', '').strip()
            price = _to_decimal(request.POST.get(f'medicine_{i}_price'))
            if not (name and type_ and quantity.isdigit() and int(quantity) > 0 and price is not None):
                continue
            quantity = int(quantity)
            total = quantity * price
            discount = min(_to_decimal(request.POST.get(f'medicine_{i}_discount'), Decimal('0')), total)
            rows.append({
                'name': name, 'type': type_, 'quantity': quantity, 'price': price,
                'sale_price': _to_decimal(request.POST.get(f'medicine_{i}_sale_price')),
                'total': total, 'after_discount': total - discount,
            })

        if not company_name:
            messages.error(request, 'Select a company before saving.')
            return redirect('pharmacy:buy_medicine_new')
        if not rows:
            messages.error(request, 'Add at least one medicine before saving.')
            return redirect('pharmacy:buy_medicine_new')

        with transaction.atomic():
            company = (Company.objects.filter(company__iexact=company_name).first()
                       or Company.objects.create(company=company_name))
            invoice = None
            if invoice_number:
                invoice = Invoice.objects.filter(company=company, invoice_number__iexact=invoice_number).first()
            if invoice is None:
                invoice = Invoice.objects.create(
                    company=company,
                    invoice_number=invoice_number or _next_buy_invoice_number(),
                    created_by=request.user,
                )
            invoice.payment_status = payment_status
            # Adding rows to an existing invoice keeps its overall discount unless a new one is entered
            if discount_value or not invoice.discount_value:
                invoice.discount_type, invoice.discount_value = discount_type, discount_value
            invoice.save(update_fields=['payment_status', 'discount_type', 'discount_value'])

            for row in rows:
                medicine = Medicine.objects.filter(
                    name__iexact=row['name'], product_type__iexact=row['type']
                ).order_by('id').first()
                if medicine:
                    # Restock: add quantity, record the new buy price, keep the selling price unless a new one is given
                    medicine.quantity += row['quantity']
                    medicine.buy_price = row['price']
                    if row['sale_price'] is not None:
                        medicine.price_per_unit = row['sale_price']
                    medicine.total_price = (medicine.total_price or 0) + row['total']
                    medicine.company = company.company
                    medicine.save()
                else:
                    medicine = Medicine.objects.create(
                        name=row['name'],
                        company=company.company,
                        product_type=row['type'],
                        quantity=row['quantity'],
                        price_per_unit=row['sale_price'] if row['sale_price'] is not None else row['price'],
                        buy_price=row['price'],
                        total_price=row['total'],
                        total_dis_price=row['after_discount'],
                    )
                Purchase.objects.create(
                    medicine=medicine,
                    company=company.company,
                    quantity=row['quantity'],
                    price_per_unit=row['price'],
                    total_cost=row['total'],
                    total_dis_price=row['after_discount'],
                    invoice_number=invoice.invoice_number,
                    invoice=invoice,
                    added_by=request.user,
                )

        messages.success(request, f"Invoice {invoice.invoice_number} saved ({len(rows)} medicine{'s' if len(rows) != 1 else ''}).")
        return redirect('pharmacy:purchase_invoice_detail', pk=invoice.pk)

    return render(request, 'pharmacy/update-medicine.html', {'medicine_types': MedicineType.objects.all()})


@feature_required('update_medicine', 'edit_invoice_medicine')
def purchase_invoice_detail(request, pk):
    """Full buy invoice. Editing needs write access to Edit Invoice Medicine (admin always has it)."""
    invoice = get_object_or_404(Invoice.objects.select_related('company', 'created_by'), pk=pk)
    can_edit = 'edit_invoice_medicine' in user_write_features(request.user)
    from_edit = request.GET.get('from') == 'edit'

    if request.method == 'POST':
        if not can_edit:
            return HttpResponseForbidden('You can view this invoice but not edit it.')
        action = request.POST.get('action')

        if action == 'status':
            status = request.POST.get('payment_status')
            if status in (Invoice.PENDING, Invoice.PAID):
                invoice.payment_status = status
                invoice.save(update_fields=['payment_status'])
                messages.success(request, f"Payment status set to {invoice.get_payment_status_display()}.")

        elif action == 'discount':
            invoice.discount_type, invoice.discount_value = _overall_discount_from_post(request.POST)
            invoice.save(update_fields=['discount_type', 'discount_value'])
            messages.success(request, 'Overall discount updated.')

        elif action == 'save':
            number = request.POST.get('invoice_number', '').strip()
            errors = []
            with transaction.atomic():
                if number and number != invoice.invoice_number:
                    invoice.invoice_number = number
                    invoice.save(update_fields=['invoice_number'])
                    invoice.purchases.update(invoice_number=number)
                for purchase in invoice.purchases.select_related('medicine'):
                    qty = request.POST.get(f'qty_{purchase.pk}', '').strip()
                    price = _to_decimal(request.POST.get(f'price_{purchase.pk}'))
                    sale_price = _to_decimal(request.POST.get(f'sale_{purchase.pk}'))
                    discount = _to_decimal(request.POST.get(f'discount_{purchase.pk}'), Decimal('0'))
                    if not qty.isdigit() or price is None:
                        errors.append(purchase.medicine.name)
                        continue
                    qty = int(qty)
                    total = qty * price
                    discount = min(discount, total)
                    medicine = purchase.medicine
                    # Stock follows the corrected quantity
                    medicine.quantity = max(0, medicine.quantity + qty - purchase.quantity)
                    medicine.total_price = max(Decimal('0'), (medicine.total_price or 0) + total - purchase.total_cost)
                    latest = Purchase.objects.filter(medicine=medicine).order_by('-purchased_at', '-pk').first()
                    if latest and latest.pk == purchase.pk:
                        medicine.buy_price = price
                    if sale_price is not None:
                        medicine.price_per_unit = sale_price
                    medicine.save()
                    purchase.quantity = qty
                    purchase.price_per_unit = price
                    purchase.total_cost = total
                    purchase.total_dis_price = total - discount
                    purchase.save()
            if errors:
                messages.error(request, f"Not saved (invalid quantity or price): {', '.join(errors)}.")
            else:
                messages.success(request, f"Invoice {invoice.invoice_number} updated.")

        elif action == 'remove':
            purchase = get_object_or_404(Purchase, pk=request.POST.get('purchase_id'), invoice=invoice)
            with transaction.atomic():
                medicine = purchase.medicine
                medicine.quantity = max(0, medicine.quantity - purchase.quantity)
                medicine.total_price = max(Decimal('0'), (medicine.total_price or 0) - purchase.total_cost)
                medicine.save()
                purchase.delete()
            if not invoice.purchases.exists():
                messages.success(request, f"Invoice {invoice.invoice_number} has no medicines left and was removed.")
                invoice.delete()
                return redirect('pharmacy:edit_invoice_medicine' if from_edit else 'pharmacy:update_medicine')
            messages.success(request, f"Removed {medicine.name} from the invoice and reduced its stock.")

        detail_url = reverse('pharmacy:purchase_invoice_detail', args=[invoice.pk])
        return redirect(detail_url + ('?from=edit' if from_edit else ''))

    purchases = list(invoice.purchases.select_related('medicine').order_by('pk'))
    for p in purchases:
        p.discount = p.total_cost - p.total_dis_price
    total = sum((p.total_cost for p in purchases), Decimal('0'))
    subtotal = sum((p.total_dis_price for p in purchases), Decimal('0'))   # after product-wise discounts
    overall = invoice.overall_discount(subtotal)
    return render(request, 'pharmacy/purchase-invoice.html', {
        'invoice': invoice,
        'purchases': purchases,
        'total': total,
        'product_discount': total - subtotal,
        'overall_discount': overall,
        'total_after': subtotal - overall,
        'can_edit': can_edit,
        'back_url': reverse('pharmacy:edit_invoice_medicine' if from_edit else 'pharmacy:update_medicine'),
    })


@login_required
def receipt(request):
    data = request.session.pop('last_receipt',None)
    if not data:
        return redirect('pharmacy:sale_medicines')
    return render(request, 'pharmacy/receipt.html', {'receipt': data})

@login_required
def print_sale_receipt(request,sale_type,pk):
    """
    Fetches the sale record by pk, groups all items from the same
    transaction, builds the receipt dict, stores in session,
    then redirects to the existing receipt page.
    """
    if sale_type == 'retail':
        sale = get_object_or_404(Sale,pk=pk)
        if sale.invoice_id:
            request.session['last_receipt'] = _sale_receipt(sale.invoice, source='history')
            return redirect('pharmacy:receipt')

        # Group all items from the same transaction
        # Same transaction = same salesman, same subtotal,
        # same discount, same final_price, same date
        related = Sale.objects.filter(
            salesman=sale.salesman,
            subtotal=sale.subtotal,
            discount=sale.discount,
            final_price=sale.final_price,
            sold_at__date=sale.sold_at.date(),
        ).select_related('medicine')

        items = [{
            'name':  s.medicine.name,
            'type':  s.medicine.product_type,
            'qty':   s.quantity_sold,
            'price': float(s.price_per_unit),
            'total': float(s.item_total)
        }for s in related]

        request.session['last_receipt'] = {
            'sale_type':   'Retail Sale',
            'source':      'history',
            'invoice_no':  f"INV-{sale.sold_at.strftime('%Y%m%d-%H%M%S')}",
            'sold_at':     sale.sold_at.strftime('%d %b %Y  %I:%M %p'),
            'salesman':    sale.salesman.get_full_name() or sale.salesman.username,
            'buyer':       None,
            'items':       items,
            'subtotal':    float(sale.subtotal),
            'discount':    float(sale.discount),
            'final_price': float(sale.final_price),
        }

    elif sale_type == 'wholesale':
        sale = get_object_or_404(Wholesale,pk=pk)
        if sale.invoice_id:
            request.session['last_receipt'] = _sale_receipt(sale.invoice, source='history')
            return redirect('pharmacy:receipt')
        
        
        related = Wholesale.objects.filter(
            salesman=sale.salesman,
            buyer_name=sale.buyer_name,
            subtotal=sale.subtotal,
            discount=sale.discount,
            final_price=sale.final_price,
            sold_at__date=sale.sold_at.date(),
        ).select_related('medicine')
        
        items = [{
            'name':  s.medicine.name,
            'type':  s.medicine.product_type,
            'qty':   s.quantity_sold,
            'price': float(s.price_per_unit),
            'total': float(s.item_total)
        }for s in related]
        
        request.session['last_receipt'] = {
            'sale_type':   'Wholesale',
            'source':      'history',
            'invoice_no':  f"WHL-{sale.sold_at.strftime('%Y%m%d-%H%M%S')}",
            'sold_at':     sale.sold_at.strftime('%d %b %Y  %I:%M %p'),
            'salesman':    sale.salesman.get_full_name() or sale.salesman.username,
            'buyer':       sale.buyer_name,
            'items':       items,
            'subtotal':    float(sale.subtotal),
            'discount':    float(sale.discount),
            'final_price': float(sale.final_price),
        }

    elif sale_type == 'pro':
        sale = get_object_or_404(ProCustomerSale,pk=pk)
        if sale.invoice_id:
            request.session['last_receipt'] = _sale_receipt(sale.invoice, source='history')
            return redirect('pharmacy:receipt')
        
        
        related = ProCustomerSale.objects.filter(
            salesman=sale.salesman,
            customer=sale.customer,
            subtotal=sale.subtotal,
            discount=sale.discount,
            final_price=sale.final_price,
            sold_at__date=sale.sold_at.date(),
        ).select_related('medicine', 'customer')
        
        items = [{
            'name':  s.medicine.name,
            'type':  s.medicine.product_type,
            'qty':   s.quantity_sold,
            'price': float(s.price_per_unit),
            'total': float(s.item_total)
        }for s in related]
        
        request.session['last_receipt'] = {
            'sale_type':    'Pro Customer Sale',
            'source':      'history',
            'invoice_no':   f"PRO-{sale.sold_at.strftime('%Y%m%d-%H%M%S')}",
            'sold_at':      sale.sold_at.strftime('%d %b %Y  %I:%M %p'),
            'salesman':     sale.salesman.get_full_name() or sale.salesman.username,
            'buyer':        sale.customer.name,
            'buyer_phone':  sale.customer.phone_number,
            'items':        items,
            'subtotal':     float(sale.subtotal),
            'discount':     float(sale.discount),
            'final_price':  float(sale.final_price),
        }

    else:
        return redirect('pharmacy:sales_history')

    return redirect('pharmacy:receipt')


@feature_required('medicine_list')
def medicine_list(request):
    search = request.GET.get('search','').strip()
    company = request.GET.get('company','').strip()

    medicines = Medicine.objects.all()

    if search:
        medicines = medicines.filter(name__icontains=search)

    if company:
        medicines = medicines.filter(company__iexact=company)

    # Get unique company names for the dropdown filter
    companies = Medicine.objects.values_list(
        'company', flat=True
    ).distinct().order_by('company')

    return render(request, 'pharmacy/medicine-list.html', {
        'medicines': medicines,
        'companies': companies,
        'search': search,
        'selected_company': company,
    })

@login_required
def medicine_suggestions(request):
    query = request.GET.get('q', '').strip()
    suggestions = []

    if query:
        matches = Medicine.objects.filter(
            name__icontains=query
        ).values_list('name', flat=True).distinct()[:8]
        suggestions = list(matches)

    return JsonResponse({'suggestions': suggestions})

_REPORT_KINDS = [(SaleInvoice.RETAIL, Sale), (SaleInvoice.WHOLESALE, Wholesale), (SaleInvoice.PRO, ProCustomerSale)]


def _report_row(label, **when):
    """One report line: quantity and revenue for retail, wholesale and pro customer sales in a period."""
    row = {'label': label}
    total = 0.0
    for kind, row_model in _REPORT_KINDS:
        sums = _sales_totals(row_model, kind, **when)
        row[f'{kind}_qty'] = sums['qty'] or 0
        row[f'{kind}_amount'] = float(sums['amount'] or 0)
        total += row[f'{kind}_amount']
    row['total_amount'] = total
    return row


def _report_totals(rows):
    keys = [f'{kind}_{part}' for kind, _m in _REPORT_KINDS for part in ('qty', 'amount')] + ['total_amount']
    return {key: sum(r[key] for r in rows) for key in keys}


@feature_required('sales_report')
def sales_report(request):
    """Sales only (no purchases), each kind of sale shown separately."""
    tab = request.GET.get('tab', 'today')
    today = timezone.localdate()
    month_choices = [{'num': i, 'name': calendar.month_name[i]} for i in range(1, 13)]
    year_choices = list(range(today.year, today.year - 6, -1))
    try:
        selected_month = int(request.GET.get('month', today.month))
    except (ValueError, TypeError):
        selected_month = today.month
    try:
        selected_year = int(request.GET.get('year', today.year))
    except (ValueError, TypeError):
        selected_year = today.year

    context = {
        'tab': tab, 'today': today,
        'selected_month': selected_month, 'selected_year': selected_year,
        'month_choices': month_choices, 'year_choices': year_choices,
    }

    if tab == 'today':
        # Today's invoices, one list per kind of sale
        invoices = list(SaleInvoice.objects.filter(created_at__date=today).select_related('salesman')
                        .annotate(item_count=Count('items', distinct=True) + Count('pro_items', distinct=True)
                                  + Count('wholesale_items', distinct=True))
                        .order_by('-created_at'))
        for invoice in invoices:
            invoice.detail_url = reverse(_SALE_PAGES[invoice.kind]['detail'], args=[invoice.pk])
        sections = []
        for kind, title in ((SaleInvoice.RETAIL, 'Walk-in Sales'), (SaleInvoice.WHOLESALE, 'Wholesale'),
                            (SaleInvoice.PRO, 'Pro Customer Sales')):
            rows = [i for i in invoices if i.kind == kind]
            sections.append({'kind': kind, 'title': title, 'invoices': rows,
                             'total': sum((i.final_price for i in rows), Decimal('0'))})
        context['sections'] = sections
        context['totals'] = {f'{s["kind"]}_amount': s['total'] for s in sections}
        context['totals']['total_amount'] = sum((s['total'] for s in sections), Decimal('0'))

    elif tab == 'weekly':
        # Week runs Saturday to Friday
        week_start = today - timedelta(days=(today.weekday() - 5) % 7)
        rows = []
        for i in range(7):
            day = week_start + timedelta(days=i)
            row = _report_row(day.strftime('%A'), sold_at__date=day)
            row.update(date=day, is_current=day == today)
            rows.append(row)
        context.update(period_label='Day', rows=rows, totals=_report_totals(rows))

    elif tab == 'monthly':
        rows = []
        for day_num in range(1, calendar.monthrange(selected_year, selected_month)[1] + 1):
            day = date(selected_year, selected_month, day_num)
            row = _report_row(day.strftime('%d %b'), sold_at__date=day)
            row['is_current'] = day == today
            rows.append(row)
        context.update(period_label='Date', rows=rows, totals=_report_totals(rows))

    elif tab == 'yearly':
        rows = []
        for month_num in range(1, 13):
            row = _report_row(calendar.month_name[month_num], sold_at__year=selected_year, sold_at__month=month_num)
            row['is_current'] = selected_year == today.year and month_num == today.month
            rows.append(row)
        context.update(period_label='Month', rows=rows, totals=_report_totals(rows))

    return render(request, 'pharmacy/sales-report.html', context)


@feature_required('sales_history')
def sales_history(request):
    """Every sale invoice (retail, wholesale, pro customer), today's by default."""
    return _sale_invoice_list(request, kind=None)


@feature_required('pro_customer')
def pro_customer(request):
    error = None
    success = None
    if request.method == 'POST':
        name = request.POST.get('customer_name','').strip()
        phone = request.POST.get('phone_number','').strip()

        if not name or not phone:
            error = 'Both name and phone number are required.'

        elif len(phone) !=11:
            error = f"Phone number must be exactly 11 digits."

        elif ProCustomer.objects.filter(phone_number = phone).exists():
            error = f"Phone number '{phone}' is already registered."

        else:
            ProCustomer.objects.create(
                name=name,
                phone_number=phone,
            )
            success = f"Pro customer '{name}' added successfully."
    procustomers = ProCustomer.objects.all().order_by('-created_at')

    return render(request, 'pharmacy/pro-customer.html', {
            'procustomers': procustomers,
            'errors':       error,
            'success' :     success, 
        })

@feature_required('pro_customer')
def delete_pro_customer(request,pk):
    if request.method == 'POST':
        customer = get_object_or_404(ProCustomer, pk=pk)
        customer.delete()
    return redirect('pharmacy:pro_customer')

@login_required
def get_pro_customers(request):
    query = request.GET.get('q','').strip()
    customers = []
    if query:
        matches = ProCustomer.objects.filter(name__icontains=query).values('id','name','phone_number')[:8]
        customers = list(matches)
    return JsonResponse({'customers':customers})

@login_required
def get_pro_customer_price(request):
    name = request.GET.get('name','').strip()
    product_type = request.GET.get('type', '').strip()
    try:
        if product_type:
            medicine = Medicine.objects.get(
                name__iexact=name,
                product_type__iexact=product_type
            )
        else:
            # fallback — if no type sent, get the first match
            medicine = Medicine.objects.filter(
                name__iexact=name).first()
            if not medicine:
                return JsonResponse({'found': False})
        return JsonResponse({
            'found':        True,
            'price':        float(medicine.price_per_unit),
            'stock':        medicine.quantity,
            'product_type': medicine.product_type,
        })

    except Medicine.DoesNotExist:
        return JsonResponse({'found': False})
    except Medicine.MultipleObjectsReturned:
        # Should not happen now, but safe fallback
        medicine = Medicine.objects.filter(
            name__iexact=name
        ).first()
        return JsonResponse({
            'found':        True,
            'price':        float(medicine.price_per_unit),
            'stock':        medicine.quantity,
            'product_type': medicine.product_type,
        })

@feature_required('pro_customer_report')
def pro_customer_report(request):
    today = timezone.localdate()

    # Dropdown options
    month_choices = [{'num': i, 'name': calendar.month_name[i]} for i in range(1, 13)]
    year_choices = list(range(today.year, today.year - 6, -1))

    # Read selected month & year from GET parameters (default to current)
    try:
        selected_month = int(request.GET.get('month', today.month))
    except (ValueError, TypeError):
        selected_month = today.month

    try:
        selected_year = int(request.GET.get('year', today.year))
    except (ValueError, TypeError):
        selected_year = today.year

    # Filter condition for the specific month and year
    monthly_filter = Q(
        orders__sold_at__year=selected_year,
        orders__sold_at__month=selected_month,
    )

    # Get every pro customer and annotate with their yearly totals
    customers = ProCustomer.objects.annotate(

        # Total units sold to this customer this year
        total_qty = Sum(
            'orders__quantity_sold',
            filter=monthly_filter
        ),

        # Total revenue before discount
        total_subtotal = Sum(
            'orders__subtotal',
            filter=monthly_filter
        ),

         # Total discount given
         total_discount = Sum(
            'orders__discount',
            filter=monthly_filter
        ),

        # Net amount actually paid — this is what we display
        net_sale = Sum(
            'orders__final_price',
            filter=monthly_filter
        ),

        # Count of individual transactions
        order_count = Count(
            'orders',
            filter=monthly_filter,
            distinct=True
        ),

        # Last purchase date
        last_order=Max('orders__sold_at',filter=monthly_filter),
    ).order_by('-net_sale')

    # Convert Decimal to float and handle None for customers with no orders
    customer_data = []
    for c in customers:
        net = float(c.net_sale or 0)
        customer_data.append({
            'id': c.pk,
            'name': c.name,
            'phone_number': c.phone_number,
            'registered_on': c.created_at,
            'order_count': c.order_count or 0,
            'total_quantity': c.total_qty or 0,
            'total_discount': float(c.total_discount or 0),
            'net_sale': net,
            'last_order': c.last_order,
            #'tier': get_tier(net), 
        })
    # Grand total across all customers
    grand_total = sum(c['net_sale'] for c in customer_data)
    total_customers = len(customer_data)
    active_customers = sum(1 for c in customer_data if c['net_sale'] > 0)
    inactive_customers = max(0, total_customers - active_customers)

    context = {
        'customer_data': customer_data,
        'selected_month': selected_month,
        'selected_year': selected_year,
        'month_name': calendar.month_name[selected_month],
        'month_choices': month_choices,
        'year_choices': year_choices,
        'grand_total': grand_total,
        'total_customers': total_customers,
        'active_customers': active_customers,
        'inactive_customers': inactive_customers,
    }    

    return render(request,'pharmacy/pro-customer-report.html',context)

@feature_required('pro_customer_report')
def pro_customer_report_excel(request):
    today = timezone.localdate()

    try:
        selected_month = int(request.GET.get('month', today.month))
    except (ValueError, TypeError):
        selected_month = today.month
    
    try:
        selected_year = int(request.GET.get('year', today.year))
    except (ValueError, TypeError):
        selected_year = today.year

    month_name = calendar.month_name[selected_month]

    # Filter condition for the specific month and year
    monthly_filter = Q(
        orders__sold_at__year=selected_year,
        orders__sold_at__month=selected_month,
    )

    # Get every pro customer and annotate with their yearly totals
    customers = ProCustomer.objects.annotate(

        # Total units sold to this customer this year
        total_qty = Sum(
            'orders__quantity_sold',
            filter=monthly_filter
        ),

        # Total revenue before discount
        total_subtotal = Sum(
            'orders__subtotal',
            filter=monthly_filter
        ),

            # Total discount given
            total_discount = Sum(
            'orders__discount',
            filter=monthly_filter
        ),

        # Net amount actually paid — this is what we display
        net_sale = Sum(
            'orders__final_price',
            filter=monthly_filter
        ),

        # Count of individual transactions
        order_count = Count(
            'orders',
            filter=monthly_filter,
            distinct=True
        ),

        # Last purchase date
        last_order=Max('orders__sold_at',filter=monthly_filter),
    ).order_by('-net_sale')
    # ── Build the Excel workbook ──
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = f"{month_name} {selected_year}"

    # Define reusable styles
    header_font    = Font(bold=True, color='FFFFFF', size=11)
    header_fill    = PatternFill(fill_type='solid', fgColor='0E8074')  # teal
    subheader_fill = PatternFill(fill_type='solid', fgColor='E5F4F1')
    subheader_font = Font(bold=True, color='0A6359', size=10)
    center         = Alignment(horizontal='center', vertical='center')
    right          = Alignment(horizontal='right',  vertical='center')
    left           = Alignment(horizontal='left',   vertical='center')
    thin           = Side(style='thin', color='DEE7E4')
    border         = Border(left=thin, right=thin, top=thin, bottom=thin)

    # ── Row 1 — Report title ──
    ws.merge_cells('A1:J1')
    title_cell = ws['A1']
    title_cell.value     = f"Peoples Pharma — Pro Customer Report"
    title_cell.font      = Font(bold=True, size=14, color='0E8074')
    title_cell.alignment = center
    ws.row_dimensions[1].height = 28

    # ── Row 2 — Period subtitle ──
    ws.merge_cells('A2:J2')
    period_cell = ws['A2']
    period_cell.value     = f"Period: {month_name} {selected_year}  |  Generated: {today.strftime('%d %b %Y')}"
    period_cell.font      = Font(italic=True, size=10, color='5C6F6C')
    period_cell.alignment = center
    ws.row_dimensions[2].height = 18

    # ── Row 3 — blank spacer ──
    ws.row_dimensions[3].height = 8

    # ── Row 4 — Column headers ──
    headers = [
        '#',
        'Customer Name',
        'Phone Number',
        'Orders',
        'Units Sold',
        'Discount Given (৳)',
        'Net Sale Amount (৳)',
        'Share of Revenue (%)',
        'Last Order Date',
        'Last Order Time',
    ]
    ws.row_dimensions[4].height = 22

    for col_num,header in enumerate(headers,start=1):
        cell = ws.cell(row=4, column=col_num, value=header)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = center
        cell.border = border

    # ── Compute grand total for share calculation ──
    grand_total = sum(
        float(c.net_sale or 0) for c in customers
    )

    # ── Rows 5+ — Data ──
    for row_num, c in enumerate(customers, start=5):
        net         = float(c.net_sale or 0)
        discount    = float(c.total_discount or 0)
        qty         = c.total_qty or 0
        order_count = c.order_count or 0
        share       = round((net / grand_total * 100), 1) if grand_total > 0 else 0

        last_date = c.last_order.strftime('%d %b %Y') if c.last_order else '—'
        last_time = c.last_order.strftime('%I:%M %p') if c.last_order else '—'

        row_data = [
            row_num - 4,          # serial number
            c.name,
            c.phone_number,
            order_count,
            qty,
            round(discount, 2),
            round(net, 2),
            share,
            last_date,
            last_time,
        ]

        # Alternate row shading
        row_fill = PatternFill(
            fill_type='solid',
            fgColor='F2F6F5' if row_num % 2 == 0 else 'FFFFFF'
        )

        for col_num, value in enumerate(row_data, start=1):
            cell = ws.cell(row=row_num, column=col_num, value=value)
            cell.border = border
            cell.fill   = row_fill
            ws.row_dimensions[row_num].height = 18

            # Alignment by column type
            if col_num == 1:
                cell.alignment = center
            elif col_num in (6, 7, 8):
                cell.alignment = right
                cell.font      = Font(bold=(col_num == 7))
            else:
                cell.alignment = left

    # ── Grand total footer row ──
    footer_row = customers.count() + 5
    ws.row_dimensions[footer_row].height = 22

    ws.merge_cells(f'A{footer_row}:F{footer_row}')
    footer_label = ws[f'A{footer_row}']
    footer_label.value     = 'GRAND TOTAL'
    footer_label.font      = Font(bold=True, color='0A6359', size=11)
    footer_label.fill      = subheader_fill
    footer_label.alignment = right
    footer_label.border    = border

    footer_total = ws.cell(
        row=footer_row,
        column=7,
        value=round(grand_total, 2)
    )
    footer_total.font      = Font(bold=True, color='0A6359', size=11)
    footer_total.fill      = subheader_fill
    footer_total.alignment = right
    footer_total.border    = border

    # ── Column widths ──
    column_widths = [5, 28, 18, 10, 12, 22, 22, 22, 18, 14]
    for i, width in enumerate(column_widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = width

    # ── Freeze the header row ──
    ws.freeze_panes = 'A5'

    # ── Send as HTTP response ──
    filename = f"pro_customer_report_{month_name}_{selected_year}.xlsx"
    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    wb.save(response)
    return response    


"""def get_tier(net_sale):
    #Assign a tier label based on yearly spend.
    if net_sale >= 50000:
        return {'label': 'Platinum', 'color': '#7C3AED'}
    elif net_sale >= 20000:
        return {'label': 'Gold',     'color': '#F2A93B'}
    elif net_sale >= 5000:
        return {'label': 'Silver',   'color': '#5C6F6C'}
    elif net_sale > 0:
        return {'label': 'Bronze',   'color': '#C2855A'}
    else:
        return {'label': 'Inactive', 'color': '#94A6A3'}"""

# ── Medicine types ─────────────────────────────────────────
@feature_required('medicine_type')
def medicine_types(request):
    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        if not name:
            messages.error(request, 'Type name is required.')
        elif MedicineType.objects.filter(name__iexact=name).exists():
            messages.error(request, f"'{name}' already exists.")
        else:
            MedicineType.objects.create(name=name)
            messages.success(request, f"'{name}' added.")
        return redirect('pharmacy:medicine_types')

    counts = dict(Medicine.objects.values_list('product_type').annotate(n=Count('id')))
    types = list(MedicineType.objects.all())
    for t in types:
        t.medicine_count = counts.get(t.name, 0)
    return render(request, 'pharmacy/medicine-types.html', {
        'types': types,
        'editing_pk': int(request.GET['edit']) if request.GET.get('edit', '').isdigit() else None,
    })


@feature_required('medicine_type')
def medicine_type_save(request, pk):
    medicine_type = get_object_or_404(MedicineType, pk=pk)
    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        if not name:
            messages.error(request, 'Type name is required.')
        elif MedicineType.objects.filter(name__iexact=name).exclude(pk=pk).exists():
            messages.error(request, f"'{name}' already exists.")
        else:
            with transaction.atomic():
                # Medicines store the type by name, so a rename carries over to them
                updated = Medicine.objects.filter(product_type=medicine_type.name).update(product_type=name)
                old_name, medicine_type.name = medicine_type.name, name
                medicine_type.save(update_fields=['name'])
            messages.success(request, f"'{old_name}' renamed to '{name}' ({updated} medicine{'s' if updated != 1 else ''} updated).")
    return redirect('pharmacy:medicine_types')


@feature_required('medicine_type')
def medicine_type_delete(request, pk):
    if request.method == 'POST':
        medicine_type = get_object_or_404(MedicineType, pk=pk)
        in_use = Medicine.objects.filter(product_type=medicine_type.name).count()
        if in_use:
            messages.error(request, f"'{medicine_type.name}' is used by {in_use} medicine{'s' if in_use != 1 else ''} "
                                    f"and can't be deleted. Change their type in Edit Medicines first.")
        else:
            medicine_type.delete()
            messages.success(request, f"'{medicine_type.name}' deleted.")
    return redirect('pharmacy:medicine_types')


# ── Short / stock-out medicine ─────────────────────────────
def _complete_received_orders(short_qty):
    """A pending order is done once every medicine in it is restocked above the short quantity."""
    pending = PurchaseOrder.objects.filter(status=PurchaseOrder.PENDING).prefetch_related('items__medicine')
    for order in pending:
        items = order.items.all()
        if items and all(i.medicine is None or i.medicine.quantity > short_qty for i in items):
            order.status = PurchaseOrder.DONE
            order.completed_at = timezone.now()
            order.save(update_fields=['status', 'completed_at'])


def _company_locks(lock_hours):
    """{company: (latest order, unlock time)} for companies ordered within the lock window."""
    if not lock_hours:
        return {}
    since = timezone.now() - timedelta(hours=lock_hours)
    locks = {}
    for order in PurchaseOrder.objects.filter(created_at__gt=since).order_by('created_at'):
        locks[order.company] = (order, order.created_at + timedelta(hours=lock_hours))
    return locks


@feature_required('short_medicine', 'set_short_quantity', 'short_order')
def short_medicine(request):
    search = request.GET.get('search', '').strip()
    company = request.GET.get('company', '').strip()
    status = request.GET.get('status', '').strip()       # '' = short + stock-out, 'stockout'
    setting = ShortMedicineSetting.get()
    short_qty = setting.short_quantity

    short_all = Medicine.objects.filter(quantity__lte=short_qty)
    medicines = short_all.filter(quantity=0) if status == 'stockout' else short_all
    if search:
        medicines = medicines.filter(name__icontains=search)
    if company:
        medicines = medicines.filter(company__iexact=company)
    medicines = list(medicines.order_by('company', 'quantity', 'name'))

    # Medicines already in a pending order show its order number
    pending_items = {
        item.medicine_id: item
        for item in PurchaseOrderItem.objects.filter(
            order__status=PurchaseOrder.PENDING, medicine__in=medicines
        ).select_related('order').order_by('order__created_at')
    }
    locks = _company_locks(setting.order_lock_hours)

    company_groups = []
    for company_name, items in groupby(medicines, key=lambda m: m.company):
        items = list(items)
        for m in items:
            m.pending_item = pending_items.get(m.pk)
        lock = locks.get(company_name)
        company_groups.append({
            'company': company_name,
            'label': company_name.strip() or 'No company',
            'medicines': items,
            'stockout_count': sum(1 for m in items if m.quantity == 0),
            'locked_order': lock[0] if lock else None,
            'locked_until': lock[1] if lock else None,
        })

    write_features = user_write_features(request.user)
    return render(request, 'pharmacy/short-medicine.html', {
        'company_groups': company_groups,
        'companies': Medicine.objects.values_list('company', flat=True).distinct().order_by('company'),
        'search': search,
        'selected_company': company,
        'status': status,
        'can_set': 'set_short_quantity' in write_features,
        'can_order': 'short_order' in write_features,
        'setting': ShortMedicineSetting.current(),
        'short_qty': short_qty,
        'lock_hours': setting.order_lock_hours,
        'short_count': short_all.count(),
        'stockout_count': short_all.filter(quantity=0).count(),
        'shown_count': len(medicines),
    })


@feature_required('set_short_quantity')
def set_short_quantity(request):
    if request.method == 'POST':
        raw_qty = request.POST.get('short_quantity', '').strip()
        raw_lock = request.POST.get('order_lock_hours', '').strip()
        if not (raw_qty.isdigit() and raw_lock.isdigit()):
            messages.error(request, 'Short quantity and order lock hours must be whole numbers (0 or more).')
        else:
            setting = ShortMedicineSetting.get()
            setting.short_quantity = int(raw_qty)
            setting.order_lock_hours = int(raw_lock)
            setting.updated_at = timezone.now()
            setting.save()
            messages.success(request, f"Saved: short quantity {setting.short_quantity}, "
                                      f"order lock {setting.order_lock_hours} hour(s).")
    return redirect('pharmacy:short_medicine')


@feature_required('short_order')
def save_short_order(request):
    """Create a purchase order from the ticked medicines of one company."""
    if request.method != 'POST':
        return redirect('pharmacy:short_medicine')
    company = request.POST.get('company', '')
    label = company.strip() or 'No company'

    lock = _company_locks(ShortMedicineSetting.get().order_lock_hours).get(company)
    if lock:
        messages.error(request, f"'{label}' was already ordered ({lock[0].order_no}). "
                                f"Next order after {timezone.localtime(lock[1]):%d %b %Y, %I:%M %p}.")
        return redirect('pharmacy:short_medicine')

    selected = [pk for pk in request.POST.getlist('selected') if pk.isdigit()]
    lines = []
    for medicine in Medicine.objects.filter(pk__in=selected, company=company).order_by('name'):
        raw = request.POST.get(f'qty_{medicine.pk}', '').strip()
        if raw.isdigit() and int(raw) > 0:
            lines.append((medicine, int(raw)))
    if not lines:
        messages.error(request, f"No order created for '{label}'. Tick medicines and enter an order quantity.")
        return redirect('pharmacy:short_medicine')

    with transaction.atomic():
        order = PurchaseOrder.objects.create(
            order_no=PurchaseOrder.next_order_no(company),
            company=company,
            created_by=request.user,
        )
        PurchaseOrderItem.objects.bulk_create([
            PurchaseOrderItem(order=order, medicine=m, medicine_name=m.name, product_type=m.product_type,
                              quantity=qty, buy_price=m.effective_buy_price)
            for m, qty in lines
        ])
    messages.success(request, f"Order {order.order_no} created for '{label}'.")
    return redirect('pharmacy:short_order_list')


@feature_required('short_order')
def short_order_list(request):
    _complete_received_orders(ShortMedicineSetting.get().short_quantity)
    company = request.GET.get('company', '')
    status = request.GET.get('status', '')
    # Today's orders by default; an empty ?date= shows all dates
    order_date = request.GET.get('date', timezone.localdate().isoformat())
    try:
        day = date.fromisoformat(order_date) if order_date else None
    except ValueError:
        day, order_date = None, ''

    orders = PurchaseOrder.objects.prefetch_related('items').order_by('-created_at')
    if day:
        orders = orders.filter(created_at__date=day)
    if company:
        orders = orders.filter(company=company)
    if status in (PurchaseOrder.PENDING, PurchaseOrder.DONE):
        orders = orders.filter(status=status)
    orders = list(orders)

    return render(request, 'pharmacy/short-orders.html', {
        'orders': orders,
        'companies': PurchaseOrder.objects.values_list('company', flat=True).distinct().order_by('company'),
        'selected_company': company,
        'status': status,
        'order_date': order_date,
        'is_today': order_date == timezone.localdate().isoformat(),
        'total': sum((o.total for o in orders), Decimal('0')),
        'pending_count': sum(1 for o in orders if o.status == PurchaseOrder.PENDING),
    })


@feature_required('short_order')
def short_order_detail(request, pk):
    short_qty = ShortMedicineSetting.get().short_quantity
    _complete_received_orders(short_qty)
    order = get_object_or_404(PurchaseOrder.objects.prefetch_related('items__medicine'), pk=pk)

    if request.method == 'POST':
        action = request.POST.get('action')
        pending = order.status == PurchaseOrder.PENDING
        if action == 'save' and pending:
            for item in order.items.all():
                raw = request.POST.get(f'qty_{item.pk}', '').strip()
                if raw.isdigit() and int(raw) > 0 and int(raw) != item.quantity:
                    item.quantity = int(raw)
                    item.save(update_fields=['quantity'])
            messages.success(request, f"Order {order.order_no} updated.")
        elif action == 'remove' and pending:
            order.items.filter(pk=request.POST.get('item_id')).delete()
            if not order.items.exists():
                order.delete()
                messages.success(request, f"Order {order.order_no} deleted (no medicines left).")
                return redirect('pharmacy:short_order_list')
            messages.success(request, 'Medicine removed from the order.')
        elif action == 'done':
            order.status, order.completed_at = PurchaseOrder.DONE, timezone.now()
            order.save(update_fields=['status', 'completed_at'])
            messages.success(request, f"Order {order.order_no} marked as done.")
        elif action == 'pending':
            order.status, order.completed_at = PurchaseOrder.PENDING, None
            order.save(update_fields=['status', 'completed_at'])
            messages.success(request, f"Order {order.order_no} set back to pending.")
        elif action == 'delete':
            order.delete()
            messages.success(request, f"Order {order.order_no} deleted.")
            return redirect('pharmacy:short_order_list')
        return redirect('pharmacy:short_order_detail', pk=order.pk)

    return render(request, 'pharmacy/short-order-detail.html', {
        'order': order,
        'items': order.items.all(),
        'short_qty': short_qty,
        'can_edit': 'short_order' in user_write_features(request.user),
    })


@feature_required('short_order')
def short_order_receipt(request, pk):
    """80mm POS slip for an order: medicines and quantities only, no prices."""
    order = get_object_or_404(PurchaseOrder, pk=pk)
    items = list(order.items.all().order_by('pk'))
    back_url = (reverse('pharmacy:short_order_detail', args=[pk]) if request.GET.get('from') == 'detail'
                else reverse('pharmacy:short_order_list'))
    return render(request, 'pharmacy/short-order-receipt.html', {
        'order': order,
        'items': items,
        'total_quantity': sum(item.quantity for item in items),
        'back_url': back_url,
    })


# ── Role access (admin only) ───────────────────────────────
def _feature_groups():
    groups = {}
    for key, label, _url_name, group, levels in FEATURES:
        groups.setdefault(group, []).append({
            'key': key, 'label': label, 'can_read': READ in levels, 'can_write': WRITE in levels,
        })
    return [{'name': name, 'features': items} for name, items in groups.items()]


def _clean_permissions(request):
    """{feature key: 'read' | 'write'} from the Read / Write checkboxes. Write includes read."""
    read = set(request.POST.getlist('read'))
    write = set(request.POST.getlist('write'))
    permissions = {}
    for key, _label, _url_name, _group, levels in FEATURES:
        if key in write and WRITE in levels:
            permissions[key] = WRITE
        elif key in read and READ in levels:
            permissions[key] = READ
    return permissions


@superuser_required
def role_access(request):
    if request.method == 'POST':
        name = request.POST.get('role_name', '').strip()
        if not name:
            messages.error(request, 'Role name is required.')
        elif Role.objects.filter(name__iexact=name).exists():
            messages.error(request, f"Role '{name}' already exists.")
        else:
            Role.objects.create(name=name, permissions=_clean_permissions(request))
            messages.success(request, f"Role '{name}' created.")
        return redirect('pharmacy:role_access')

    roles = Role.objects.annotate(user_count=Count('user_roles')).order_by('name')
    for role in roles:
        perms = role.permissions or {}
        if isinstance(perms, list):              # roles saved before read/write existed
            perms = role.permissions = {key: WRITE for key in perms}
        role.permission_items = [
            {'label': label, 'level': perms[key]} for key, label, *_ in FEATURES if key in perms
        ]

    return render(request, 'pharmacy/role-access.html', {
        'roles': roles,
        'feature_groups': _feature_groups(),
        'users': User.objects.filter(is_superuser=False, is_active=True)
                             .select_related('user_role__role').order_by('username'),
        'editing_pk': int(request.GET['edit']) if request.GET.get('edit', '').isdigit() else None,
    })


@superuser_required
def role_save(request, pk):
    role = get_object_or_404(Role, pk=pk)
    if request.method == 'POST':
        name = request.POST.get('role_name', '').strip()
        if not name:
            messages.error(request, 'Role name is required.')
        elif Role.objects.filter(name__iexact=name).exclude(pk=pk).exists():
            messages.error(request, f"Role '{name}' already exists.")
        else:
            role.name = name
            role.permissions = _clean_permissions(request)
            role.save()
            messages.success(request, f"Role '{name}' updated.")
    return redirect('pharmacy:role_access')


@superuser_required
def role_delete(request, pk):
    if request.method == 'POST':
        role = get_object_or_404(Role, pk=pk)
        messages.success(request, f"Role '{role.name}' deleted. Its users now have default salesman access.")
        role.delete()
    return redirect('pharmacy:role_access')


@superuser_required
def assign_role(request, user_pk):
    if request.method == 'POST':
        user = get_object_or_404(User, pk=user_pk, is_superuser=False)
        role_id = request.POST.get('role', '')
        if role_id.isdigit():
            role = get_object_or_404(Role, pk=role_id)
            UserRole.objects.update_or_create(user=user, defaults={'role': role})
            messages.success(request, f"'{user.username}' now has the '{role.name}' role.")
        else:
            UserRole.objects.filter(user=user).delete()
            messages.success(request, f"'{user.username}' now has default salesman access.")
    return redirect('pharmacy:role_access')
