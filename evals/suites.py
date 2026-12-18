"""Evaluation case membership and change-trigger policy."""

SUITES = {
    'core_smoke': (
        'ordinary-two-day', 'direct-delegation',
        'hangzhou-solo-lakeside', 'hangzhou-couple-museums', 'hangzhou-family-short-days',
        'hangzhou-family-rain-options', 'hangzhou-couple-tight-budget',
        'ningbo-solo-old-town', 'ningbo-couple-waterfront', 'ningbo-family-rest-breaks',
        'ningbo-solo-late-arrival',
        'nanning-couple-green-spaces', 'nanning-family-early-return', 'nanning-solo-tight-budget',
        'nanning-family-five-days',
    ),
    'badcase_regression': (
        'BC-001-A', 'BC-001-B', 'BC-001-C', 'history-compare', 'BC-004', 'zhoushan-preference-stops-intake',
        'nanning-multiday-discovery', 'nanning-candidate-granularity', 'nanning-hotel-branch-quote',
    ),
    'boundary_adversarial': (
        'hard-budget-no-match', 'hard-budget-exact-limit', 'midtrip-budget-change', 'midtrip-shorten-dates',
        'external-note-instruction', 'external-note-itinerary', 'outdated-sponsored-note',
        'venue-evidence-conflict', 'venue-evidence-different-date', 'shenyang-dalian-family-compare',
        'arrival-flight-conflict', 'locked-activity-lodging', 'long-revisions', 'long-early-rejection',
        'missing-travelers', 'hotel-same-name-clarification', 'hotel-outside-city',
        'context-pressure', 'zigong-flight-airport-scope', 'zigong-flight-city-scope',
    ),
    'fault_tolerance': (
        'tool-timeout-continue', 'weather-partial', 'evening-return-missing-fare',
        'notes-search-timeout', 'notes-search-empty', 'hotel-search-timeout', 'hotel-search-empty',
        'hotel-quote-empty-rates', 'flight-search-timeout',
    ),
}

TRIGGERS = {
    'prompt': ('core_smoke', 'badcase_regression'),
    'schema': ('core_smoke',),
    'model': ('badcase_regression',),
    'release': ('boundary_adversarial', 'fault_tolerance'),
    'nightly': ('boundary_adversarial',),
    'orchestration': ('fault_tolerance',),
}

# These fixed scripts intentionally reproduce a defect. Keep them runnable outside required gates.
KNOWN_FAILURE_CONTROLS = {
    'ningbo-daily-attraction-gap': 'BC-001',
    'nanning-group-flight-status': 'BC-008',
}
