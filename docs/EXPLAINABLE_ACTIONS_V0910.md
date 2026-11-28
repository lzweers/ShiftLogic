# ShiftLogic v0.9.10 – Explainable Actions

Disabled actions now use a shared `ExplainButton` component with `aria-disabled`, a contextual tooltip and guarded click handling. The button remains focusable and exposes the explanation on hover, focus or tap; Escape, scrolling or clicking elsewhere dismisses the tooltip. Blocked submit buttons switch to `type=button` and forms also guard their submit handlers.

Scenario names have an inline required-field hint. Duplicate hypothetical absences are explicitly blocked. Other explanations cover a full shift, stale plans/scenarios, missing selections, running operations, archived records and destructive confirmation. Native inputs still use browser validation; API errors continue to use existing feedback. No solver or schema changes.

## Acceptance checks
- Blank or whitespace-only scenario name: inline explanation; hovering, tabbing to or tapping Calculate shows the reason, with no POST. Enter in the input must not create a scenario. Enter a valid name and calculate normally.
- Add absence: missing person/day, duplicate pair and 30-item limit each explain the restriction. A valid new pair is added normally.
- Full shift and stale plan: matching actions explain why blocked; no assignment request. A free slot with a valid plan is still assignable.
- Stale scenario, archived record, missing qualifications, wrong deletion confirmation, and non-pending leave: show specific reason; no blocked operation executes.
- Keyboard focus, Escape, touch, and narrow layout: tooltip remains visible within viewport; no layout shifts.
- Run frontend build, backend tests, and both Docker modes. Update local package version and lockfile without replacing local dependency versions.
