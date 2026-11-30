from flask_wtf import FlaskForm
from wtforms import EmailField, SelectField, StringField
from wtforms.fields import SelectChoice
from wtforms.validators import DataRequired, Length, Optional, Regexp

# Business form ke saath shared cheezein (baad mein forms/common.py mein le jayenge)
from ..services.gst_identifiers import PAN_PATTERN
from .business import (
    EMAIL_PATTERN,
    STATE_OPTIONS,
    gstin_validator,
    strip_spaces,
    strip_upper,
)

REGISTRATION_OPTIONS = [
    SelectChoice("registered", "Registered (has GSTIN)"),
    SelectChoice("unregistered", "Unregistered (no GSTIN)"),
]


def _add_error(field, message):
    field.errors = list(field.errors) + [message]


class CustomerForm(FlaskForm):
    registration_type = SelectField(
        "GST registration",
        choices=REGISTRATION_OPTIONS,
        default="registered",
        validators=[DataRequired()],
    )
    name = StringField(
        "Customer name",
        filters=[strip_spaces],
        validators=[DataRequired(), Length(max=150)],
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
        validators=[Optional(), Length(max=200)],
    )
    address_line2 = StringField(
        "Address line 2",
        filters=[strip_spaces],
        validators=[Optional(), Length(max=200)],
    )
    city = StringField(
        "City",
        filters=[strip_spaces],
        validators=[Optional(), Length(max=100)],
    )
    state_code = SelectField(
        "State",
        choices=STATE_OPTIONS,
        validators=[DataRequired(message="Select the customer's state.")],
    )
    pincode = StringField(
        "Pincode",
        filters=[strip_spaces],
        validators=[
            Optional(),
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
        "Email",
        filters=[strip_spaces],
        validators=[
            Optional(),
            Length(max=255),
            Regexp(EMAIL_PATTERN, message="Enter a valid email address."),
        ],
    )

    def validate(self, extra_validators=None):
        """Pehle har field alag se, phir registration type aur GSTIN ka cross-check."""
        if not super().validate(extra_validators=extra_validators):
            return False

        gstin = self.gstin.data
        valid = True

        if self.registration_type.data == "registered":
            if not gstin:
                _add_error(self.gstin, "GSTIN is required for a registered customer.")
                return False
            if gstin[:2] != self.state_code.data:
                _add_error(
                    self.state_code,
                    "State must match the first two digits of the GSTIN.",
                )
                valid = False
            if self.pan.data and self.pan.data != gstin[2:12]:
                _add_error(self.pan, "PAN must match the PAN inside the GSTIN.")
                valid = False
        elif gstin:
            _add_error(
                self.gstin,
                "Remove the GSTIN, or choose Registered for this customer.",
            )
            valid = False

        return valid