import random
from dataclasses import FrozenInstanceError, fields
from decimal import Decimal as D

import pytest

from app.services.gst_catalog import ALLOWED_GST_RATES
from app.services.gst_engine import (
    ChargeInput,
    GstEngineError,
    InvoiceInput,
    LineInput,
    calculate_invoice,
    state_tax_name,
    supply_type_for,
)

MAHARASHTRA = "27"
UTTAR_PRADESH = "09"


def line(quantity="1", rate="100.00", gst="18", **kwargs):
    return LineInput(D(quantity), D(rate), D(gst), **kwargs)


def invoice(lines, place=MAHARASHTRA, supplier=MAHARASHTRA, **kwargs):
    return InvoiceInput(lines=lines, place_of_supply=place, supplier_state=supplier, **kwargs)


def worked_example_lines():
    return [
        LineInput(D("10"), D("1250.50"), D("18")),  # Steel Rod
        LineInput(D("1"), D("40000"), D("5")),  # Machine
    ]


# ------------------------------------------------ CGST ke discussion wala example


def test_worked_example_intra_state():
    result = calculate_invoice(
        invoice(worked_example_lines(), discount_percent=D("10"))
    )
    rod, machine = result.lines

    assert result.supply_type == "intra"
    assert (rod.gross, machine.gross) == (D("12505.00"), D("40000.00"))
    assert (rod.invoice_discount, machine.invoice_discount) == (D("1250.50"), D("4000.00"))
    assert (rod.taxable_value, machine.taxable_value) == (D("11254.50"), D("36000.00"))

    # 11254.50 x 9% = 1012.905, half-up se 1012.91
    assert (rod.cgst, rod.sgst, rod.igst) == (D("1012.91"), D("1012.91"), D("0.00"))
    assert (machine.cgst, machine.sgst) == (D("900.00"), D("900.00"))
    assert rod.tax == D("2025.82")

    assert result.gross_total == D("52505.00")
    assert result.invoice_discount == D("5250.50")
    assert result.taxable_value == D("47254.50")
    assert result.cgst == D("1912.91")
    assert result.sgst == D("1912.91")
    assert result.total_tax == D("3825.82")
    assert result.total_before_round_off == D("51080.32")
    assert result.round_off == D("-0.32")
    assert result.grand_total == D("51080.00")


def test_worked_example_inter_state_uses_igst():
    result = calculate_invoice(
        invoice(worked_example_lines(), place=UTTAR_PRADESH, discount_percent=D("10"))
    )
    rod, machine = result.lines

    assert result.supply_type == "inter"
    assert (rod.cgst, rod.sgst) == (D("0.00"), D("0.00"))
    assert rod.igst == D("2025.81")  # seedha 18%, isliye intra se 1 paisa kam
    assert machine.igst == D("1800.00")
    assert result.igst == D("3825.81")
    assert result.total_before_round_off == D("51080.31")
    assert result.round_off == D("-0.31")
    assert result.grand_total == D("51080.00")


def test_rate_summary_groups_by_gst_rate():
    result = calculate_invoice(
        invoice(worked_example_lines(), discount_percent=D("10"))
    )
    five, eighteen = result.rate_summary

    assert five.gst_rate == D("5.00")
    assert (five.taxable_value, five.cgst, five.sgst) == (D("36000.00"), D("900.00"), D("900.00"))
    assert eighteen.gst_rate == D("18.00")
    assert eighteen.taxable_value == D("11254.50")
    assert eighteen.tax == D("2025.82")


# ---------------------------------------------------------------- supply type


def test_supply_type_rules():
    assert supply_type_for("27", "27") == "intra"
    assert supply_type_for("27", "09") == "inter"
    assert supply_type_for("27", "27", charge_tax=False) == "none"
    assert supply_type_for(None, "27", charge_tax=False) == "none"


def test_utgst_label_for_union_territories_without_legislature():
    assert state_tax_name("27") == "SGST"
    assert state_tax_name("07") == "SGST"  # Delhi
    assert state_tax_name("04") == "UTGST"  # Chandigarh
    result = calculate_invoice(invoice([line()], place="04", supplier="04"))
    assert result.state_tax_name == "UTGST"


# ------------------------------------------------------------------- no tax


