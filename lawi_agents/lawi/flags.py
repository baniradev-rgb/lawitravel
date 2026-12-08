# Flags that stop the automated flow and need a person right now.
BLOCKING = {'emergency', 'bereavement', 'complaint', 'safety', 'minor', 'opt_out', 'handoff',
            'no_itinerary', 'payment_problem', 'gate_failed', 'consent_declined', 'loop_detected', 'disruption',
            'no_operator', 'lead_delivery_failed'}
# Flags that travel with the case and are shown to the designer at review.
REVIEW = {'health', 'visa_review', 'group_over_threshold', 'budget_over_threshold',
          'rate_category_unclear', 'discount_request', 'pii_in_chat', 'migration_off_season',
          'dates_not_fixed', 'high_value_requires_senior_approval', 'transit_visa_check'}
