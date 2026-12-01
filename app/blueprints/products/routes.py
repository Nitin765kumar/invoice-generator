from flask import flash, g, redirect, render_template, request, url_for

from ...forms.product import ProductForm
from ...models import ItemType, Product
from ...services import product_service
from ...services.tenant import (
    business_required,
    get_scoped_or_404,
    permission_required,
)
from . import products_bp


@products_bp.route("/")
@business_required
def index():
    q = request.args.get("q", "").strip()[:100]
    status = request.args.get("status", "active")
    if status not in ("active", "archived"):
        status = "active"
    item_type = request.args.get("type", "")
    if item_type not in ItemType.ALL:
        item_type = ""
    page = max(request.args.get("page", 1, type=int), 1)

    pagination = product_service.search_products(
        g.business, q=q, status=status, item_type=item_type, page=page
    )
    return render_template(
        "products/list.html",
        pagination=pagination,
        q=q,
        status=status,
        item_type=item_type,
    )


@products_bp.route("/new", methods=["GET", "POST"])
@permission_required("manage_products")
def new():
    form = ProductForm()
    if form.validate_on_submit():
        product_service.create_product(g.business, form.data)
        flash("Item added.", "success")
        return redirect(url_for("products.index"))

    return render_template("products/form.html", form=form, product=None)


@products_bp.route("/<int:product_id>/edit", methods=["GET", "POST"])
@permission_required("manage_products")
def edit(product_id):
    # Dusre business ka item maango to 404
    product = get_scoped_or_404(Product, product_id, g.business)

    if product.is_archived:
        flash("Restore this item before editing.", "warning")
        return redirect(url_for("products.index", status="archived"))

    form = ProductForm(obj=product)
    if request.method == "GET":
        # Database ka Decimal('5.00') dropdown ki value "5" se match karwana padta hai
        form.gst_rate.data = product.gst_rate_choice

    if form.validate_on_submit():
        product_service.update_product(product, form.data)
        flash("Item updated.", "success")
        return redirect(url_for("products.index"))

    return render_template("products/form.html", form=form, product=product)


@products_bp.route("/<int:product_id>/archive", methods=["POST"])
@permission_required("archive_products")
def archive(product_id):
    product = get_scoped_or_404(Product, product_id, g.business)
    product_service.archive_product(product)
    flash("Item archived. You can restore it from the Archived tab.", "info")
    return redirect(url_for("products.index"))


@products_bp.route("/<int:product_id>/restore", methods=["POST"])
@permission_required("archive_products")
def restore(product_id):
    product = get_scoped_or_404(Product, product_id, g.business)
    product_service.restore_product(product)
    flash("Item restored.", "success")
    return redirect(url_for("products.index"))