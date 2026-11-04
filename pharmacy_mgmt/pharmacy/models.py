from decimal import Decimal
from django.db import models
from django.contrib.auth.models import User
from django.utils import timezone

# Create your models here.
class Medicine(models.Model):
    name = models.CharField(max_length=150)
    company = models.CharField(max_length=150)
    product_type = models.CharField(max_length=50)
    quantity = models.PositiveBigIntegerField()
    price_per_unit = models.DecimalField(max_digits=10,decimal_places=2)
    total_price = models.DecimalField(max_digits=10,decimal_places=2)
    total_dis_price = models.DecimalField(max_digits=10,decimal_places=2,default=0.00)
    # price_per_unit is the selling price; buy_price is what the pharmacy last paid per unit
    buy_price = models.DecimalField(max_digits=10,decimal_places=2,default=0.00)

    def __str__(self):
        return self.name

    @property
    def effective_buy_price(self):
        """Last buy price, falling back to the selling price for medicines never bought through Buy Medicine."""
        return self.buy_price or self.price_per_unit

class Sale(models.Model):
    medicine = models.ForeignKey(
        Medicine,
        on_delete= models.CASCADE,
        related_name='sales'
    )
    salesman = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='sales'
    )
    quantity_sold = models.PositiveIntegerField()
    price_per_unit = models.DecimalField(max_digits=10, decimal_places=2)
    item_total = models.DecimalField(max_digits=10, decimal_places=2)
    subtotal = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    discount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    final_price = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    sold_at = models.DateTimeField(default=timezone.now)
    invoice = models.ForeignKey(
        'SaleInvoice',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='items'
    )
    def __str__(self):
        return f"{self.medicine.name} x {self.quantity_sold} — {self.sold_at.date()}"

class SaleInvoice(models.Model):
    """One sale. Its items are Sale rows (retail), ProCustomerSale rows (pro) or Wholesale rows (wholesale)."""
    RETAIL = 'retail'
    PRO = 'pro'
    WHOLESALE = 'wholesale'
    KIND_CHOICES = [(RETAIL, 'Retail'), (PRO, 'Pro Customer'), (WHOLESALE, 'Wholesale')]
    PERCENT = 'percent'
    AMOUNT = 'amount'
    DISCOUNT_TYPES = [(PERCENT, '%'), (AMOUNT, '৳')]

    invoice_no = models.CharField(max_length=30, unique=True)
    kind = models.CharField(max_length=10, choices=KIND_CHOICES, default=RETAIL)
    # Walk-in name (retail), pro customer's name (pro) or buyer (wholesale)
    customer_name = models.CharField(max_length=150, blank=True, default='')
    pro_customer = models.ForeignKey(
        'ProCustomer',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='invoices'
    )
    salesman = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        related_name='sale_invoices'
    )
    created_at = models.DateTimeField(default=timezone.now)
    # Overall discount entered on the sale, and the resulting amounts
    discount_type = models.CharField(max_length=10, choices=DISCOUNT_TYPES, default=PERCENT)
    discount_value = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    subtotal = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    discount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    final_price = models.DecimalField(max_digits=10, decimal_places=2, default=0)

    def __str__(self):
        return self.invoice_no

    ITEM_RELATIONS = {RETAIL: 'items', PRO: 'pro_items', WHOLESALE: 'wholesale_items'}

    @property
    def lines(self):
        """The sold items (Sale, ProCustomerSale or Wholesale rows)."""
        return getattr(self, self.ITEM_RELATIONS[self.kind]).select_related('medicine').order_by('pk')

    @classmethod
    def next_invoice_no(cls, prefix='SL'):
        """Prefix + yyyymmdd + daily number: SL… (retail), PRO… (pro customer), WS… (wholesale)."""
        prefix = f"{prefix}{timezone.localdate():%Y%m%d}"
        last = (cls.objects.filter(invoice_no__startswith=prefix)
                .order_by('-invoice_no').values_list('invoice_no', flat=True).first())
        number = int(last[len(prefix):]) + 1 if last and last[len(prefix):].isdigit() else 1
        return f"{prefix}{number:03d}"


