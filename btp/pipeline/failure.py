"""Turn the details of a failed solve (NoSolution.details, filled in by btp.problem.solver and the schemes) into a
plain-language report of WHERE the approach failed and WHY. Reporting only: nothing here retries or repairs.

Contains solver statuses, counts, station codes and train numbers only (no times, lines or block names).
"""

PASS_TEXT = {"A": "pass A (the trains running with the trunk order)",
             "B": "pass B (the trains running against it, with pass A held fixed)",
             "group": "a priority group", "whole": "the one-model solve"}


def _where(d):
    scheme = d.get("scheme", "?")
    if scheme == "one_model":
        return "step: the single one-model solve of the whole instance (no decomposition)"
    if scheme == "priority_groups":
        merged = d.get("groups_merged_back") or 0
        extra = f" (solved together with the {merged} group(s) before it)" if merged else ""
        return (f"step: priority group {d.get('group')} of {d.get('groups_total')}{extra}: "
                f"{d.get('trains_in_group')} trains of this group placed around {d.get('trains_held_fixed_before')} "
                "trains of earlier groups held fixed")
    first, last = d.get("first_segment"), d.get("last_segment")
    window = f"segment {first}" if first == last else f"MERGED segments {first}..{last}"
    where = (f"step: {scheme.replace('_', ' ')}, {PASS_TEXT.get(d.get('pass'), 'pass ' + str(d.get('pass')))}, {window} "
             f"(0-based, of {d.get('segments_total', '?')} segments")
    where += f"; cut '{d.get('cut')}' {d.get('cut_params')})" if d.get("cut") else ")"
    if d.get("first_station"):
        where += (f"; the window spans {d.get('window_stations')} stations, {d.get('first_station')} to "
                  f"{d.get('last_station')}")
    return where


def _size(d):
    parts = [f"{d.get('trains')} trains"]
    if d.get("pinned_trains"):
        parts.append(f"{d['pinned_trains']} of them with entry/line pinned from earlier segments of the same pass")
    if d.get("held_fixed_trains"):
        parts.append(f"{d['held_fixed_trains']} held completely fixed as obstacles")
    if d.get("distinct_trains_in_failed_segment"):
        parts.append(f"{d['distinct_trains_in_failed_segment']} distinct trains touch the segment's stations")
    size = ", ".join(parts)
    return (f"size: {size}; CP-SAT model {d.get('model_variables')} variables, {d.get('model_constraints')} "
            f"constraints, built in {d.get('build_s')} s")


def _why(d):
    status, limit, used = d.get("status"), d.get("time_limit_s"), d.get("solve_s")
    first = d.get("mode") == "first_feasible"
    if status == "INFEASIBLE":
        text = (f"why: CP-SAT PROVED the model INFEASIBLE after {used} s ({d.get('conflicts')} conflicts): no timetable "
                "exists for these trains given the values handed over from the earlier steps, so this is a proof and "
                "not a timeout.")
    elif status == "UNKNOWN":
        what = (f"no feasible solution within the {limit:.0f} s safety cap of first-feasible mode" if first
                else f"no feasible solution within the {limit:.0f} s time limit")
        fallback = d.get("timeout_fallback_s") or 0
        text = (f"why: TIMEOUT. CP-SAT found {what} (used {used} s, {d.get('conflicts')} conflicts, "
                f"{d.get('branches')} branches). UNKNOWN is NOT a proof of infeasibility: the model is probably too "
                "large or too tight for the time given. ")
        text += ("Continuing to the first feasible solution after the timeout was "
                 + (f"on (up to {fallback:.0f} s more) and also found nothing." if fallback else "switched off."))
    else:
        text = f"why: solver status {status}."
    return text


