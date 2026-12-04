from flask import abort, flash, g, redirect, render_template, request, url_for

from ...forms.business import BusinessProfileForm
from ...services import business_service
from ...services.numbering_service import preview_next_number
from ...services.tenant import business_required
from . import business_bp


@business_bp.route("/profile", methods=["GET", "POST"])
@business_required
def profile():
    business = g.business  # hamesha logged-in user ka apna business
    can_edit = g.membership.can_edit_business
    form = BusinessProfileForm(obj=business)

    if request.method == "POST":
        if not can_edit:
            abort(403)
        if form.validate():
            business_service.update_profile(business, form.data)
            flash("Business profile saved.", "success")
            return redirect(url_for("business.profile"))

    if not can_edit:
        # Staff ko sirf dekhne milega: saare fields disabled
        for field in form:
            if field.name != "csrf_token":
                field.render_kw = {**(field.render_kw or {}), "disabled": True}

    return render_template(
        "business/profile.html",
        form=form,
        can_edit=can_edit,
        # Sirf dikhane ke liye. Ye number kharch nahi karta.
        next_number=preview_next_number(business),
    )