class Wholesale(models.Model):
    buyer_name = models.CharField(max_length=150)
    medicine = models.ForeignKey(
        Medicine,
        on_delete= models.CASCADE,
        related_name='wholesale_sales'
    )
    salesman = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='wholesale_sales'
    )
    quantity_sold = models.PositiveIntegerField()
    price_per_unit = models.DecimalField(max_digits=10, decimal_places=2)
    item_total = models.DecimalField(max_digits=10, decimal_places=2)
    subtotal = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    discount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    final_price = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    sold_at = models.DateTimeField(default=timezone.now)
    invoice = models.ForeignKey(
        SaleInvoice,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='wholesale_items'
    )
    def __str__(self):
        return f"Wholesale — {self.buyer_name} — {self.sold_at.date()}"

class Company(models.Model):
    company =  models.CharField(max_length=150,blank=True)
    discount_price = models.DecimalField(max_digits=10,decimal_places=2,default=0.00)
    
    def __str__(self):
        return f"{self.company}"

class Invoice(models.Model):
    PENDING = 'pending'
    PAID = 'paid'
    PAYMENT_CHOICES = [(PENDING, 'Pending'), (PAID, 'Paid')]

    company = models.ForeignKey(
            Company,
            on_delete= models.CASCADE,
            related_name='invoice'
    )
    invoice_number = models.CharField(max_length=150)
    created_at = models.DateTimeField(default=timezone.now)
    payment_status = models.CharField(max_length=10, choices=PAYMENT_CHOICES, default=PENDING)
    created_by = models.ForeignKey(
            User,
            on_delete=models.SET_NULL,
            null=True,
            blank=True,
            related_name='invoices'
    )
    # Overall discount on the whole invoice, applied after the product-wise discounts
    PERCENT = 'percent'
    AMOUNT = 'amount'
    DISCOUNT_TYPES = [(PERCENT, '%'), (AMOUNT, '৳')]
    discount_type = models.CharField(max_length=10, choices=DISCOUNT_TYPES, default=PERCENT)
    discount_value = models.DecimalField(max_digits=10, decimal_places=2, default=0)

    def overall_discount(self, subtotal):
        """Overall discount in ৳ for a subtotal (total after product-wise discounts)."""
        subtotal = Decimal(subtotal or 0)
        if self.discount_type == self.PERCENT:
            amount = subtotal * min(self.discount_value, Decimal('100')) / 100
        else:
            amount = self.discount_value
        return min(amount, subtotal).quantize(Decimal('0.01'))

    def __str__(self):
        return f"{self.invoice_number}"
    
class Purchase(models.Model):
    medicine = models.ForeignKey(
            Medicine,
            on_delete= models.CASCADE,
            related_name='purchases'
    )
    company = models.CharField(max_length=150,blank=True)
    quantity = models.PositiveIntegerField()
    price_per_unit = models.DecimalField(max_digits=10, decimal_places=2)
    total_cost = models.DecimalField(max_digits=10, decimal_places=2)
    total_dis_price = models.DecimalField(max_digits=10,decimal_places=2,default=0.00)
    purchased_at = models.DateTimeField(default=timezone.now)
    invoice_number = models.CharField(
        max_length=150,
        blank=True,
        default=''
    )
    invoice = models.ForeignKey(
                Invoice,
                on_delete=models.SET_NULL,
                null=True,
                blank=True,
                related_name='purchases'
    )
    added_by = models.ForeignKey(
                User,
                on_delete=models.CASCADE,
                related_name='purchases'
    )

    def __str__(self):
        return f"{self.medicine.name} x {self.quantity} — {self.purchased_at.date()}"

class ProCustomer(models.Model):
    name = models.CharField(max_length=150)
    phone_number = models.CharField(max_length=20,unique=True)
    created_at = models.DateTimeField(default=timezone.now)

    def __str__(self):
        return f"{self.name} — {self.phone_number}"

