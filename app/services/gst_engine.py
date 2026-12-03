"""GST engine: invoice ka poora hisaab, sirf Decimal mein, bina database ya Flask ke.

Ye file akeli jagah hai jahan paise ka hisaab hota hai. Screen ka preview, server ka
save, PDF aur reports, sab isi se total lete hain, isliye kabhi alag nahi aate.

Har rule ke saath uska source likha hai. "Design choice" ka matlab hai ki ye kisi rule se
nahi liya gaya, ye hamara tay kiya hua tareeka hai, aur ise CA se confirm karna chahiye
(docs/CA_REVIEW.md dekho).

Hisaab ka order:
    1. Har line: amount = qty x rate, phir line ka discount        [Rule 46(j), 46(k)]
    2. Poore invoice ka discount lines mein baant diya jata hai    [design choice]
    3. Taxable value = amount - discount                           [Rule 46(k), Sec 15(3)(a)]
    4. Har line par tax, har component alag round hota hai         [design choice]
    5. Extra charges: apni GST rate, taxable hain                  [design choice]
    6. Grand total nearest rupee tak, fark alag "round off" line   [design choice]
"""

from dataclasses import dataclass
from decimal import (
    ROUND_DOWN,
    ROUND_HALF_UP,
    Decimal,
    InvalidOperation,
    localcontext,
)

from .gst_catalog import ALLOWED_GST_RATES
from .gst_identifiers import STATE_CODES

TWO_PLACES = Decimal("0.01")
ZERO = Decimal("0.00")
HUNDRED = Decimal("100")

MAX_MONEY = Decimal("9999999999.99")  # ek amount (rate, discount, charge) ki seema
MAX_QUANTITY = Decimal("9999999.999")
MAX_LINES = 1000
MAX_INVOICE_TOTAL = Decimal("99999999999.99")  # Numeric(14, 2) ke andar

SUPPLY_INTRA = "intra"  # CGST + SGST (ya UTGST)
SUPPLY_INTER = "inter"  # IGST
SUPPLY_NONE = "none"  # tax nahi lagta (unregistered ya composition: Bill of Supply)

# Bina legislature wale Union Territories mein SGST ki jagah UTGST lagta hai.
# Ye sirf naam (label) ke liye hai, hisaab same hai. CA se confirm karna.
UT_WITHOUT_LEGISLATURE = frozenset({"04", "26", "31", "35", "38"})


class GstEngineError(ValueError):
    """Hisaab ke input mein koi galti (galat amount, galat rate, aur aisa kuch)."""


# ---------------------------------------------------------------- input ki safai


def _decimal(value, name):
    """Decimal, int ya string chalta hai. float aur bool kabhi nahi (0.1 float mein exact nahi hota)."""
    if isinstance(value, (bool, float)):
        raise TypeError(f"{name} must be a Decimal (or str / int), never {type(value).__name__}")

    if isinstance(value, Decimal):
        number = value
    elif isinstance(value, int):
        number = Decimal(value)
    elif isinstance(value, str):
        try:
            number = Decimal(value.strip())
        except InvalidOperation:
            raise GstEngineError(f"{name} is not a valid number: {value!r}") from None
    else:
        raise TypeError(f"{name} must be a Decimal (or str / int), not {type(value).__name__}")

    if not number.is_finite():
        raise GstEngineError(f"{name} must be a finite number")
    return number


def _check_places(number, places, name):
    if number != number.quantize(Decimal(1).scaleb(-places)):
        raise GstEngineError(f"{name} can have at most {places} decimal places")


def _money(value, name):
    """0 ya zyada, adhiktam 2 decimal places. Result hamesha 2 places ka."""
    number = _decimal(value, name)
    if number < 0 or number > MAX_MONEY:
        raise GstEngineError(f"{name} must be between 0 and {MAX_MONEY}")
    _check_places(number, 2, name)
    return number.quantize(TWO_PLACES)


def _percent(value, name):
    number = _decimal(value, name)
    if number < 0 or number > HUNDRED:
        raise GstEngineError(f"{name} must be between 0 and 100")
    _check_places(number, 2, name)
    return number.quantize(TWO_PLACES)


