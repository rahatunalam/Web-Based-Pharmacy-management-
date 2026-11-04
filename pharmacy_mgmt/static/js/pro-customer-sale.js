// ── Customer search ─────────────────────────────────────
const customerSearch   = document.getElementById('customerSearch');
const customerDropdown = document.getElementById('customerDropdown');
const selectedBadge    = document.getElementById('selectedCustomerBadge');
const selectedText     = document.getElementById('selectedCustomerText');
const clearBtn         = document.getElementById('clearCustomer');

// Keep the autocomplete instance so the selected medicine's type goes to the price lookup
const medicineSearch = initMedicineSearch((medicine) => {
    document.getElementById('saleQuantity').focus();
});

let selectedCustomerId = null;
let customerDebounce   = null;

customerSearch.addEventListener('input', () => {
    const query = customerSearch.value.trim();
    clearTimeout(customerDebounce);

    if (query.length < 1) {
        closeCustomerDropdown();
        return;
    }

    customerDebounce = setTimeout(async () => {
        const res  = await fetch(
            `/get-pro-customers/?q=${encodeURIComponent(query)}`
        );
        const data = await res.json();

        customerDropdown.innerHTML = '';

        if (data.customers.length === 0) {
            customerDropdown.innerHTML =
                '<div class="customer-option" style="color:var(--ink-faint);">' +
                'No customers found.</div>';
            customerDropdown.classList.add('is-open');
            return;
        }

        data.customers.forEach(c => {
            const item = document.createElement('div');
            item.className = 'customer-option';
            item.innerHTML = `${c.name}<span class="phone">${c.phone_number}</span>`;

            item.addEventListener('click', () => {
                // Store customer ID and show selected badge
                selectedCustomerId = c.id;
                selectedText.textContent =
                    `${c.name}  •  ${c.phone_number}`;
                selectedBadge.classList.add('is-visible');
                customerSearch.style.display = 'none';
                closeCustomerDropdown();

                // Inject customer_id hidden input into dbForm; the summary shows the name read-only
                setHidden('customer_id', c.id);
                document.getElementById('customerName').value = c.name;
            });

            customerDropdown.appendChild(item);
        });

        customerDropdown.classList.add('is-open');
    }, 250);
});

clearBtn.addEventListener('click', () => {
    selectedCustomerId = null;
    selectedBadge.classList.remove('is-visible');
    customerSearch.style.display = '';
    customerSearch.value = '';
    customerSearch.focus();

    // Remove the customer_id hidden input
    const existing = document.getElementById('hidden_customer_id');
    if (existing) existing.remove();
    document.getElementById('customerName').value = '';
});

function closeCustomerDropdown() {
    customerDropdown.classList.remove('is-open');
}

document.addEventListener('click', e => {
    if (!customerSearch.contains(e.target) &&
        !customerDropdown.contains(e.target)) {
        closeCustomerDropdown();
    }
});

// ── Medicine table + summary ────────────────────────────
const form          = document.getElementById('medicineForm');
const tableBody     = document.getElementById('medicineTableBody');
const hiddenInputs  = document.getElementById('hiddenInputs');
const discountInput = document.getElementById('discount');
const emptyRow      = document.getElementById('emptyRow');

let rowCount        = 0;
let runningSubtotal = 0;

const currency = n => '৳' + parseFloat(n).toLocaleString(
    undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 }
);

function setHidden(name, value) {
    let input = document.getElementById('hidden_' + name);
    if (!input) {
        input = document.createElement('input');
        input.type = 'hidden';
        input.id   = 'hidden_' + name;
        input.name = name;
        hiddenInputs.appendChild(input);
    }
    input.value = value;
}

// Summary card: overall discount as % of the total or a ৳ amount (Django recalculates on save)
function updateSummary() {
    const isPercent = document.querySelector('[name=overall_discount_type]:checked').value === 'percent';
    discountInput.max = isPercent ? 100 : '';
    let value = Math.max(parseFloat(discountInput.value) || 0, 0);
    if (isPercent) value = Math.min(value, 100);
    const discount   = Math.min(isPercent ? runningSubtotal * value / 100 : value, runningSubtotal);
    const finalPrice = runningSubtotal - discount;

    document.getElementById('displaySubtotal').textContent = currency(runningSubtotal);
    document.getElementById('displayDiscount').textContent = '- ' + currency(discount);
    document.getElementById('displayFinal').textContent    = currency(finalPrice);
}

