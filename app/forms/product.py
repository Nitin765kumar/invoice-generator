from decimal import Decimal

from flask_wtf import FlaskForm
from wtforms import DecimalField, SelectField, StringField, TextAreaField
from wtforms.fields import SelectChoice
from wtforms.validators import (
    DataRequired,
    InputRequired,
    Length,
    Optional,
    Regexp,
    StopValidation,
    ValidationError,
)

from ..models.product import ItemType
from ..services.gst_catalog import GST_RATE_OPTIONS, UNIT_OPTIONS, is_valid_hsn_sac
from .business import strip_spaces

MAX_AMOUNT = Decimal("9999999999.99")  # Numeric(12, 2) ki seema

ITEM_TYPE_CHOICES = [
    SelectChoice(ItemType.GOODS, "Goods (product)"),
    SelectChoice(ItemType.SERVICE, "Service"),
]
GST_RATE_CHOICES = [
    SelectChoice(value, label, optgroup=group)
    for value, label, group in GST_RATE_OPTIONS
]
UNIT_CHOICES = [SelectChoice(code, label) for code, label in UNIT_OPTIONS]


def money_validator(form, field):
    """Paise ka amount: finite, 0 ya zyada, aur adhiktam 2 decimal places."""
    value = field.data
    if value is None:
        return  # "Not a valid decimal" error WTForms khud de chuka hai

    if not value.is_finite():  # NaN, sNaN, Infinity
        raise StopValidation("Enter a valid amount.")
    if value.as_tuple().exponent < -2:
        raise ValidationError("Use at most 2 decimal places.")
    if value < 0:
        raise ValidationError("Amount cannot be negative.")
    if value > MAX_AMOUNT:
        raise ValidationError("Amount is too large.")


class ProductForm(FlaskForm):
    item_type = SelectField(
        "Type",
        choices=ITEM_TYPE_CHOICES,
        default=ItemType.GOODS,
        validators=[DataRequired()],
    )
    name = StringField(
        "Name",
        filters=[strip_spaces],
        validators=[DataRequired(), Length(max=150)],
    )
    description = TextAreaField(
        "Description",
        filters=[strip_spaces],
        validators=[Optional(), Length(max=500)],
        render_kw={"rows": 2},
    )
    hsn_sac = StringField(
        "HSN / SAC code",
        filters=[strip_spaces],
        validators=[
            Optional(),
            Regexp(r"^[0-9]{4,8}$", message="HSN / SAC must be 4 to 8 digits."),
        ],
    )
    unit = SelectField(
        "Unit",
        choices=UNIT_CHOICES,
        default="NOS",
        validators=[DataRequired()],
    )
    # InputRequired (DataRequired nahi): DataRequired Decimal("0") ko khaali maan leta hai
    rate = DecimalField(
        "Rate (excluding GST)",
        places=2,
        validators=[InputRequired(), money_validator],
        render_kw={"min": "0", "inputmode": "decimal"},
    )
    gst_rate = SelectField(
        "GST rate",
        choices=GST_RATE_CHOICES,
        default="18",
        validators=[DataRequired()],
    )

    def validate(self, extra_validators=None):
        """Pehle har field alag se, phir HSN / SAC ko item type ke saath cross-check."""
        if not super().validate(extra_validators=extra_validators):
            return False

        code = self.hsn_sac.data
        if code and not is_valid_hsn_sac(code, self.item_type.data):
            if self.item_type.data == ItemType.SERVICE:
                message = "A service SAC code has 6 digits and starts with 99."
            else:
                message = "A goods HSN code has 4, 6 or 8 digits."
            self.hsn_sac.errors = list(self.hsn_sac.errors) + [message]
            return False

        return True