def test_bill_of_supply_charges_no_tax():
    result = calculate_invoice(
        InvoiceInput(
            lines=[line(rate="999.99", gst="18")],
            place_of_supply=UTTAR_PRADESH,
            supplier_state=None,
            charge_tax=False,
        )
    )

    assert result.supply_type == "none"
    assert (result.cgst, result.sgst, result.igst, result.total_tax) == (D("0.00"),) * 4
    assert result.lines[0].gst_rate == D("0.00")  # jo rate asal mein lagi
    assert result.rate_summary[0].gst_rate == D("0.00")
    assert result.taxable_value == D("999.99")
    assert result.grand_total == D("1000.00")
    assert result.round_off == D("0.01")


# ------------------------------------------------------------------ rounding


def test_tax_rounding_is_half_up_not_bankers():
    # 10.10 x 5% = 0.505 -> half-up 0.51 (banker's rounding 0.50 deta)
    inter = calculate_invoice(invoice([line(rate="10.10", gst="5")], place=UTTAR_PRADESH))
    assert inter.lines[0].igst == D("0.51")

    # Intra mein har component alag round hota hai: 10.10 x 2.5% = 0.2525 -> 0.25
    intra = calculate_invoice(invoice([line(rate="10.10", gst="5")]))
    assert (intra.lines[0].cgst, intra.lines[0].sgst) == (D("0.25"), D("0.25"))
    assert intra.lines[0].tax == D("0.50")


def test_line_amount_rounds_half_up():
    # 2.5 x 0.15 = 0.375 -> 0.38
    result = calculate_invoice(invoice([line(quantity="2.5", rate="0.15", gst="0")]))
    assert result.lines[0].gross == D("0.38")


def test_round_off_is_half_up_to_nearest_rupee():
    def grand(rate):
        return calculate_invoice(
            InvoiceInput(
                lines=[line(rate=rate)], place_of_supply=MAHARASHTRA, charge_tax=False
            )
        )

    up = grand("100.50")
    assert (up.grand_total, up.round_off) == (D("101.00"), D("0.50"))
    down = grand("100.49")
    assert (down.grand_total, down.round_off) == (D("100.00"), D("-0.49"))
    exact = grand("100.00")
    assert (exact.grand_total, exact.round_off) == (D("100.00"), D("0.00"))


def test_round_off_can_be_switched_off():
    result = calculate_invoice(
        invoice(worked_example_lines(), discount_percent=D("10"), round_off=False)
    )
    assert result.grand_total == D("51080.32")
    assert result.round_off == D("0.00")


@pytest.mark.parametrize(
    "gst, expected_inter, expected_each_intra",
    [
        ("0.25", "25.00", "12.50"),
        ("1.5", "150.00", "75.00"),
        ("3", "300.00", "150.00"),
        ("40", "4000.00", "2000.00"),
        ("0", "0.00", "0.00"),
    ],
)
def test_special_and_zero_rates(gst, expected_inter, expected_each_intra):
    inter = calculate_invoice(invoice([line(rate="10000", gst=gst)], place=UTTAR_PRADESH))
    assert inter.lines[0].igst == D(expected_inter)

    intra = calculate_invoice(invoice([line(rate="10000", gst=gst)]))
    assert intra.lines[0].cgst == D(expected_each_intra)
    assert intra.lines[0].sgst == D(expected_each_intra)


# ------------------------------------------------------------------ discounts


def test_line_percent_and_amount_discounts():
    percent = calculate_invoice(
        invoice([line(quantity="3", rate="100", discount_percent=D("10"))])
    )
    assert percent.lines[0].gross == D("300.00")
    assert percent.lines[0].line_discount == D("30.00")
    assert percent.lines[0].taxable_value == D("270.00")

    amount = calculate_invoice(
        invoice([line(quantity="3", rate="100", discount_amount=D("45.50"))])
    )
    assert amount.lines[0].taxable_value == D("254.50")


def test_tax_is_charged_on_value_after_discount():
    result = calculate_invoice(
        invoice([line(rate="1000", discount_percent=D("10"))], place=UTTAR_PRADESH)
    )
    assert result.lines[0].taxable_value == D("900.00")
    assert result.lines[0].igst == D("162.00")  # 900 ka 18%, 1000 ka nahi


