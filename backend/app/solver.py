"""Pure scheduling constraints and the OR-Tools CP-SAT optimizer.

No database access or destructive operations in this module. All timestamps are
local naive demo timestamps; real time-zone handling is planned for a later release.
"""
from collections import defaultdict
from datetime import timedelta

REST_HOURS = 11
REST = timedelta(hours=REST_HOURS)


def duration_minutes(shift) -> int:
    minutes = int((shift.ends_at - shift.starts_at).total_seconds() // 60)
    if minutes <= 0:
        raise ValueError(f"Schicht {shift.id} hat keine gültige Dauer")
    return minutes


def week_minutes(shift):
    """Split local, minute-precision shifts at Monday 00:00; end exclusive."""
    duration_minutes(shift)
    current = shift.starts_at
    result = {}
    while current < shift.ends_at:
        monday = (current - timedelta(days=current.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
        end = min(shift.ends_at, monday + timedelta(days=7))
        result[monday.date().isoformat()] = int((end - current).total_seconds() // 60)
        current = end
    return result


def weekly_load(shifts):
    totals = defaultdict(int)
    for shift in shifts:
        for week, minutes in week_minutes(shift).items():
            totals[week] += minutes
    return dict(totals)


def exceeded_weeks(worker, shifts):
    return {week for week, minutes in weekly_load(shifts).items() if minutes > worker.max_minutes}


def occupied_dates(shift):
    """Calendar dates touched by a shift; its exact end is exclusive."""
    first = shift.starts_at.date()
    last = (shift.ends_at - timedelta(microseconds=1)).date()
    return {(first + timedelta(days=i)).isoformat() for i in range((last - first).days + 1)}


def eligible(worker, shift, *, qualification_override=False) -> bool:
    blocked = occupied_dates(shift) & set(worker.unavailable_dates or [])
    return ((qualification_override or shift.skill in worker.skills)
            and not blocked and not exceeded_weeks(worker, [shift]))


def incompatible(left, right) -> bool:
    """True when shifts overlap or the minimum break between them is too short."""
    if left.id == right.id:
        return True
    first, second = sorted((left, right), key=lambda s: s.starts_at)
    return second.starts_at - first.ends_at < REST


def validate_assignments(workers, shifts, pairs, qualification_overrides=frozenset()):
    """Explain broken hard constraints; useful independently of OR-Tools."""
    workers_by_id = {w.id: w for w in workers}
    shifts_by_id = {s.id: s for s in shifts}
    violations = []
    by_shift = defaultdict(set)
    by_worker = defaultdict(list)
    for sid, wid in pairs:
        if sid not in shifts_by_id or wid not in workers_by_id:
            violations.append(f"Unbekannte Zuordnung: Schicht {sid}, Person {wid}")
            continue
        if wid in by_shift[sid]:
            violations.append(f"Doppelte Zuordnung: Schicht {sid}, Person {wid}")
        by_shift[sid].add(wid)
        by_worker[wid].append(shifts_by_id[sid])
        if not eligible(workers_by_id[wid], shifts_by_id[sid], qualification_override=(sid, wid) in qualification_overrides):
            violations.append(f"Person {wid} ist für Schicht {sid} nicht zulässig")
    for sid, worker_ids in by_shift.items():
        if len(worker_ids) > shifts_by_id[sid].required:
            violations.append(f"Schicht {sid} ist überbesetzt")
    for wid, assigned in by_worker.items():
        if weeks := exceeded_weeks(workers_by_id[wid], assigned):
            violations.append(f"Person {wid} überschreitet das Stundenlimit (Woche ab {', '.join(sorted(weeks))})")
        for i, first in enumerate(assigned):
            for second in assigned[i + 1:]:
                if incompatible(first, second):
                    violations.append(f"Person {wid}: Überschneidung / zu kurze Ruhezeit")
    return violations


def shortage_explanation(shift, workers):
    qualified = [w for w in workers if shift.skill in w.skills]
    eligible_workers = [w for w in workers if eligible(w, shift)]
    if not qualified:
        return "Keine Person besitzt die erforderliche Qualifikation."
    if not eligible_workers:
        return "Keine qualifizierte Person ist für diese Schicht verfügbar."
    if len(eligible_workers) < shift.required:
        return f"Nur {len(eligible_workers)} grundsätzlich geeignete Personen für {shift.required} Positionen."
    return "Globale Kapazitäts-, Überschneidungs- oder Ruhezeitbedingungen begrenzen die Abdeckung."


def optimize(workers, shifts, previous_pairs=frozenset(), strategy="stability", locked_pairs=frozenset()):
    """Optimize coverage first, then stability or proportional weekly workload.

    Returns a preview only. API layer persists the plan on success.
    """
    from ortools.sat.python import cp_model
    from time import monotonic

    if strategy not in ("stability", "fairness"):
        raise ValueError("Unbekannte Optimierungsstrategie")

    workers = list(workers)
    shifts = list(shifts)
    if not workers or not shifts:
        raise ValueError("Bitte zunächst Personal und Schichten erfassen.")
    locked_pairs = set(locked_pairs)
    lock_errors = validate_assignments(workers, shifts, sorted(locked_pairs))
    if lock_errors:
        raise ValueError("Fixierte Zuweisungen sind nicht zulässig: " + "; ".join(lock_errors))
    started = monotonic()
    model = cp_model.CpModel()
    x = {}
    uncovered = {}
    candidate_by_shift = defaultdict(list)
    candidate_by_worker = defaultdict(list)
    for shift in shifts:
        duration_minutes(shift)
        if shift.required <= 0:
            raise ValueError(f"Schicht {shift.id} benötigt eine positive Anzahl Positionen")
        for worker in workers:
            if eligible(worker, shift):
                var = model.new_bool_var(f"worker_{worker.id}_shift_{shift.id}")
                x[(shift.id, worker.id)] = var
                candidate_by_shift[shift.id].append(var)
                candidate_by_worker[worker.id].append((shift, var))
        missing = model.new_int_var(0, shift.required, f"uncovered_{shift.id}")
        uncovered[shift.id] = missing
        model.add(sum(candidate_by_shift[shift.id]) + missing == shift.required)

    for key in locked_pairs:
        model.add(x[key] == 1)

    # Fairness: minimize deviation from a capacity-proportional weekly target.
    demand_by_week = defaultdict(int)
    for shift in shifts:
        for week, minutes in week_minutes(shift).items():
            demand_by_week[week] += minutes * shift.required
    total_capacity = sum(w.max_minutes for w in workers)
    fairness_terms = []
    for worker in workers:
        assignments = candidate_by_worker[worker.id]
        by_week = defaultdict(list)
        for shift, var in assignments:
            for week, minutes in week_minutes(shift).items():
                by_week[week].append(minutes * var)
        for week, demand in demand_by_week.items():
            assigned_minutes = sum(by_week[week])
            model.add(assigned_minutes <= worker.max_minutes)
            target = round(min(demand, total_capacity) * worker.max_minutes / max(total_capacity, 1))
            deviation = model.new_int_var(0, max(target, worker.max_minutes), f"dev_{worker.id}_{week}")
            model.add_abs_equality(deviation, assigned_minutes - target)
            fairness_terms.append(deviation)
        for i, (s1, v1) in enumerate(assignments):
            for s2, v2 in assignments[i + 1:]:
                if incompatible(s1, s2):
                    model.add(v1 + v2 <= 1)

    previous_pairs = set(previous_pairs)
    lost = sum(1 - v for key, v in x.items() if key in previous_pairs)
    fairness = sum(fairness_terms)
    objectives = [("coverage", sum(uncovered.values()))]
    objectives += [("stability", lost), ("fairness", fairness)] if strategy == "stability" else [("fairness", fairness), ("stability", lost)]
    # Never trade coverage for secondary goals. Only freeze a proven optimum.
    # A timed-out secondary pass retains the last feasible solution.
    deadline = monotonic() + 8.0
    solver = None
    completed = []
    for name, objective in objectives:
        remaining = deadline - monotonic()
        if remaining <= 0:
            break
        model.minimize(objective)
        candidate = cp_model.CpSolver()
        candidate.parameters.max_time_in_seconds = remaining
        candidate.parameters.num_search_workers = 1
        candidate.parameters.random_seed = 11
        result_status = candidate.solve(model)
        if result_status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            break
        solver = candidate
        if result_status != cp_model.OPTIMAL:
            break
        completed.append(name)
        if name != objectives[-1][0]:
            model.add(objective == int(round(candidate.objective_value)))
    if solver is None:
        raise RuntimeError("Der Solver hat innerhalb des Zeitlimits keine belastbare Lösung geliefert.")
    pairs = sorted(key for key, var in x.items() if solver.value(var))
    if not locked_pairs <= set(pairs):
        raise RuntimeError("Solver hat eine Fixierung nicht eingehalten.")
    violations = validate_assignments(workers, shifts, pairs)
    if violations:
        raise RuntimeError("Solver-Ergebnis verletzt Regeln: " + "; ".join(violations))
    shortfalls = [
        {"shift_id": s.id, "missing": solver.value(uncovered[s.id]),
         "reason": shortage_explanation(s, workers)}
        for s in shifts if solver.value(uncovered[s.id]) > 0
    ]
    current = set(pairs)
    return {
        "status": "OPTIMAL" if len(completed) == len(objectives) else "FEASIBLE",
        "strategy": strategy, "proven_objectives": completed,
        "duration_ms": round((monotonic() - started) * 1000),
        "candidate_count": len(x), "locked_count": len(locked_pairs),
        "objective_values": {"uncovered_positions": sum(solver.value(v) for v in uncovered.values()),
                             "fairness_deviation_minutes": sum(solver.value(v) for v in fairness_terms),
                             "removed_eligible_pairs": sum(1 - solver.value(v) for key,v in x.items() if key in previous_pairs)},
        "pairs": pairs,
        "shortfalls": shortfalls,
        "required_count": sum(s.required for s in shifts),
        "assigned_count": len(pairs),
        "removed_from_previous": len(previous_pairs - current),
        "added_since_previous": len(current - previous_pairs),
        "total_minutes_by_worker": {
            w.id: sum(duration_minutes(s) for s in shifts if (s.id, w.id) in current)
            for w in workers
        },
    }