def _gst_rate(value):
    number = _decimal(value, "gst_rate")
    if number < 0 or number > HUNDRED:
        raise GstEngineError("gst_rate must be between 0 and 100")
    _check_places(number, 2, "gst_rate")
    rate = number.quantize(TWO_PLACES)
    if rate not in ALLOWED_GST_RATES:
        raise GstEngineError(f"gst_rate {rate} is not an allowed GST rate")
    return rate


def _round_paisa(number):
    """Hamesha half-up (0.5 paisa ya zyada upar). Banker's rounding nahi."""
    return number.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


# ---------------------------------------------------------------------- input


@dataclass(frozen=True)
class LineInput:
    """Invoice ki ek line. rate GST ke bina hai."""

    quantity: Decimal
    rate: Decimal
    gst_rate: Decimal
    discount_percent: Decimal = Decimal("0")
    discount_amount: Decimal = Decimal("0")

    def __post_init__(self):
        quantity = _decimal(self.quantity, "quantity")
        if quantity <= 0 or quantity > MAX_QUANTITY:
            raise GstEngineError(f"quantity must be more than 0 and at most {MAX_QUANTITY}")
        _check_places(quantity, 3, "quantity")

        percent = _percent(self.discount_percent, "discount_percent")
        amount = _money(self.discount_amount, "discount_amount")
        if percent > 0 and amount > 0:
            raise GstEngineError("use either discount_percent or discount_amount, not both")

        object.__setattr__(self, "quantity", quantity)
        object.__setattr__(self, "rate", _money(self.rate, "rate"))
        object.__setattr__(self, "gst_rate", _gst_rate(self.gst_rate))
        object.__setattr__(self, "discount_percent", percent)
        object.__setattr__(self, "discount_amount", amount)


@dataclass(frozen=True)
class ChargeInput:
    """Extra charge (shipping, packing). Taxable hai, apni GST rate ke saath."""

    amount: Decimal
    gst_rate: Decimal
    label: str = ""

    def __post_init__(self):
        object.__setattr__(self, "amount", _money(self.amount, "charge amount"))
        object.__setattr__(self, "gst_rate", _gst_rate(self.gst_rate))


@dataclass(frozen=True)
class InvoiceInput:
    lines: tuple
    place_of_supply: str  # customer ka 2 digit state code
    supplier_state: str = None  # tumhare business ka state code (tax lagta ho to zaroori)
    charge_tax: bool = True  # False = Bill of Supply (unregistered / composition)
    discount_percent: Decimal = Decimal("0")  # poore invoice par
    discount_amount: Decimal = Decimal("0")
    charges: tuple = ()
    round_off: bool = True

    def __post_init__(self):
        lines = tuple(self.lines)
        charges = tuple(self.charges)

        if not lines:
            raise GstEngineError("an invoice needs at least one line")
        if len(lines) > MAX_LINES:
            raise GstEngineError(f"an invoice can have at most {MAX_LINES} lines")
        if not all(isinstance(line, LineInput) for line in lines):
            raise TypeError("lines must be LineInput objects")
        if not all(isinstance(charge, ChargeInput) for charge in charges):
            raise TypeError("charges must be ChargeInput objects")

        if not isinstance(self.charge_tax, bool) or not isinstance(self.round_off, bool):
            raise TypeError("charge_tax and round_off must be True or False")

        if self.place_of_supply not in STATE_CODES:
            raise GstEngineError(f"invalid place_of_supply: {self.place_of_supply!r}")
        if self.charge_tax and self.supplier_state not in STATE_CODES:
            raise GstEngineError("supplier_state is required when tax is charged")
        if self.supplier_state is not None and self.supplier_state not in STATE_CODES:
            raise GstEngineError(f"invalid supplier_state: {self.supplier_state!r}")

        percent = _percent(self.discount_percent, "invoice discount_percent")
        amount = _money(self.discount_amount, "invoice discount_amount")
        if percent > 0 and amount > 0:
            raise GstEngineError("use either discount_percent or discount_amount, not both")

        object.__setattr__(self, "lines", lines)
        object.__setattr__(self, "charges", charges)
        object.__setattr__(self, "discount_percent", percent)
        object.__setattr__(self, "discount_amount", amount)


# --------------------------------------------------------------------- result