def test_invoice_discount_is_split_exactly_with_leftover_paisa():
    # 10.00 ko teen barabar lines mein: 3.33 + 3.33 + 3.33 = 9.99, bacha 1 paisa pehli line ko
    result = calculate_invoice(
        InvoiceInput(
            lines=[line(), line(), line()],
            place_of_supply=MAHARASHTRA,
            charge_tax=False,
            discount_amount=D("10.00"),
        )
    )
    shares = [part.invoice_discount for part in result.lines]
    assert shares == [D("3.34"), D("3.33"), D("3.33")]
    assert sum(shares) == D("10.00")


def test_leftover_paisa_goes_to_the_biggest_remainder():
    # 10.00 ko 100 aur 200 mein: 3.3333 aur 6.6666. Bacha paisa dusri line ko (remainder bada).
    result = calculate_invoice(
        InvoiceInput(
            lines=[line(rate="100"), line(rate="200")],
            place_of_supply=MAHARASHTRA,
            charge_tax=False,
            discount_amount=D("10.00"),
        )
    )
    shares = [part.invoice_discount for part in result.lines]
    assert shares == [D("3.33"), D("6.67")]


def test_hundred_percent_invoice_discount():
    result = calculate_invoice(invoice(worked_example_lines(), discount_percent=D("100")))
    assert result.taxable_value == D("0.00")
    assert result.total_tax == D("0.00")
    assert result.grand_total == D("0.00")


def test_invoice_discount_is_applied_after_line_discounts():
    result = calculate_invoice(
        InvoiceInput(
            lines=[line(rate="200", discount_percent=D("50"))],  # 200 se 100
            place_of_supply=MAHARASHTRA,
            charge_tax=False,
            discount_percent=D("10"),
        )
    )
    assert result.lines[0].line_discount == D("100.00")
    assert result.lines[0].invoice_discount == D("10.00")  # 100 ka 10%
    assert result.lines[0].taxable_value == D("90.00")


def test_zero_rate_lines_do_not_break_discount_split():
    result = calculate_invoice(
        invoice([line(rate="0"), line(rate="100")], discount_amount=D("10.00"))
    )
    assert result.lines[0].invoice_discount == D("0.00")
    assert result.lines[1].invoice_discount == D("10.00")


def test_discount_larger_than_amount_is_rejected():
    with pytest.raises(GstEngineError):
        calculate_invoice(invoice([line(rate="100", discount_amount=D("100.01"))]))
    with pytest.raises(GstEngineError):
        calculate_invoice(invoice([line(rate="100")], discount_amount=D("100.01")))


def test_percent_and_amount_discount_together_are_rejected():
    with pytest.raises(GstEngineError):
        line(discount_percent=D("5"), discount_amount=D("5"))
    with pytest.raises(GstEngineError):
        invoice([line()], discount_percent=D("5"), discount_amount=D("5"))


# ------------------------------------------------------------- extra charges


def test_extra_charge_is_taxable_with_its_own_rate_and_gets_no_discount():
    result = calculate_invoice(
        invoice(
            [line(rate="1000", gst="5")],
            discount_percent=D("10"),
            charges=[ChargeInput(D("500.00"), D("18"), "Shipping")],
        )
    )
    charge = result.charges[0]

    assert result.lines[0].taxable_value == D("900.00")  # charge par discount nahi
    assert charge.taxable_value == D("500.00")
    assert (charge.cgst, charge.sgst) == (D("45.00"), D("45.00"))
    assert result.charges_total == D("500.00")
    assert result.taxable_value == D("1400.00")
    assert result.total_tax == D("45.00") + D("90.00")  # line 5% (45.00) + charge 18% (90.00)


def test_charge_and_line_with_same_rate_share_one_summary_row():
    result = calculate_invoice(
        invoice([line(rate="1000", gst="18")], charges=[ChargeInput(D("100"), D("18"))])
    )
    assert len(result.rate_summary) == 1
    assert result.rate_summary[0].taxable_value == D("1100.00")


# --------------------------------------------------------- Decimal-only guard


@pytest.mark.parametrize(
    "build",
    [
        lambda: LineInput(1.5, D("10"), D("18")),
        lambda: LineInput(D("1"), 10.5, D("18")),
        lambda: LineInput(D("1"), D("10"), 18.0),
        lambda: LineInput(D("1"), D("10"), D("18"), discount_percent=5.0),
        lambda: LineInput(D("1"), D("10"), D("18"), discount_amount=1.0),
        lambda: ChargeInput(10.0, D("18")),
        lambda: LineInput(True, D("10"), D("18")),
        lambda: LineInput(None, D("10"), D("18")),
    ],
)
def test_floats_bools_and_none_are_refused(build):
    with pytest.raises(TypeError):
        build()


