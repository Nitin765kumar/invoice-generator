"""Business isolation ke helpers.

Rule: business hamesha logged-in user ki membership se aata hai.
URL ya form se business_id par kabhi bharosa nahi karte.
"""

from functools import wraps

from flask import abort, g
from flask_login import current_user, login_required
from sqlalchemy import select

from ..extensions import db
from ..models import Business, BusinessMember, Role


def get_active_membership(user):
    """User ki active membership. Abhi har user ka ek hi business hota hai (Free plan).

    Baad mein multi-business aayega to yahan session se chuna hua business use hoga.
    Soft-deleted business ignore hote hain.
    """
    return (
        db.session.execute(
            select(BusinessMember)
            .join(BusinessMember.business)
            .where(
                BusinessMember.user_id == user.id,
                Business.deleted_at.is_(None),
            )
            .order_by(BusinessMember.id)
        )
        .scalars()
        .first()
    )


def business_required(view):
    """Login zaroori + user ka business g.business mein, warna 403."""

    @wraps(view)
    def wrapper(*args, **kwargs):
        membership = get_active_membership(current_user)
        if membership is None:
            abort(403)
        g.membership = membership
        g.business = membership.business
        return view(*args, **kwargs)

    return login_required(wrapper)


def permission_required(permission):
    """business_required + role ke paas ye permission honi chahiye, warna 403."""
    if permission not in Role.PERMISSIONS:
        # Typo ho to app start hote hi pakda jaye, runtime par nahi
        raise ValueError(f"Unknown permission: {permission!r}")

    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            if not g.membership.can(permission):
                abort(403)
            return view(*args, **kwargs)

        return business_required(wrapper)

    return decorator


def scoped_select(model, business):
    """Business-owned table ki query, hamesha business_id filter ke saath."""
    if not hasattr(model, "business_id"):
        raise TypeError(
            f"{model.__name__} is not a business-owned table (it has no business_id)."
        )
    return select(model).where(model.business_id == business.id)


def get_scoped_or_404(model, record_id, business):
    """Record sirf isi business ka ho, warna 404 (403 nahi, taaki existence na khule)."""
    record = db.session.execute(
        scoped_select(model, business).where(model.id == record_id)
    ).scalar_one_or_none()
    if record is None:
        abort(404)
    return record