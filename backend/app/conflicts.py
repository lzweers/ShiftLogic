"""Explainable staffing risks and non-destructive replacement previews.

All calculations reuse the same hard-constraint primitives as the optimizer.
These previews never alter assignments or create plans. They are not a proof
that a complete globally optimal schedule exists.
"""
from collections import Counter, defaultdict

from .solver import eligible, incompatible, validate_assignments, occupied_dates, exceeded_weeks, week_minutes, weekly_load


def assignment_health(workers, shifts, plan, *, overrides=(), approved_absences=None):
    """Shared rule assessment without the expensive replacement search."""
    workers = list(workers)
    shifts = list(shifts)
    by_worker = {w.id: w for w in workers}
    by_shift = {s.id: s for s in shifts}
    approved_absences = approved_absences or {}
    overrides = set(overrides)
    plan_pairs = sorted({(a.shift_id, a.worker_id) for a in plan.assignments}) if plan else []
    active_pairs = [(sid, wid) for sid, wid in plan_pairs if sid in by_shift and wid in by_worker]
    problems = defaultdict(list)
    personal_assignments = defaultdict(list)

    for sid, wid in active_pairs:
        shift, worker = by_shift[sid], by_worker[wid]
        personal_assignments[wid].append(shift)
        if shift.skill not in worker.skills and (sid, wid) not in overrides:
            problems[(sid, wid)].append('Erforderliche Qualifikation fehlt')
        blocked_days = occupied_dates(shift) & set(worker.unavailable_dates or [])
        if blocked_days:
            if blocked_days & set(approved_absences.get(wid, ())):
                problems[(sid, wid)].append('Genehmigter Urlaub / genehmigte Abwesenheit')
            else:
                problems[(sid, wid)].append('Als abwesend eingetragen')
        if exceeded_weeks(worker, [shift]):
            problems[(sid, wid)].append('Schicht überschreitet das Stundenlimit')

    for wid, assigned in personal_assignments.items():
        worker = by_worker[wid]
        weeks = exceeded_weeks(worker, assigned)
        for shift in assigned:
            if weeks & week_minutes(shift).keys():
                problems[(shift.id, wid)].append('Wochenstundenlimit überschritten')
        for i, left in enumerate(assigned):
            for right in assigned[i + 1:]:
                if incompatible(left, right):
                    for shift in (left, right):
                        problems[(shift.id, wid)].append('Überschneidung oder Ruhezeit unter 11 Stunden')

    # Any saved assignments referencing archived data are also detectable.
    orphaned = len(plan_pairs) - len(active_pairs)
    invalid_pairs = set(problems)
    baseline = set(active_pairs) - invalid_pairs
    effective_by_shift = defaultdict(list)
    actual_by_shift = defaultdict(list)
    for sid, wid in active_pairs:
        actual_by_shift[sid].append(wid)
    for sid, wid in baseline:
        effective_by_shift[sid].append(wid)
    # A surplus is a shift-level conflict, not proof that a particular person
    # was wrongly assigned. Keep saved pairs intact; cap coverage by demand.
    overstaff = {s.id: max(0, len(actual_by_shift[s.id]) - s.required) for s in shifts}
    return problems, baseline, actual_by_shift, effective_by_shift, overstaff, orphaned


