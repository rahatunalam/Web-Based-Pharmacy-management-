import csv
import json
import time
import urllib.parse
import urllib.request
from decimal import Decimal, InvalidOperation

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from pharmacy.models import Company, Medicine, MedicineType

API_URL = "https://api.arogga.com/general/v3/search"
BRAND_URL = "https://api.arogga.com/general/v1/productBrand"
PAGE_LIMIT = 1000  # the search API stops returning results after this many per query
FIELDS = ["name", "product_type", "company", "sale_price", "buy_price"]


class Command(BaseCommand):
    help = (
        "Download the arogga.com medicine list into a CSV (name, type, company, per-unit sale/buy price). "
        "Pass --save to also add/update Medicine rows; existing stock quantities are never changed."
    )

    def add_arguments(self, parser):
        parser.add_argument("--csv", default="arogga_medicines.csv", help="CSV file to write (or read with --from-csv)")
        parser.add_argument("--from-csv", action="store_true", help="Skip downloading; import the existing CSV")
        parser.add_argument("--save", action="store_true", help="Write the rows into the Medicine table")
        parser.add_argument("--per-page", type=int, default=100)
        parser.add_argument("--delay", type=float, default=1.0, help="Seconds to wait between API requests")
        parser.add_argument("--max-pages", type=int, default=0, help="Stop after N pages (0 = all), handy for a test run")

    def handle(self, *args, **options):
        if options["from_csv"]:
            rows = self.read_csv(options["csv"])
        else:
            rows = self.download(options["per_page"], options["delay"], options["max_pages"])
            self.write_csv(options["csv"], rows)

        if options["save"]:
            self.save(rows)
        else:
            self.stdout.write("Review the CSV, then run again with --from-csv --save to import it.")

    # ---- download -------------------------------------------------------

    def get_json(self, url, params):
        request = urllib.request.Request(f"{url}?{urllib.parse.urlencode(params)}", headers={"User-Agent": "Mozilla/5.0"})
        for attempt in range(4):
            try:
                with urllib.request.urlopen(request, timeout=60) as response:
                    return json.load(response)
            except Exception as exc:
                if attempt == 3:
                    raise CommandError(f"{url} {params.get('_page')} failed: {exc}")
                time.sleep(5 * (attempt + 1))

    def fetch_page(self, page, per_page, brand_ids=None, order="ASC"):
        params = {"_page": page, "_perPage": per_page, "_product_type": "medicine", "_orderBy": "p_id", "_order": order}
        if brand_ids:
            params["_brand_id"] = ",".join(map(str, brand_ids))
        time.sleep(self.delay)
        return self.get_json(API_URL, params)

    def fetch_brand_ids(self):
        ids, page = [], 1
        while True:
            time.sleep(self.delay)
            data = self.get_json(BRAND_URL, {"_page": page, "_perPage": 100})
            items = data.get("data") or []
            ids += [b["pb_id"] for b in items if b.get("total_product")]
            if not items or page * 100 >= (data.get("total") or 0):
                break
            page += 1
        self.stdout.write(f"{len(ids)} brands")
        return ids

    def download(self, per_page, delay, max_pages):
        """The API returns at most PAGE_LIMIT results per query, so medicines are fetched per group of brands,
        splitting a group in half until it fits (ascending + descending id order covers up to twice the limit)."""
        self.delay = delay
        self.rows, self.seen, self.pages = [], set(), 0
        self.max_pages = max_pages
        if max_pages:
            self.fetch_window(None, "ASC", per_page)
            return self.rows

        pending = [ids[i:i + 150] for ids in [self.fetch_brand_ids()] for i in range(0, len(ids), 150)]
        while pending:
            group = pending.pop()
            first = self.fetch_page(1, per_page, group)
            total = first.get("total") or 0
            if total == 0:
                continue
            if total > PAGE_LIMIT and len(group) > 1:
                half = len(group) // 2
                pending += [group[:half], group[half:]]
                continue
            self.add_items(first.get("data") or [])
            self.fetch_window(group, "ASC", per_page, start=2, total=total)
            if total > PAGE_LIMIT:
                if total > 2 * PAGE_LIMIT:
                    self.stderr.write(f"Brand {group[0]} has {total} medicines; only {2 * PAGE_LIMIT} reachable")
                self.fetch_window(group, "DESC", per_page)
            self.stdout.write(f"{len(self.rows)} medicines so far ({len(pending)} brand groups left)")
        return self.rows

    def fetch_window(self, brand_ids, order, per_page, start=1, total=None):
        page = start
        while (page - 1) * per_page < min(total or PAGE_LIMIT, PAGE_LIMIT):
            items = self.fetch_page(page, per_page, brand_ids, order).get("data") or []
            self.add_items(items)
            self.pages += 1
            if not items or (self.max_pages and self.pages >= self.max_pages):
                break
            page += 1

    def add_items(self, items):
        for item in items:
            row = self.to_row(item)
            if row:
                key = (row["name"].lower(), row["product_type"].lower(), row["company"].lower())
                if key not in self.seen:
                    self.seen.add(key)
                    self.rows.append(row)

    def to_row(self, item):
        """Per-unit prices: pv_mrp is the sale price, pv_b2c_discounted_price the buy price (e.g. 3.50 / 3.16)."""
        name = (item.get("p_name") or "").strip()
        variants = item.get("pv") or [item]
        variant = next((v for v in variants if v.get("pv_is_base")), variants[0])
        sale = variant.get("pv_mrp")
        if not name or sale in (None, ""):
            return None
        buy = variant.get("pv_b2c_discounted_price") or sale
        return {
            "name": name[:150],
            "product_type": (item.get("p_form") or "Other").strip().title()[:50],
            "company": (item.get("p_brand") or item.get("p_brand_name") or "").strip()[:150],
            "sale_price": f"{Decimal(str(sale)):.2f}",
            "buy_price": f"{Decimal(str(buy)):.2f}",
        }

    # ---- csv ------------------------------------------------------------

    def write_csv(self, path, rows):
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(rows)
        self.stdout.write(self.style.SUCCESS(f"Wrote {len(rows)} medicines to {path}"))

    def read_csv(self, path):
        try:
            with open(path, newline="", encoding="utf-8-sig") as f:
                return list(csv.DictReader(f))
        except FileNotFoundError:
            raise CommandError(f"{path} not found; run without --from-csv first")

    # ---- save -----------------------------------------------------------

    @transaction.atomic
    def save(self, rows):
        existing = {
            (m.name.lower(), m.product_type.lower(), m.company.lower()): m
            for m in Medicine.objects.all()
        }
        companies = {c.company.lower() for c in Company.objects.all()}
        types = {t.name.lower() for t in MedicineType.objects.all()}
        created = updated = skipped = 0

        for row in rows:
            try:
                sale = Decimal(row["sale_price"])
                buy = Decimal(row["buy_price"])
            except (InvalidOperation, KeyError, TypeError):
                skipped += 1
                continue
            name, kind, company = row["name"].strip(), row["product_type"].strip(), row["company"].strip()

            if company and company.lower() not in companies:
                Company.objects.create(company=company)
                companies.add(company.lower())
            if kind and kind.lower() not in types:
                MedicineType.objects.create(name=kind)
                types.add(kind.lower())

            medicine = existing.get((name.lower(), kind.lower(), company.lower()))
            if medicine:
                # Only refresh prices; stock quantity and stock value stay as they are
                medicine.price_per_unit = sale
                medicine.buy_price = buy
                medicine.save(update_fields=["price_per_unit", "buy_price"])
                updated += 1
            else:
                Medicine.objects.create(
                    name=name,
                    company=company,
                    product_type=kind,
                    quantity=0,
                    price_per_unit=sale,
                    buy_price=buy,
                    total_price=0,
                    total_dis_price=0,
                )
                created += 1

        self.stdout.write(self.style.SUCCESS(f"Created {created}, updated {updated}, skipped {skipped}"))
