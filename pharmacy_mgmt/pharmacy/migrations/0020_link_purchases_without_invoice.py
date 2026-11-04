from django.db import migrations
from django.utils import timezone


def forwards(apps, schema_editor):
    """Purchases saved without a company or invoice number get one invoice per company per day,
    numbered NOINV-yyyymmdd, so every purchase shows in the invoice lists and can be edited."""
    Purchase = apps.get_model('pharmacy', 'Purchase')
    Company = apps.get_model('pharmacy', 'Company')
    Invoice = apps.get_model('pharmacy', 'Invoice')

    invoices = {}
    for purchase in Purchase.objects.filter(invoice__isnull=True).order_by('purchased_at', 'pk'):
        company_name = purchase.company.strip() or 'No company'
        day = timezone.localtime(purchase.purchased_at).date()
        key = (company_name.lower(), day)
        invoice = invoices.get(key)
        if invoice is None:
            company = (Company.objects.filter(company__iexact=company_name).first()
                       or Company.objects.create(company=company_name))
            number = purchase.invoice_number.strip() or f"NOINV-{day:%Y%m%d}"
            invoice = (Invoice.objects.filter(company=company, invoice_number__iexact=number).first()
                       or Invoice.objects.create(company=company, invoice_number=number,
                                                 created_at=purchase.purchased_at))
            invoices[key] = invoice
        purchase.invoice = invoice
        purchase.invoice_number = invoice.invoice_number
        purchase.save(update_fields=['invoice', 'invoice_number'])


class Migration(migrations.Migration):

    dependencies = [
        ('pharmacy', '0019_invoice_overall_discount'),
    ]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
