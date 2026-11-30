from flask import flash, g, redirect, render_template, request, url_for

from ...forms.customer import CustomerForm
from ...models import Customer
from ...services import customer_service
from ...services.tenant import (
    business_required,
    get_scoped_or_404,
    permission_required,
)
from . import customers_bp

DUPLICATE_GSTIN_MESSAGE = "A customer with this GSTIN already exists."


@customers_bp.route("/")
@business_required
def index():
    q = request.args.get("q", "").strip()[:100]
    status = request.args.get("status", "active")
    if status not in ("active", "archived"):
        status = "active"
    page = max(request.args.get("page", 1, type=int), 1)

    pagination = customer_service.search_customers(
        g.business, q=q, status=status, page=page
    )
    return render_template(
        "customers/list.html", pagination=pagination, q=q, status=status
    )


@customers_bp.route("/new", methods=["GET", "POST"])
@permission_required("manage_customers")
def new():
    form = CustomerForm()
    if form.validate_on_submit():
        try:
            customer_service.create_customer(g.business, form.data)
        except customer_service.DuplicateGstin:
            form.gstin.errors = list(form.gstin.errors) + [DUPLICATE_GSTIN_MESSAGE]
        else:
            flash("Customer added.", "success")
            return redirect(url_for("customers.index"))

    return render_template("customers/form.html", form=form, customer=None)


@customers_bp.route("/<int:customer_id>/edit", methods=["GET", "POST"])
@permission_required("manage_customers")
def edit(customer_id):
    # Dusre business ka customer maango to 404
    customer = get_scoped_or_404(Customer, customer_id, g.business)

    if customer.is_archived:
        flash("Restore this customer before editing.", "warning")
        return redirect(url_for("customers.index", status="archived"))

    form = CustomerForm(obj=customer)
    if form.validate_on_submit():
        try:
            customer_service.update_customer(g.business, customer, form.data)
        except customer_service.DuplicateGstin:
            form.gstin.errors = list(form.gstin.errors) + [DUPLICATE_GSTIN_MESSAGE]
        else:
            flash("Customer updated.", "success")
            return redirect(url_for("customers.index"))

    return render_template("customers/form.html", form=form, customer=customer)


@customers_bp.route("/<int:customer_id>/archive", methods=["POST"])
@permission_required("archive_customers")
def archive(customer_id):
    customer = get_scoped_or_404(Customer, customer_id, g.business)
    customer_service.archive_customer(customer)
    flash("Customer archived. You can restore it from the Archived tab.", "info")
    return redirect(url_for("customers.index"))


@customers_bp.route("/<int:customer_id>/restore", methods=["POST"])
@permission_required("archive_customers")
def restore(customer_id):
    customer = get_scoped_or_404(Customer, customer_id, g.business)
    try:
        customer_service.restore_customer(g.business, customer)
    except customer_service.DuplicateGstin:
        flash(
            "Cannot restore: another active customer already uses this GSTIN.",
            "danger",
        )
        return redirect(url_for("customers.index", status="archived"))

    flash("Customer restored.", "success")
    return redirect(url_for("customers.index"))