def test_strings_and_ints_are_accepted():
    result = calculate_invoice(invoice([LineInput("2.5", "10.50", "18")], place=UTTAR_PRADESH))
    assert result.lines[0].gross == D("26.25")
    assert calculate_invoice(invoice([LineInput(2, 10, 18)])).lines[0].gross == D("20.00")


@pytest.mark.parametrize(
    "build",
    [
        lambda: LineInput("NaN", D("10"), D("18")),
        lambda: LineInput(D("1"), "Infinity", D("18")),
        lambda: LineInput(D("1"), "sNaN", D("18")),
        lambda: LineInput(D("1"), "abc", D("18")),
        lambda: LineInput(D("1"), D("10.001"), D("18")),  # 3 decimal rate
        lambda: LineInput(D("1.0001"), D("10"), D("18")),  # 4 decimal quantity
        lambda: LineInput(D("0"), D("10"), D("18")),  # zero quantity
        lambda: LineInput(D("-1"), D("10"), D("18")),
        lambda: LineInput(D("1"), D("-10"), D("18")),
        lambda: LineInput(D("1"), D("99999999999"), D("18")),  # bahut bada
        lambda: LineInput(D("1"), D("10"), D("18"), discount_percent=D("100.01")),
        lambda: LineInput(D("1"), D("10"), D("18"), discount_percent=D("-1")),
        lambda: ChargeInput(D("-5"), D("18")),
    ],
)
def test_bad_numbers_are_rejected(build):
    with pytest.raises(GstEngineError):
        build()


@pytest.mark.parametrize("rate", ["12", "28", "7", "-5", "100", "18.5", "abc"])
def test_gst_rate_must_be_an_allowed_slab(rate):
    with pytest.raises(GstEngineError):
        LineInput(D("1"), D("10"), rate)
    with pytest.raises(GstEngineError):
        ChargeInput(D("10"), rate)


def test_every_allowed_rate_is_accepted_even_with_trailing_zeros():
    for rate in ALLOWED_GST_RATES:
        with_zeros = str(rate.quantize(D("0.01")))  # jaise "1.50", "18.00"
        assert LineInput(D("1"), D("10"), with_zeros).gst_rate == rate.quantize(D("0.01"))


# ------------------------------------------------------------ invoice input


def test_state_codes_are_validated():
    with pytest.raises(GstEngineError):
        InvoiceInput(lines=[line()], place_of_supply="99", supplier_state="27")
    with pytest.raises(GstEngineError):
        InvoiceInput(lines=[line()], place_of_supply="27", supplier_state="25")
    with pytest.raises(GstEngineError):  # tax lagta hai to supplier state zaroori
        InvoiceInput(lines=[line()], place_of_supply="27", supplier_state=None)
    # Tax nahi lagta to supplier state ki zaroorat nahi
    InvoiceInput(lines=[line()], place_of_supply="27", supplier_state=None, charge_tax=False)


def test_invoice_needs_lines_and_limits_their_count():
    with pytest.raises(GstEngineError):
        invoice([])
    with pytest.raises(GstEngineError):
        invoice([line()] * 1001)
    assert len(calculate_invoice(invoice([line()] * 1000)).lines) == 1000


def test_lines_must_be_line_objects_and_flags_must_be_bool():
    with pytest.raises(TypeError):
        invoice(["not a line"])
    with pytest.raises(TypeError):
        invoice([line()], charges=["not a charge"])
    with pytest.raises(TypeError):
        invoice([line()], round_off="yes")
    with pytest.raises(TypeError):
        invoice([line()], charge_tax=1)


def test_invoice_total_cannot_overflow_the_database_column():
    huge = [line(quantity="9999999", rate="9999999999.99", gst="0") for _ in range(2)]
    with pytest.raises(GstEngineError):
        calculate_invoice(invoice(huge))


def test_inputs_and_results_are_immutable():
    result = calculate_invoice(invoice([line()]))
    with pytest.raises(FrozenInstanceError):
        result.grand_total = D("1")
    with pytest.raises(FrozenInstanceError):
        line().rate = D("1")


