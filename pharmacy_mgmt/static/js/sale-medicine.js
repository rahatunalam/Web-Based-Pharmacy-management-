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

function setHidden(name, value) {
    let input = document.getElementById('hidden_' + name);
    if (!input) {
        input        = document.createElement('input');
        input.type   = 'hidden';
        input.id     = 'hidden_' + name;
        input.name   = name;
        hiddenInputs.appendChild(input);
    }
    input.value = value;
}

function updateTotalCount() {
    // Django loops over row numbers 0..total_count-1 and skips the ones that were deleted
    setHidden('total_count', rowCount);

    // Keep the # column 1..n after rows are removed
    tableBody.querySelectorAll('tr[data-index]').forEach((row, i) => { row.cells[0].textContent = i + 1; });

    // Update the badge in the card header
    const count = tableBody.querySelectorAll('tr[data-index]').length;
    const badge = document.getElementById('itemCount');
    if (badge) badge.textContent = count + (count === 1 ? ' item' : ' items');
}

function attachDeleteHandler(button, index, itemTotal) {
    button.addEventListener('click', () => {
        button.closest('tr').remove();
        hiddenInputs.querySelectorAll(`[data-row="${index}"]`)
            .forEach(input => input.remove());

        runningSubtotal -= itemTotal;
        updateTotalCount();
        updateSummary();

        // Show empty message again if no rows left
        if (emptyRow && tableBody.querySelectorAll('tr[data-index]').length === 0) {
            emptyRow.style.display = '';
        }
    });
}

discountInput.addEventListener('input', updateSummary);
document.querySelectorAll('[name=overall_discount_type]').forEach(r => r.addEventListener('change', updateSummary));

// Store the autocomplete instance so we can read the type
const medicineSearch = initMedicineSearch((medicine) => {
    document.getElementById('saleQuantity').focus();
});

form.addEventListener('submit', async e => {
    e.preventDefault();

    const name     = document.getElementById('productName').value.trim();
    const quantity = parseInt(document.getElementById('saleQuantity').value);

    if (!name || !quantity) return;

    // ✅ read the type that was selected from the dropdown
    const selectedType = medicineSearch ? medicineSearch.getSelectedType() : '';

    const response = await fetch(
        `/get-medicine-price/?name=${encodeURIComponent(name)}&type=${encodeURIComponent(selectedType)}`
    );
    const data = await response.json();

    if (!data.found) {
        alert(`Medicine "${name}" not found in database.`);
        return;
    }

    if (quantity > data.stock) {
        alert(
            `Not enough stock for "${name}" (${data.product_type}). ` +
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
        <td style="color:var(--ink-faint); font-size:12px;"></td>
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
    row.cells[1].textContent = name;
    row.querySelector('.pill').textContent = data.product_type;
    tableBody.appendChild(row);
    attachDeleteHandler(row.querySelector('.row-delete'), index, itemTotal);

    // Hidden inputs so the view can read this row (it uses the medicine's own sale price)
    const fields = { name, type: data.product_type, quantity };
    for (const [key, val] of Object.entries(fields)) {
        const input       = document.createElement('input');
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

    // ✅ reset the selected type after adding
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