class ProCustomerSale(models.Model):
    customer = models.ForeignKey(
        ProCustomer,
        on_delete=models.CASCADE,
        related_name='orders'
    )
    medicine = models.ForeignKey(
        Medicine,
        on_delete= models.CASCADE,
        related_name='pro_sales'
    )
    salesman = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='pro_sales'
    )
    quantity_sold = models.PositiveIntegerField()
    price_per_unit = models.DecimalField(max_digits=10, decimal_places=2)
    item_total = models.DecimalField(max_digits=10, decimal_places=2)
    subtotal = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    discount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    final_price = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    sold_at = models.DateTimeField(default=timezone.now)
    invoice = models.ForeignKey(
        SaleInvoice,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='pro_items'
    )
    def __str__(self):
        return (
            f"{self.customer.name} — "
            f"{self.medicine.name} x {self.quantity_sold} — "
            f"{self.sold_at.strftime('%d %b %Y %I:%M %p')}"
        )

class Role(models.Model):
    name = models.CharField(max_length=100, unique=True)
    # {feature key: 'read' | 'write'} for keys in pharmacy.permissions.FEATURES
    permissions = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    def __str__(self):
        return self.name


class UserRole(models.Model):
    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name='user_role'
    )
    role = models.ForeignKey(
        Role,
        on_delete=models.CASCADE,
        related_name='user_roles'
    )

    def __str__(self):
        return f"{self.user.username} — {self.role.name}"


class ShortMedicineSetting(models.Model):
    """Single row of admin settings for the Short Medicine page."""
    DEFAULT_SHORT_QUANTITY = 10
    DEFAULT_ORDER_LOCK_HOURS = 12

    # Medicines at or below this quantity show in the short list
    short_quantity = models.PositiveIntegerField(default=DEFAULT_SHORT_QUANTITY)
    # After an order, the same company can't be ordered again for this many hours (0 = no lock)
    order_lock_hours = models.PositiveIntegerField(default=DEFAULT_ORDER_LOCK_HOURS)
    updated_at = models.DateTimeField(default=timezone.now)

    def __str__(self):
        return f"Short quantity: {self.short_quantity}, order lock: {self.order_lock_hours}h"

    @classmethod
    def current(cls):
        """The saved setting, or None if the admin has not set it yet."""
        return cls.objects.first()

    @classmethod
    def get(cls):
        """The saved setting, or an unsaved one holding the defaults."""
        return cls.current() or cls()


class PurchaseOrder(models.Model):
    """Order to a company, created from the Short Medicine page."""
    PENDING = 'pending'
    DONE = 'done'
    STATUS_CHOICES = [(PENDING, 'Pending'), (DONE, 'Order done')]

    order_no = models.CharField(max_length=30, unique=True)
    company = models.CharField(max_length=150)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=PENDING)
    created_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        related_name='purchase_orders'
    )
    created_at = models.DateTimeField(default=timezone.now)
    completed_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return self.order_no

    @classmethod
    def next_order_no(cls, company):
        """First 3 letters of the company + yyyymmdd + daily number, e.g. Bex20261104001."""
        letters = ''.join(ch for ch in company if ch.isalnum())[:3].capitalize() or 'Ord'
        prefix = f"{letters}{timezone.localdate():%Y%m%d}"
        last = (cls.objects.filter(order_no__startswith=prefix)
                .order_by('-order_no').values_list('order_no', flat=True).first())
        number = int(last[len(prefix):]) + 1 if last else 1
        return f"{prefix}{number:03d}"

    @property
    def total(self):
        return sum((item.line_total for item in self.items.all()), 0)


class PurchaseOrderItem(models.Model):
    order = models.ForeignKey(
        PurchaseOrder,
        on_delete=models.CASCADE,
        related_name='items'
    )
    # Kept as a snapshot so the order still reads correctly if the medicine is later edited or deleted
    medicine = models.ForeignKey(
        Medicine,
        on_delete=models.SET_NULL,
        null=True,
        related_name='order_items'
    )
    medicine_name = models.CharField(max_length=150)
    product_type = models.CharField(max_length=50)
    quantity = models.PositiveIntegerField()
    buy_price = models.DecimalField(max_digits=10, decimal_places=2)

    def __str__(self):
        return f"{self.order.order_no} — {self.medicine_name} x {self.quantity}"

    @property
    def line_total(self):
        return self.quantity * self.buy_price


class MedicineType(models.Model):
    """Product types offered in the medicine forms (Tablet, Capsule, ...). Medicine.product_type stores the name."""
    name = models.CharField(max_length=50, unique=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name
