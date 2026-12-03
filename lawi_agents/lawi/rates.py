def resident_rate_check(brief, destination_country='KE', market='A'):
    """Return (rate_category, flags). If unsure, price as non_resident and flag it.
    Real eligibility is decided by the supplier or authority: this only picks a safe default."""
    flags = []
    if brief.get('citizenship_in_destination') is True:
        return 'citizen', flags
    if brief.get('residence') == destination_country:
        return 'resident', flags
    if market == 'B' and brief.get('citizenship_in_destination') is None:
        flags.append('rate_category_unclear')
    return 'non_resident', flags