def analyze(workers, shifts, plan, *, overrides=(), approved_absences=None,
            pending_leave=(), outdated=False):
    """Read-only risk report; replacement suggestions are hypothetical."""
    workers, shifts = list(workers), list(shifts)
    by_worker = {w.id: w for w in workers}
    by_shift = {s.id: s for s in shifts}
    overrides = set(overrides)
    problems, baseline, actual_by_shift, effective_by_shift, overstaff, orphaned = assignment_health(
        workers, shifts, plan, overrides=overrides, approved_absences=approved_absences)
    invalid_pairs = set(problems)
    # For previews only, reduce otherwise valid surplus deterministically.
    # This never selects a person for actual removal or edits the saved plan.
    for shift in shifts:
        for wid in sorted(effective_by_shift[shift.id])[shift.required:]:
            baseline.discard((shift.id, wid))
    clean_overrides = overrides & baseline
    all_clean = not invalid_pairs and not orphaned and not any(overstaff.values())
    can_apply = bool(plan and not outdated and all_clean)

    pending_by_worker = defaultdict(list)
    for item in pending_leave:
        pending_by_worker[item.worker_id].append(item)

    details = []
    total_effective = 0
    affected_assignment_count = len(invalid_pairs)
    for shift in shifts:
        assigned = sorted(actual_by_shift[shift.id])
        valid = sorted(effective_by_shift[shift.id])[:shift.required]
        missing = max(0, shift.required - len(valid))
        total_effective += len(valid)
        invalid = [{
            'worker_id': wid,
            'worker_name': by_worker[wid].name,
            'reasons': list(dict.fromkeys(problems[(shift.id, wid)])),
        } for wid in assigned if (shift.id, wid) in invalid_pairs]
        notes = []
        for wid in assigned:
            for item in pending_by_worker[wid]:
                if item.starts_on <= max(occupied_dates(shift)) and item.ends_on >= min(occupied_dates(shift)):
                    notes.append({'worker_id': wid, 'worker_name': by_worker[wid].name,
                                  'message': 'Urlaub beantragt – noch nicht genehmigt'})
        direct = []
        swap = []
        reject_counts = Counter()
        if missing:
            for worker in workers:
                if worker.id in assigned:
                    continue
                if shift.skill not in worker.skills:
                    reject_counts['Qualifikation fehlt'] += 1
                    continue
                if not eligible(worker, shift):
                    if occupied_dates(shift) & set(worker.unavailable_dates or []):
                        reject_counts['Abwesend / Urlaub'] += 1
                    else:
                        reject_counts['Stundenlimit'] += 1
                    continue
                candidate_pairs = baseline | {(shift.id, worker.id)}
                if not validate_assignments(workers, shifts, candidate_pairs, clean_overrides):
                    other = [by_shift[sid] for sid, wid in baseline if wid == worker.id]
                    before = weekly_load(other)
                    after = weekly_load([*other, shift])
                    touched = week_minutes(shift)
                    hours_other = max(before.get(week, 0) for week in touched)
                    remaining = min(worker.max_minutes - after[week] for week in touched)
                    direct.append({
                        'worker_id': worker.id, 'worker_name': worker.name,
                        'other_hours': round(hours_other / 60, 1),
                        'remaining_hours_after': round(remaining / 60, 1),
                        'type': 'direct', 'can_apply': can_apply,
                        'reason': 'Qualifiziert, verfügbar und nach allen geprüften Regeln einsetzbar',
                    })
                    continue
                worker_other = [(sid, wid) for sid, wid in baseline if wid == worker.id]
                conflicts = [(sid, wid) for sid, wid in worker_other if incompatible(shift, by_shift[sid])]
                if len(conflicts) != 1:
                    reject_counts['Ruhezeit / Kapazität / andere Schicht'] += 1
                    continue
                source_sid, _ = conflicts[0]
                source = by_shift[source_sid]
                base_without = baseline - {(source_sid, worker.id)}
                for substitute in workers:
                    if substitute.id == worker.id or (source_sid, substitute.id) in base_without:
                        continue
                    if source.skill not in substitute.skills or not eligible(substitute, source):
                        continue
                    proposal = base_without | {(shift.id, worker.id), (source_sid, substitute.id)}
                    if validate_assignments(workers, shifts, proposal, clean_overrides & proposal):
                        continue
                    swap.append({
                        'type': 'swap', 'worker_id': worker.id, 'worker_name': worker.name,
                        'replacement_id': substitute.id, 'replacement_name': substitute.name,
                        'source_shift_id': source_sid, 'source_shift_label': source.label,
                        'reason': f'{worker.name} übernimmt diese Schicht; {substitute.name} übernimmt „{source.label}“.',
                        'can_apply': False,
                    })
                    break
                if not any(row['worker_id'] == worker.id for row in swap):
                    reject_counts['Andere Schicht / Ruhezeit'] += 1

        direct.sort(key=lambda c: (c['other_hours'], c['worker_name'], c['worker_id']))
        swap.sort(key=lambda c: (c['worker_name'], c['replacement_name']))
        details.append({
            'shift_id': shift.id, 'shift': shift.label, 'event': shift.event.name,
            'skill': shift.skill, 'venue': shift.event.venue,
            'start': shift.starts_at.isoformat(), 'end': shift.ends_at.isoformat(),
            'required': shift.required, 'assigned_count': len(assigned),
            'valid_count': len(valid), 'missing': missing, 'overstaffed_count': overstaff[shift.id],
            'invalid_assignments': invalid, 'pending_leave_notes': notes,
            'direct_suggestions': direct[:6], 'swap_suggestions': swap[:3],
            'reject_reasons': [{'reason': name, 'count': count}
                               for name, count in reject_counts.most_common(4)],
            'status': 'critical' if invalid or overstaff[shift.id] or (missing and not direct and not swap) else
                      'warning' if missing else 'covered',
            'actionable': bool(can_apply and missing and direct),
        })
    details.sort(key=lambda d: ({'critical': 0, 'warning': 1, 'covered': 2}[d['status']], d['start'], d['shift_id']))
    required = sum(s.required for s in shifts)
    return {
        'plan_id': plan.id if plan else None,
        'plan_outdated': bool(outdated), 'can_apply_direct': can_apply,
        'analysis_mode': 'snapshot_with_hypothetical_cleanup' if not all_clean else 'latest_plan',
        'summary': {
            'total_shifts': len(shifts), 'affected_shifts': sum(d['status'] != 'covered' for d in details),
            'invalid_assignments': affected_assignment_count,
            'orphaned_assignments': orphaned, 'overstaffed_positions': sum(overstaff.values()),
            'open_positions': sum(d['missing'] for d in details),
            'required_positions': required, 'effective_assigned': total_effective,
            'effective_coverage_percent': round(total_effective / required * 100, 1) if required else 0,
            'pending_leave_warnings': sum(len(d['pending_leave_notes']) for d in details),
        },
        'shifts': details,
        'disclaimer': 'Lokale, deterministische Vorschau; kein globaler Optimierungsbeweis. '
                      'Bei ungültigen Zuordnungen werden diese nur rechnerisch ausgeklammert, nicht gespeichert. '
                      'Überbesetzungen werden nur für Vorschauen rechnerisch reduziert. '
                      'Ein-Tausch-Vorschläge lassen sich noch nicht direkt übernehmen.',
    }