@dataclass(frozen=True)
class LineResult:
    gross: Decimal  # qty x rate (discount se pehle)            [Rule 46(j)]
    line_discount: Decimal
    invoice_discount: Decimal  # poore invoice ke discount ka is line ka hissa
    taxable_value: Decimal  # discount ke baad                    [Rule 46(k)]
    gst_rate: Decimal  # jo rate asal mein lagi (tax nahi lagta to 0)  [Rule 46(l)]
    cgst: Decimal
    sgst: Decimal  # SGST ya UTGST
    igst: Decimal
    tax: Decimal  # cgst + sgst + igst                          [Rule 46(m)]
    total: Decimal  # taxable_value + tax


@dataclass(frozen=True)
class ChargeResult:
    label: str
    amount: Decimal
    taxable_value: Decimal
    gst_rate: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    tax: Decimal
    total: Decimal


@dataclass(frozen=True)
class RateSummary:
    """Ek GST rate ka jod (invoice par tax summary aur GSTR-1 jaisi reports ke liye)."""

    gst_rate: Decimal
    taxable_value: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    tax: Decimal


@dataclass(frozen=True)
class InvoiceResult:
    supply_type: str  # "intra", "inter" ya "none"
    state_tax_name: str  # "SGST" ya "UTGST" (sirf label)
    lines: tuple
    charges: tuple
    gross_total: Decimal  # lines ka amount, discount se pehle
    line_discounts: Decimal
    invoice_discount: Decimal
    total_discount: Decimal
    charges_total: Decimal
    taxable_value: Decimal  # lines + charges
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    total_tax: Decimal
    rate_summary: tuple
    total_before_round_off: Decimal
    round_off: Decimal
    grand_total: Decimal


# ------------------------------------------------------------------- hisaab


def state_tax_name(state_code):
    return "UTGST" if state_code in UT_WITHOUT_LEGISLATURE else "SGST"


def supply_type_for(supplier_state, place_of_supply, charge_tax=True):
    if not charge_tax:
        return SUPPLY_NONE
    return SUPPLY_INTRA if supplier_state == place_of_supply else SUPPLY_INTER


def _tax_components(taxable_value, gst_rate, supply_type):
    """(cgst, sgst, igst). Har component alag round hota hai, isliye CGST hamesha SGST ke barabar."""
    if supply_type == SUPPLY_NONE:
        return ZERO, ZERO, ZERO
    if supply_type == SUPPLY_INTRA:
        each = _round_paisa(taxable_value * (gst_rate / 2) / HUNDRED)
        return each, each, ZERO
    return ZERO, ZERO, _round_paisa(taxable_value * gst_rate / HUNDRED)


def _apportion(total, weights):
    """total ko weights ke hisaab se paise-paise mein baantta hai (largest remainder method).

    Baante hue hisson ka jod hamesha total ke barabar aata hai. Bacha hua paisa unko milta hai
    jinka fractional hissa sabse bada ho (barabar ho to pehli line ko).
    """
    weight_sum = sum(weights, ZERO)
    if total == 0 or weight_sum == 0:
        return [ZERO for _ in weights]

    with localcontext() as context:
        context.prec = 60
        exact = [total * weight / weight_sum for weight in weights]
        floors = [value.quantize(TWO_PLACES, rounding=ROUND_DOWN) for value in exact]
        remainders = [value - floor for value, floor in zip(exact, floors)]

    leftover_paise = int(((total - sum(floors, ZERO)) / TWO_PLACES).to_integral_value())
    order = sorted(range(len(weights)), key=lambda index: (-remainders[index], index))

    shares = list(floors)
    for index in order[:leftover_paise]:
        shares[index] += TWO_PLACES

    if sum(shares, ZERO) != total or any(s > w for s, w in zip(shares, weights)):
        raise RuntimeError("discount apportioning went wrong")  # kabhi nahi hona chahiye
    return shares


