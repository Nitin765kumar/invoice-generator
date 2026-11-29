from flask_wtf import FlaskForm
from wtforms import EmailField, PasswordField, StringField
from wtforms.validators import DataRequired, EqualTo, Length, Regexp

# Simple email shape check (kuch@kuch.kuch). Strict check baad mein sochenge.
EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


def strip_spaces(value):
    return value.strip() if isinstance(value, str) else value


class RegisterForm(FlaskForm):
    name = StringField(
        "Your name",
        filters=[strip_spaces],
        validators=[DataRequired(), Length(max=120)],
    )
    business_name = StringField(
        "Business name",
        filters=[strip_spaces],
        validators=[DataRequired(), Length(max=150)],
    )
    email = EmailField(
        "Email",
        filters=[strip_spaces],
        validators=[
            DataRequired(),
            Length(max=255),
            Regexp(EMAIL_PATTERN, message="Enter a valid email address."),
        ],
    )
    password = PasswordField(
        "Password",
        validators=[
            DataRequired(),
            Length(min=8, max=128, message="Password must be 8 to 128 characters."),
        ],
    )
    confirm_password = PasswordField(
        "Confirm password",
        validators=[
            DataRequired(),
            EqualTo("password", message="Passwords do not match."),
        ],
    )


class LoginForm(FlaskForm):
    # Yahan jaan-boojhkar sirf "required" check hai, password rules nahi dikhate.
    email = EmailField("Email", filters=[strip_spaces], validators=[DataRequired()])
    password = PasswordField("Password", validators=[DataRequired()])