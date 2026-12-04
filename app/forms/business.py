from flask_wtf import FlaskForm
from wtforms import EmailField, SelectField, StringField
from wtforms.fields import SelectChoice
from wtforms.validators import DataRequired, Length, Optional, Regexp, ValidationError

from ..services.gst_identifiers import (
    PAN_PATTERN,
    STATE_CHOICES,
    is_valid_gstin,
)

EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"

# Dropdown ke options: pehla khaali "Select state", phir saare states.
# (WTForms ka naya SelectChoice format, tuples deprecated hain.)
STATE_OPTIONS = [SelectChoice("", "Select state")] + [
    SelectChoice(code, label) for code, label in STATE_CHOICES
]


def strip_spaces(value):
    return value.strip() if isinstance(value, str) else value


def strip_upper(value):
    return value.strip().upper() if isinstance(value, str) else value


def gstin_validator(form, field):
    if not is_valid_gstin(field.data):
        raise ValidationError(
            "Enter a valid GSTIN. Check every character, the last one is a checksum."
        )


class BusinessProfileForm(FlaskForm):
    name = StringField(
        "Business name",
        filters=[strip_spaces],
        validators=[DataRequired(), Length(max=150)],
    )
    # Max 5: invoice number (PREFIX/26-27/0001) 16 character se zyada nahi ho sakta (Rule 46)
    invoice_prefix = StringField(
        "Invoice prefix",
        filters=[strip_upper],
        validators=[
            DataRequired(),
            Regexp(
                r"^[A-Z0-9-]{1,5}$",
                message="Use 1 to 5 letters, numbers or hyphens.",
            ),
        ],
        render_kw={"maxlength": 5},
    )

    gstin = StringField(
        "GSTIN",
        filters=[strip_upper],
        validators=[Optional(), gstin_validator],
    )
    pan = StringField(
        "PAN",
        filters=[strip_upper],
        validators=[
            Optional(),
            Regexp(PAN_PATTERN, message="Enter a valid 10-character PAN."),
        ],
    )

    address_line1 = StringField(
        "Address line 1",
        filters=[strip_spaces],
        validators=[DataRequired(), Length(max=200)],
    )
    address_line2 = StringField(
        "Address line 2",
        filters=[strip_spaces],
        validators=[Optional(), Length(max=200)],
    )
    city = StringField(
        "City",
        filters=[strip_spaces],
        validators=[DataRequired(), Length(max=100)],
    )
    state_code = SelectField(
        "State",
        choices=STATE_OPTIONS,
        validators=[DataRequired(message="Select your state.")],
    )
    pincode = StringField(
        "Pincode",
        filters=[strip_spaces],
        validators=[
            DataRequired(),
            Regexp(r"^[1-9][0-9]{5}$", message="Enter a valid 6-digit pincode."),
        ],
    )

    phone = StringField(
        "Phone",
        filters=[strip_spaces],
        validators=[
            Optional(),
            Regexp(
                r"^\+?[0-9][0-9 \-]{6,17}$",
                message="Enter a valid phone number.",
            ),
        ],
    )
    email = EmailField(
        "Business email",
        filters=[strip_spaces],
        validators=[
            Optional(),
            Length(max=255),
            Regexp(EMAIL_PATTERN, message="Enter a valid email address."),
        ],
    )

    def validate(self, extra_validators=None):
        """Pehle har field alag se, phir GSTIN ke saath cross-check."""
        if not super().validate(extra_validators=extra_validators):
            return False

        gstin = self.gstin.data
        if not gstin:
            return True

        valid = True
        if gstin[:2] != self.state_code.data:
            self.state_code.errors = list(self.state_code.errors) + [
                "State must match the first two digits of your GSTIN."
            ]
            valid = False
        if self.pan.data and self.pan.data != gstin[2:12]:
            self.pan.errors = list(self.pan.errors) + [
                "PAN must match the PAN inside your GSTIN."
            ]
            valid = False
        return valid