def calculate_invoice(invoice):
    """InvoiceInput se InvoiceResult. Koi float, koi database, koi random cheez nahi."""
    supply_type = supply_type_for(
        invoice.supplier_state, invoice.place_of_supply, invoice.charge_tax
    )

    # 1. Har line ka amount aur line ka discount
    grosses, line_discounts = [], []
    for line in invoice.lines:
        gross = _round_paisa(line.quantity * line.rate)
        if line.discount_percent > 0:
            discount = _round_paisa(gross * line.discount_percent / HUNDRED)
        else:
            discount = line.discount_amount
        if discount > gross:
            raise GstEngineError("a line discount cannot be more than the line amount")
        grosses.append(gross)
        line_discounts.append(discount)

    nets = [gross - discount for gross, discount in zip(grosses, line_discounts)]

    # 2. Poore invoice ka discount lines mein baanta jata hai
    net_total = sum(nets, ZERO)
    if invoice.discount_percent > 0:
        invoice_discount = _round_paisa(net_total * invoice.discount_percent / HUNDRED)
    else:
        invoice_discount = invoice.discount_amount
    if invoice_discount > net_total:
        raise GstEngineError("the invoice discount cannot be more than the invoice amount")
    shares = _apportion(invoice_discount, nets)

    # 3 aur 4. Taxable value aur tax, har line par
    line_results = []
    for line, gross, line_discount, net, share in zip(
        invoice.lines, grosses, line_discounts, nets, shares
    ):
        taxable = net - share
        cgst, sgst, igst = _tax_components(taxable, line.gst_rate, supply_type)
        tax = cgst + sgst + igst
        line_results.append(
            LineResult(
                gross=gross,
                line_discount=line_discount,
                invoice_discount=share,
                taxable_value=taxable,
                gst_rate=ZERO if supply_type == SUPPLY_NONE else line.gst_rate,
                cgst=cgst,
                sgst=sgst,
                igst=igst,
                tax=tax,
                total=taxable + tax,
            )
        )

    # 5. Extra charges (discount nahi lagta, apni GST rate lagti hai)
    charge_results = []
    for charge in invoice.charges:
        cgst, sgst, igst = _tax_components(charge.amount, charge.gst_rate, supply_type)
        tax = cgst + sgst + igst
        charge_results.append(
            ChargeResult(
                label=charge.label,
                amount=charge.amount,
                taxable_value=charge.amount,
                gst_rate=ZERO if supply_type == SUPPLY_NONE else charge.gst_rate,
                cgst=cgst,
                sgst=sgst,
                igst=igst,
                tax=tax,
                total=charge.amount + tax,
            )
        )

    # Jod: har cheez un rounded lines ka jod hai jo screen aur PDF par dikhengi
    parts = line_results + charge_results
    taxable_value = sum((part.taxable_value for part in parts), ZERO)
    cgst = sum((part.cgst for part in parts), ZERO)
    sgst = sum((part.sgst for part in parts), ZERO)
    igst = sum((part.igst for part in parts), ZERO)
    total_tax = cgst + sgst + igst

    by_rate = {}
    for part in parts:
        by_rate.setdefault(part.gst_rate, []).append(part)
    rate_summary = tuple(
        RateSummary(
            gst_rate=rate,
            taxable_value=sum((p.taxable_value for p in group), ZERO),
            cgst=sum((p.cgst for p in group), ZERO),
            sgst=sum((p.sgst for p in group), ZERO),
            igst=sum((p.igst for p in group), ZERO),
            tax=sum((p.tax for p in group), ZERO),
        )
        for rate, group in sorted(by_rate.items())
    )

    # 6. Grand total aur round off
    total_before_round_off = taxable_value + total_tax
    if invoice.round_off:
        grand_total = total_before_round_off.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        grand_total = grand_total.quantize(TWO_PLACES)
        round_off = grand_total - total_before_round_off
    else:
        grand_total = total_before_round_off
        round_off = ZERO

    if grand_total > MAX_INVOICE_TOTAL:
        raise GstEngineError(f"the invoice total cannot be more than {MAX_INVOICE_TOTAL}")

    line_discount_total = sum(line_discounts, ZERO)
    return InvoiceResult(
        supply_type=supply_type,
        state_tax_name=state_tax_name(invoice.place_of_supply),
        lines=tuple(line_results),
        charges=tuple(charge_results),
        gross_total=sum(grosses, ZERO),
        line_discounts=line_discount_total,
        invoice_discount=invoice_discount,
        total_discount=line_discount_total + invoice_discount,
        charges_total=sum((c.amount for c in invoice.charges), ZERO),
        taxable_value=taxable_value,
        cgst=cgst,
        sgst=sgst,
        igst=igst,
        total_tax=total_tax,
        rate_summary=rate_summary,
        total_before_round_off=total_before_round_off,
        round_off=round_off,
        grand_total=grand_total,
    )