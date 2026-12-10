"""Tunable business rules. Every value here is a PLACEHOLDER: set your own."""
GROUP_THRESHOLD = 10             # travelers above this -> review flag
BUDGET_THRESHOLD_USD = 25000     # per trip, above this -> review flag
HIGH_VALUE_THRESHOLD_USD = 30000 # human approval required above this
QUOTE_TTL_DAYS = 7
RESEARCH_TTL_HOURS = 24
MAX_REPEATS = 3                  # same agent in a row without new info
MARGIN_FLOOR = 0.18              # minimum margin on sell price
BUDGET_TOLERANCE = 0.10          # allowed overshoot of traveler budget
MARKUP = {'A': 0.35, 'B': 0.30, 'C': 0.25}   # markup on net, by market
CHILD_FACTOR = 0.5               # child price as share of adult (placeholder)
DEPOSIT_SHARE = 0.30
# Units of each currency per 1 USD. MOCK values: replace with a live FX feed.
FX = {'USD': 1.0, 'GBP': 0.79, 'EUR': 0.92, 'KES': 129.0, 'ZAR': 18.5,
      'TZS': 2600.0, 'UGX': 3700.0, 'RWF': 1400.0, 'ZMW': 27.0}
DUTY_PHONE = '{DUTY_PHONE}'      # 24/7 duty line, set per deployment

ESTIMATE_BAND = 0.10             # referral mode: estimate shown as -band .. +band around the computed price
