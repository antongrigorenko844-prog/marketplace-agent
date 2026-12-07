"""Temporary sales holds applied to outgoing offers, separately from physical stock."""

# Remove the exact seller SKU after the owner releases the hold.
PAUSED_OFFER_IDS = frozenset({
    "0cw0am",
    # Owner: 2026-12-07 — last DQ200 sleeve reserved in Ozon order.
    # Hold only actual sleeve and sleeve-containing kits until replenishment.
    "0am325025D", "vtulki-shtokov-2sht",
    "0am325025u", "0am325025z", "0am325091e-set", "0am325091f-set",
})


def quantity_for_sale(offer_id, catalog_quantity):
    return 0 if str(offer_id).casefold() in {x.casefold() for x in PAUSED_OFFER_IDS} else catalog_quantity