function updateTotalCount() {
    // Django loops over row numbers 0..total_count-1 and skips the ones that were deleted
    setHidden('total_count', rowCount);
}

function attachDeleteHandler(button, index, itemTotal) {
    button.addEventListener('click', () => {
        button.closest('tr').remove();
        hiddenInputs.querySelectorAll(`[data-row="${index}"]`)
            .forEach(input => input.remove());

        runningSubtotal -= itemTotal;
        updateTotalCount();
        updateSummary();

        if (tableBody.querySelectorAll('tr[data-index]').length === 0) {
            emptyRow.style.display = '';
        }
    });
}

discountInput.addEventListener('input', updateSummary);
document.querySelectorAll('[name=overall_discount_type]').forEach(r => r.addEventListener('change', updateSummary));

// Validate customer is selected before submitting
document.getElementById('dbForm').addEventListener('submit', e => {
    if (!selectedCustomerId) {
        e.preventDefault();
        alert('Please select a pro customer before confirming the sale.');
        customerSearch.focus();
    }
});

form.addEventListener('submit', async e => {
    e.preventDefault();

    if (!selectedCustomerId) {
        alert('Please select a pro customer first.');
        return;
    }

    const name     = document.getElementById('productName').value.trim();
    const quantity = parseInt(document.getElementById('saleQuantity').value);

    if (!name || !quantity) return;

    const selectedType = medicineSearch ? medicineSearch.getSelectedType() : '';
    const res  = await fetch(
        `/get-pro-customer-price/?name=${encodeURIComponent(name)}&type=${encodeURIComponent(selectedType)}`
    );
    const data = await res.json();

    if (!data.found) {
        alert(`Medicine "${name}" not found in database.`);
        return;
    }

    if (quantity > data.stock) {
        alert(
            `Not enough stock for "${name}". ` +
            `Available: ${data.stock}, Requested: ${quantity}.`
        );
        return;
    }

    const price     = data.price;
    const itemTotal = price * quantity;
    const index     = rowCount;

    emptyRow.style.display = 'none';

    const row = document.createElement('tr');
    row.dataset.index = index;
    row.innerHTML = `
        <td style="font-weight:600;"></td>
        <td><span class="pill"></span></td>
        <td class="num">${quantity}</td>
        <td class="num">${currency(price)}</td>
        <td class="num">${currency(itemTotal)}</td>
        <td>
            <button type="button" class="row-delete">
                <svg viewBox="0 0 24 24" width="14" height="14" fill="none"
                    stroke="currentColor" stroke-width="2"
                    stroke-linecap="round" stroke-linejoin="round">
                    <path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1
                        2 2v2m3 0-1 14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2L4 6"/>
                </svg>
            </button>
        </td>
    `;
    row.cells[0].textContent = name;
    row.querySelector('.pill').textContent = data.product_type;
    tableBody.appendChild(row);
    attachDeleteHandler(row.querySelector('.row-delete'), index, itemTotal);

    // The view uses the medicine's own sale price
    const fields = { name, type: data.product_type, quantity };
    for (const [key, val] of Object.entries(fields)) {
        const input = document.createElement('input');
        input.type        = 'hidden';
        input.name        = `sale_${index}_${key}`;
        input.value       = val;
        input.dataset.row = index;
        hiddenInputs.appendChild(input);
    }

    runningSubtotal += itemTotal;
    rowCount++;
    updateTotalCount();
    updateSummary();
    if (medicineSearch) medicineSearch.reset();
    form.reset();
    document.getElementById('productName').focus();
});

function submitSale(shouldPrint) {
    const realRows = tableBody.querySelectorAll('tr[data-index]').length;
    if (realRows === 0) {
        alert('Please add at least one medicine before confirming.');
        return;
    }
    setHidden('print', shouldPrint ? '1' : '0');
    document.getElementById('dbForm').submit();
}