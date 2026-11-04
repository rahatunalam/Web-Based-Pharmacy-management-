const form = document.getElementById('medicineForm');
const tableBody = document.getElementById('medicineTableBody');
const dbForm = document.getElementById('dbForm');

initMedicineSearch((medicine) => {
    // Pre-fill the medicine's last buy price, current sale price and type; all stay editable
    document.getElementById('price').value = (medicine.buy_price ?? medicine.price).toFixed(2);
    document.getElementById('salePrice').value = medicine.price.toFixed(2);
    const typeSelect = document.getElementById('productType');
    if ([...typeSelect.options].some(o => o.value === medicine.product_type)) {
        typeSelect.value = medicine.product_type;
    }
    document.getElementById('quantity').focus();
});

// Tracks how many rows have been added (never resets, even after deletes)
let rowCount = 0;

const currency = n => '৳' + n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });

// Values must not break out of the hidden inputs' value="..." attribute
const attr = v => String(v).replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;');

function attachDeleteHandler(button, index) {
  button.addEventListener('click', () => {
    button.closest('tr').remove();
    // Also remove the row's hidden inputs from dbForm
    document.getElementById('hiddenInputs').querySelectorAll(`[data-row="${index}"]`).forEach(input => input.remove());
    updateSummary();
  });
}

// Summary card: totals of the rows still in the table, then the overall discount on top
function updateSummary() {
  let total = 0, subtotal = 0;
  tableBody.querySelectorAll('tr').forEach(row => {
    total += parseFloat(row.dataset.total);
    subtotal += parseFloat(row.dataset.after);
  });
  const productDiscount = total - subtotal;

  const isPercent = document.querySelector('[name=overall_discount_type]:checked').value === 'percent';
  const discountInput = document.getElementById('overallDiscount');
  discountInput.max = isPercent ? 100 : '';
  let value = Math.max(parseFloat(discountInput.value) || 0, 0);
  if (isPercent) value = Math.min(value, 100);
  const overall = Math.min(isPercent ? subtotal * value / 100 : value, subtotal);

  document.getElementById('sumTotal').textContent = currency(total);
  document.getElementById('productDiscountLine').style.display = productDiscount > 0 ? '' : 'none';
  document.getElementById('sumProductDiscount').textContent = '- ' + currency(productDiscount);
  document.getElementById('sumOverallDiscount').textContent = '- ' + currency(overall);
  document.getElementById('sumAfter').textContent = currency(subtotal - overall);
}

document.getElementById('overallDiscount').addEventListener('input', updateSummary);
document.querySelectorAll('[name=overall_discount_type]').forEach(r => r.addEventListener('change', updateSummary));

// Django loops over row numbers 0..total_count-1 and skips the ones that were deleted
function updateTotalCount() {
  let countInput = document.getElementById('totalCount');
  if (!countInput) {
    countInput = document.createElement('input');
    countInput.type = 'hidden';
    countInput.name = 'total_count';
    countInput.id = 'totalCount';
    document.getElementById('hiddenInputs').appendChild(countInput);
  }
  countInput.value = rowCount;
}

form.addEventListener('submit', e => {
  e.preventDefault();

  const name = document.getElementById('productName').value.trim();
  const type = document.getElementById('productType').value;
  const quantity = parseFloat(document.getElementById('quantity').value);
  const price = parseFloat(document.getElementById('price').value);
  const salePriceRaw = document.getElementById('salePrice').value;
  const salePrice = salePriceRaw === '' ? null : parseFloat(salePriceRaw);
  const total_price = quantity * price;
  // Product discount: % of the row total or a ৳ amount; Django always receives the ৳ amount
  const discountIsPercent = document.querySelector('[name=row_discount_type]:checked').value === 'percent';
  const discountValue = Math.max(parseFloat(document.getElementById('discount').value) || 0, 0);
  const discount = Math.round(Math.min(discountIsPercent ? total_price * Math.min(discountValue, 100) / 100
                                                         : discountValue, total_price) * 100) / 100;
  const discountLabel = discountIsPercent && discountValue
    ? `<span style="color:var(--ink-faint); font-size:11.5px;">${Math.min(discountValue, 100)}% · </span>${currency(discount)}`
    : currency(discount);

  if (!name || !type || !quantity || isNaN(price)) return;

  const dis_price = total_price - discount;
  const index = rowCount;

  const row = document.createElement('tr');
  row.dataset.total = total_price;
  row.dataset.after = dis_price;
  row.innerHTML = `
    <td></td>
    <td><span class="pill"></span></td>
    <td class="num">${quantity}</td>
    <td class="num">${currency(price)}</td>
    <td class="num">${salePrice === null ? '<span style="color:var(--ink-faint)">keep current</span>' : currency(salePrice)}</td>
    <td class="num">${currency(total_price)}</td>
    <td class="num">${discountLabel}</td>
    <td class="num" style="font-weight:700;">${currency(dis_price)}</td>
    <td>
      <button type="button" class="row-delete" aria-label="Remove row">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2m3 0-1 14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2L4 6"/></svg>
      </button>
    </td>
  `;
  row.cells[0].textContent = name;
  row.querySelector('.pill').textContent = type;

  tableBody.appendChild(row);
  attachDeleteHandler(row.querySelector('.row-delete'), index);

  // Hidden inputs so Django can read this row
  document.getElementById('hiddenInputs').insertAdjacentHTML('beforeend', `
    <input type="hidden" name="medicine_${index}_name"       value="${attr(name)}"     data-row="${index}">
    <input type="hidden" name="medicine_${index}_type"       value="${attr(type)}"     data-row="${index}">
    <input type="hidden" name="medicine_${index}_quantity"   value="${quantity}"       data-row="${index}">
    <input type="hidden" name="medicine_${index}_price"      value="${price}"          data-row="${index}">
    <input type="hidden" name="medicine_${index}_sale_price" value="${salePrice ?? ''}" data-row="${index}">
    <input type="hidden" name="medicine_${index}_discount"   value="${discount}"       data-row="${index}">
  `);

  rowCount++;
  updateTotalCount();
  updateSummary();

  // Clear the entry fields but keep the chosen % / ৳ discount type for the next row
  form.reset();
  document.querySelector(`[name=row_discount_type][value=${discountIsPercent ? 'percent' : 'amount'}]`).checked = true;
  document.getElementById('discount').value = '0';
  document.getElementById('productName').focus();
});

// Company and invoice number sit in the page header; copy them into the save form
dbForm.addEventListener('submit', e => {
  const company = document.getElementById('companyName').value;
  if (!tableBody.querySelector('tr')) {
    e.preventDefault();
    alert('Please add at least one medicine before saving.');
    return;
  }
  if (!company) {
    e.preventDefault();
    alert('Please select a company before saving.');
    return;
  }
  document.getElementById('dbCompany').value = company;
  document.getElementById('dbInvoice').value = document.getElementById('invoiceNumber').value.trim();
});