# ----------------------------------------------------------------- invariants


def money_fields(result):
    names = [
        "gross_total", "line_discounts", "invoice_discount", "total_discount", "charges_total",
        "taxable_value", "cgst", "sgst", "igst", "total_tax", "total_before_round_off",
        "grand_total",
    ]
    values = [getattr(result, name) for name in names]
    for part in result.lines + result.charges + result.rate_summary:
        values += [getattr(part, f.name) for f in fields(part) if f.name not in ("label",)]
    return values


def random_invoice(rng):
    rates = sorted(ALLOWED_GST_RATES)
    lines = []
    for _ in range(rng.randint(1, 6)):
        kwargs = {}
        choice = rng.random()
        if choice < 0.25:
            kwargs["discount_percent"] = D(rng.randint(0, 100))
        elif choice < 0.4:
            kwargs["discount_amount"] = D("0.01")
        lines.append(
            LineInput(
                D(rng.randint(1, 5000)) / 1000 if rng.random() < 0.5 else D(rng.randint(1, 50)),
                D(rng.randint(0, 5_000_000)) / 100,
                rng.choice(rates),
                **kwargs,
            )
        )
    charges = [
        ChargeInput(D(rng.randint(0, 200_000)) / 100, rng.choice(rates))
        for _ in range(rng.randint(0, 3))
    ]
    discount = {}
    if rng.random() < 0.5:
        discount["discount_percent"] = D(rng.randint(0, 100)) / (1 if rng.random() < 0.5 else 4)
    return InvoiceInput(
        lines=lines,
        charges=charges,
        place_of_supply=rng.choice(["27", "09", "04", "07"]),
        supplier_state="27",
        charge_tax=rng.random() < 0.9,
        round_off=rng.random() < 0.8,
        **discount,
    )


def test_invariants_hold_for_many_random_invoices():
    rng = random.Random(20261202)
    for _ in range(1500):
        data = random_invoice(rng)
        try:
            result = calculate_invoice(data)
        except GstEngineError:
            continue  # e.g. discount > amount, ye jaayaz error hai

        lines, charges = result.lines, result.charges

        # Koi float nahi, har paisa 2 decimal places ka, kuch negative nahi
        for value in money_fields(result) + [result.round_off]:
            assert isinstance(value, D)
            assert value.as_tuple().exponent == -2
        assert all(value >= 0 for value in money_fields(result))  # round_off negative ho sakta hai

        # Discount ka hisaab
        assert sum(p.invoice_discount for p in lines) == result.invoice_discount
        assert sum(p.line_discount for p in lines) == result.line_discounts
        assert result.total_discount == result.line_discounts + result.invoice_discount
        assert result.gross_total - result.total_discount == sum(p.taxable_value for p in lines)

        # Taxable value aur tax
        assert result.taxable_value == sum(p.taxable_value for p in lines) + result.charges_total
        assert result.cgst == sum(p.cgst for p in lines + charges)
        assert result.total_tax == result.cgst + result.sgst + result.igst
        assert all(p.cgst == p.sgst for p in lines + charges)  # CGST hamesha SGST ke barabar
        assert all(p.tax == p.cgst + p.sgst + p.igst for p in lines + charges)

        # Supply type ke hisaab se kaun sa tax
        if result.supply_type == "intra":
            assert result.igst == 0
        elif result.supply_type == "inter":
            assert result.cgst == 0 and result.sgst == 0
        else:
            assert result.total_tax == 0

        # Rate summary, lines aur charges ka hi jod hai
        assert sum(r.taxable_value for r in result.rate_summary) == result.taxable_value
        assert sum(r.tax for r in result.rate_summary) == result.total_tax
        assert len({r.gst_rate for r in result.rate_summary}) == len(result.rate_summary)

        # Grand total
        assert result.total_before_round_off == result.taxable_value + result.total_tax
        assert result.grand_total == result.total_before_round_off + result.round_off
        if data.round_off:
            assert result.grand_total == result.grand_total.to_integral_value()
            assert abs(result.round_off) <= D("0.50")
        else:
            assert result.round_off == D("0.00")


def test_result_is_deterministic():
    data = invoice(worked_example_lines(), discount_percent=D("10"))
    assert calculate_invoice(data) == calculate_invoice(data)