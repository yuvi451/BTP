"""Which trains of a schedule slice a model keeps, and in which order (was filtering_trains.Filtering).

Same rules and the same order as the original:
  * a train is kept if Train_Master has a readable MAVDAYSOFSRVC for str(number), its number does not start with
    3, 4 or 9, and it is at most 99999;
  * a train that visits a station of the slice twice is left out (the model keys nodes by station name; the
    original computed this list but then built its runs from the unfiltered one, and the model crashed);
  * kept trains are ordered by travel time and interleaved shortest, longest, 2nd shortest, 2nd longest, ...;
  * one run (number, weekday) per weekday the train runs; runs are also grouped by the weekday they enter.
The per-train DataFrame scans of the original are replaced by lookups built once.
"""
from dataclasses import dataclass, field

DAY, WEEK = 86400, 604800


@dataclass
class TrainSelection:
    runs: list = field(default_factory=list)              # [(number, weekday)] in the original order
    runs_by_entry_day: dict = field(default_factory=dict)  # weekday the run enters -> [(number, weekday)]
    start_time: dict = field(default_factory=dict)        # number -> first MANWTTARVL in the slice
    no_revisit: list = field(default_factory=list)        # numbers whose route has no repeated station


def select_trains(schedule, master):
    """Apply the original filter to a schedule slice. `master` must have MAVTRAINNUMBER as text."""
    numbers = schedule["MAVTRAINNUMBER"].unique()
    first = schedule.drop_duplicates("MAVTRAINNUMBER", keep="first").set_index("MAVTRAINNUMBER")["MANWTTARVL"].to_dict()
    last = schedule.drop_duplicates("MAVTRAINNUMBER", keep="last").set_index("MAVTRAINNUMBER")["MANWTTARVL"].to_dict()
    days_text = master.drop_duplicates("MAVTRAINNUMBER").set_index("MAVTRAINNUMBER")["MAVDAYSOFSRVC"].to_dict()

    sel = TrainSelection(runs_by_entry_day={d: [] for d in range(7)})
    days, travel_time, kept = {}, {}, []
    for train in numbers:
        days[train] = [0] * 7
        try:
            flags = days_text[str(train)].split(",")    # KeyError / AttributeError: not in Train_Master
            for index in range(4):                      # the original summed these four; it is a format check
                int(flags[index])
            travel_time[train] = last[train] - first[train]
            for i in range(7):
                if int(flags[i]) == 1:
                    days[train][i] = 1
            sel.start_time[train] = first[train]
            if int(str(train)[0]) not in (3, 4, 9) and train <= 99999:
                kept.append(train)
        except (KeyError, AttributeError, IndexError, ValueError, TypeError):
            continue

    by_travel = sorted(((t, travel_time[t]) for t in kept), key=lambda x: x[1])
    interleaved = []
    i, j = 0, len(by_travel) - 1
    while i < j:
        interleaved.append(by_travel[i])
        interleaved.append(by_travel[j])
        i += 1
        j -= 1
    if i == j:
        interleaved.append(by_travel[i])

    sel.no_revisit = route_without_revisit(schedule)
    no_revisit = set(sel.no_revisit)
    order = [t for t, _ in interleaved if t in no_revisit]
    sel.runs = [(t, day) for day in range(7) for t in order if days[t][day] == 1]
    for run in sel.runs:
        entry = (run[1] * DAY + sel.start_time[run[0]]) % WEEK
        sel.runs_by_entry_day[entry // DAY].append(run)
    return sel


def route_without_revisit(schedule):
    """Train numbers (in file order) whose stations in this slice are all distinct (was Filtering.reverse_trains)."""
    g = schedule.groupby("MAVTRAINNUMBER", sort=False)["MAVSTTNCODE"]
    sizes, distinct = g.size(), g.nunique(dropna=False)
    return [t for t in sizes.index if sizes[t] <= distinct[t]]
