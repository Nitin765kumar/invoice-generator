from urllib.parse import urlsplit

from flask import flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user

from ...forms.auth import LoginForm, RegisterForm
from ...services import auth_service
from . import auth_bp


def _is_safe_next(target):
    """Sirf apni site ke andar ke rasta allow karta hai (open redirect se bachav)."""
    if not target:
        return False
    parts = urlsplit(target)
    return (
        target.startswith("/")
        and not target.startswith("//")
        and "\\" not in target
        and not parts.scheme
        and not parts.netloc
    )


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))

    form = RegisterForm()
    if form.validate_on_submit():
        try:
            user = auth_service.register_user(
                name=form.name.data,
                email=form.email.data,
                password=form.password.data,
                business_name=form.business_name.data,
            )
        except auth_service.EmailAlreadyRegistered:
            form.email.errors.append("An account with this email already exists.")
        else:
            login_user(user)
            flash("Welcome! Your account and business have been created.", "success")
            return redirect(url_for("main.dashboard"))

    return render_template("auth/register.html", form=form)


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))

    form = LoginForm()
    if form.validate_on_submit():
        user = auth_service.authenticate(form.email.data, form.password.data)
        if user is not None and login_user(user):
            next_url = request.args.get("next")
            if _is_safe_next(next_url):
                return redirect(next_url)
            return redirect(url_for("main.dashboard"))

        # Galat email ho ya galat password, message hamesha ek hi.
        flash("Invalid email or password.", "danger")

    return render_template("auth/login.html", form=form)


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    flash("You have been logged out.", "info")
    return redirect(url_for("auth.login"))