def _diagnosis(d):
    g = d.get("diagnosis")
    if not g:
        return "diagnosis: not run (diagnose_limit = 0)" if d.get("status") == "INFEASIBLE" else None
    status = g.get("status")
    if status == "INFEASIBLE":
        core = g.get("core_trains_by_kind") or {}
        if not g.get("core_size"):
            return ("diagnosis: still infeasible with every hand-over constraint (pinned values, held trains, start "
                    "windows, lookahead line restrictions) switched off, so the conflict is inside the segment's own "
                    "rules (minimum running/halt times and no two trains on one line at once on the weekly pattern), "
                    f"found in {g.get('seconds')} s.")
        parts = []
        for kind, trains in core.items():
            shown = ", ".join(str(t) for t in trains[:15]) + (f", ... ({len(trains)} in all)" if len(trains) > 15 else "")
            parts.append(f"{kind} of {len(trains)} train(s) [{shown}]")
        stations = g.get("core_stations") or []
        where = (f"; at stations {', '.join(stations[:15])}" + (f" ... ({g.get('core_stations_total')} in all)"
                                                              if g.get("core_stations_total", 0) > 15 else "")) if stations else ""
        return (f"diagnosis (found in {g.get('seconds')} s; a sufficient set of conflicting hand-over constraints out of "
                f"{g.get('hand_over_groups_total')} train-level groups, not necessarily the smallest): "
                + "; ".join(parts) + where
                + ". These constraints cannot all hold together with the segment's own rules (minimum running and halt times, "
                  "no two trains on one line at once). The set is large when the conflict is collective rather than caused by "
                  "one train; it does not by itself show which earlier decision caused it.")
    if status in ("UNKNOWN",):
        return f"diagnosis: timed out after {g.get('limit_s'):.0f} s without locating the conflict."
    return f"diagnosis: {status}"


def _history(d):
    done = d.get("steps_completed") or []
    if not done and d.get("scheme") == "one_model":
        return None
    by_pass = {}
    for t in done:
        by_pass.setdefault(t.get("pass"), []).append(t)
    parts = [f"pass {k}: {len(v)} solve(s), {sum(x.get('solve_s') or 0 for x in v):.0f} s" for k, v in by_pass.items()]
    return "before the failure: " + ("; ".join(parts) if parts else "no solve had completed yet (the very first step failed)")


def _attempts(d):
    attempts = d.get("merge_attempts")
    if attempts:
        text = "; ".join(f"merged window {a['window'][0]}..{a['window'][1]} -> {a['status']} ({a.get('trains')} trains, "
                         f"{a.get('solve_s')} s)" for a in attempts)
        merged = f"merge attempts after the first infeasibility (up to {d.get('max_merge_back')} allowed): {text}"
        if not d.get("relax_attempts"):
            return merged
        text = "; ".join(f"window {a['window'][0]}..{a['window'][1]} at +/- {a['window_s']} s -> {a['status']}"
                         for a in d["relax_attempts"])
        return f"{merged}; then start windows widened up to +/- {d.get('relax_window_to')} s: {text}"
    if d.get("relax_attempts"):
        text = "; ".join(f"window {a['window'][0]}..{a['window'][1]} at +/- {a['window_s']} s -> {a['status']}"
                         for a in d["relax_attempts"])
        return f"after merging, start windows widened up to +/- {d.get('relax_window_to')} s: {text}"
    if "max_merge_back" in d and not d.get("max_merge_back"):
        return "merging with neighbouring segments is switched off, so the first failure ends the run"
    return None


def describe(details, error_text=None):
    """One multi-sentence report. `details` may be empty (an error outside the solver): then the error text is used."""
    if not details:
        return f"failed outside a CP-SAT solve: {error_text}" if error_text else "failed (no details recorded)"
    lines = [_where(details), _size(details), _why(details), _diagnosis(details), _attempts(details), _history(details),
             f"settings: {details.get('workers')} worker(s), mode {details.get('mode')}, OR-Tools "
             f"{details.get('ortools')}"]
    return " | ".join(x for x in lines if x)
