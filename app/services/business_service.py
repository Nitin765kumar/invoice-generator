from ..extensions import db

# Sirf ye fields form se model mein ja sakte hain (whitelist).
PROFILE_FIELDS = (
    "name",
    "gstin",
    "pan",
    "address_line1",
    "address_line2",
    "city",
    "state_code",
    "pincode",
    "phone",
    "email",
    "invoice_prefix",
)


def update_profile(business, data):
    """Business profile save karta hai. Khaali value database mein NULL ban jati hai."""
    for field in PROFILE_FIELDS:
        value = data.get(field)
        if isinstance(value, str):
            value = value.strip()
        setattr(business, field, value or None)

    # PAN khaali ho to GSTIN ke andar se nikal lo (GSTIN ke 3 se 12 characters)
    if business.gstin and not business.pan:
        business.pan = business.gstin[2:12]

    db.session.commit()
    return business