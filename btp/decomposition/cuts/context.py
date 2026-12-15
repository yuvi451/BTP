"""What a cut may look at: the corridor's trunk, the trains at every station, and the congestion tables.

Built once per run from an instance (CutContext.from_instance). Everything is derived from the instance's schedule
rows and the six input tables, through the same rules as the model (btp.problem.rules), so a cut and the solve see the
same corridor.

Congestion tables (README.md section 4.1); d = running days a week of a train:
  trains_per_line   distinct trains at a station / on a block, divided by the lines that exist there
                    (day_weighted: a train counts d/7)
  type_weights      per station: sum over trains of the weight of the visit (passing / stopping / starting or ending
                    there), divided by the lines (day_weighted: each weight times d/7)
  occupation        per station: sum over trains of (d/7) * (required halt + delta) seconds, divided by
                    (lines * 86400): the share of a day the lines are occupied, UIC-406 style
Lines that exist = the line numbers of Station_Line / Blocksctn_Line, the 1..N of the (parent) block and every line
named in a Line_Connections pair, so a station numbered 2, 3, 4 has three lines and a block that connects to line 3 has
at least three.
"""
import ast
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from btp.decomposition.analysis import network_tables
from btp.decomposition.segments import build_graph, find_trunk, station_trains_from_table
from btp.problem.rules import canonical, connection_tables, required_halts, running_days, super_blocks

DAY = 86400


def numeric_set(values):
    """The whole-number values of `values` (non-numeric entries such as 'UPMN' are ignored)."""
    out = set()
    for v in values:
        try:
            out.add(int(float(v)))
        except (TypeError, ValueError):
            pass
    return out


@dataclass
class CutContext:
    instance: object
    data: object
    schedule: pd.DataFrame            # schedule rows of the instance (its stations and trains)
    station_stats: pd.DataFrame
    edges: pd.DataFrame
    station_trains: dict              # station -> set of train numbers
    trunk: list                       # trunk stations in order
    spurs: dict                       # spur station -> trunk station it hangs off
    adjacency: dict
    junctions: set                    # stations with more than two physical blocks
    position: dict                    # station -> trunk index (a spur station: that of its attachment point)
    train_count: dict                 # station -> distinct trains
    cache: dict = field(default_factory=dict)

    @classmethod
    def from_instance(cls, instance):
        data = instance.data
        rows = instance.schedule_rows()
        tables = network_tables(rows, data.station_lines, data.blocks)
        stats = tables["station_stats"]
        if tables["edges"].empty:
            raise ValueError(f"instance {instance.name}: no station-to-station edges, nothing to cut")
        adjacency = build_graph(tables["edges"])
        trunk, spurs, _, _ = find_trunk(adjacency)
        position = {s: i for i, s in enumerate(trunk)}
        for spur, attach in spurs.items():
            position[spur] = position[attach]
        return cls(instance=instance, data=data, schedule=rows, station_stats=stats, edges=tables["edges"],
                   station_trains=station_trains_from_table(tables["station_trains"]), trunk=trunk, spurs=spurs,
                   adjacency=adjacency, junctions=set(stats.loc[stats["likely_junction"], "MAVSTTNCODE"]),
                   position=position, train_count=dict(zip(stats["MAVSTTNCODE"], stats["train_count"])))

    # ------------------------------------------------------------------ the trunk
    def members(self):
        """trunk index -> the trunk station and the spur stations attached to it."""
        if "members" not in self.cache:
            out = {i: [s] for i, s in enumerate(self.trunk)}
            for spur, attach in self.spurs.items():
                out[self.position[attach]].append(spur)
            self.cache["members"] = out
        return self.cache["members"]

    def trains_at(self, index):
        """Distinct trains at the trunk station `index` and its spur stations."""
        out = set()
        for s in self.members()[index]:
            out |= self.station_trains.get(s, set())
        return out

    def junction_positions(self):
        return sorted(self.position[s] for s in self.junctions if s in self.trunk and s in self.position)

    def segment_trains(self, segments):
        """Distinct trains touching each segment (what the solver of that segment has to place)."""
        return [len(set().union(*(self.station_trains.get(s, set()) for s in seg))) for seg in segments]

    # ------------------------------------------------------------------ per-train facts
    def days(self):
        if "days" not in self.cache:
            self.cache["days"] = {t: len(d) for t, d in running_days(self.data.master).items()}
        return self.cache["days"]

    def visits(self):
        """One row per (train, station): required halt (the model's rule), running days, and the kind of visit:
        'terminal' at the first or last station of the train's whole route, else 'stop' (required halt > 0) or 'pass'."""
        if "visits" not in self.cache:
            v = self.schedule.drop_duplicates(["MAVTRAINNUMBER", "MAVSTTNCODE"]).copy()
            v["halt"] = required_halts(v)
            days = self.days()
            v["d"] = v["MAVTRAINNUMBER"].map(lambda t: days.get(int(t), 0))
            route = self.data.schedule.groupby("MAVTRAINNUMBER")["MAVSTTNCODE"]
            ends = set(zip(route.first().index, route.first())) | set(zip(route.last().index, route.last()))
            terminal = [(t, s) in ends for t, s in zip(v["MAVTRAINNUMBER"], v["MAVSTTNCODE"])]
            v["kind"] = np.where(terminal, "terminal", np.where(v["halt"] > 0, "stop", "pass"))
            self.cache["visits"] = v
        return self.cache["visits"]

    # ------------------------------------------------------------------ lines that exist
    def station_line_counts(self):
        if "station_lines" not in self.cache:
            sets = {s: numeric_set(g) for s, g in self.data.station_lines.groupby("MAVSTTNCODE")["MAVLINENUMB"]}
            for s, g in self.data.connections.groupby("MAVSTTNCODE")["MANSTTNLINENUMB"]:
                sets[s] = sets.get(s, set()) | numeric_set(g)
            self.cache["station_lines"] = {s: max(1, len(v)) for s, v in sets.items()}
        return self.cache["station_lines"]

    def block_line_counts(self):
        """canonical block -> lines that exist (both directions together: the larger of the two)."""
        if "block_lines" not in self.cache:
            own = self.data.blocks.drop_duplicates("MAVBLCKSCTN").set_index("MAVBLCKSCTN")["MANNUMBLINES"].to_dict()
            listed = {b: numeric_set(g) for b, g in self.data.block_lines.groupby("MAVBLCKSCTN")["MAVLINENUMB"]}
            _, named = connection_tables(self.data.connections)
            counts = {}
            for block, parent in super_blocks(self.schedule).items():
                parent = block if pd.isna(parent) else parent
                value = own.get(parent, 0)
                base = 0 if pd.isna(value) else int(value)
                lines = (set(range(1, base + 1)) | listed.get(parent, set()) | listed.get(block, set())
                         | set(named.get(parent, [])) | set(named.get(block, [])))
                key = canonical(block)
                counts[key] = max(counts.get(key, 1), len(lines))
            self.cache["block_lines"] = counts
        return self.cache["block_lines"]

    # ------------------------------------------------------------------ congestion tables
    def station_metric(self, kind="trains_per_line", day_weighted=False, delta=60, weights=(1, 2, 3), frequency=True):
        """Series station -> congestion (see the module docstring); weights = (pass, stop, terminal).
        frequency (occupation only): False counts every train once instead of d/7."""
        v = self.visits()
        lines = self.station_line_counts()
        share = v["d"] / 7.0 if day_weighted else 1.0
        if kind in ("trains_per_line", "type_weights"):         # v has one row per (train, station)
            w = (pd.Series(1.0, index=v.index) if kind == "trains_per_line"
                 else v["kind"].map(dict(zip(("pass", "stop", "terminal"), weights))).astype(float))
            load = (w * share).groupby(v["MAVSTTNCODE"]).sum()
        elif kind == "occupation":
            days_share = v["d"] / 7.0 if frequency else 1.0
            load = (days_share * (v["halt"] + float(delta))).groupby(v["MAVSTTNCODE"]).sum() / DAY
        else:
            raise ValueError(f"unknown station metric '{kind}' (trains_per_line, type_weights, occupation)")
        return load / pd.Series({s: lines.get(s, 1) for s in load.index})

    def block_metric(self, day_weighted=False):
        """Series canonical block -> trains per line."""
        rows = self.schedule.dropna(subset=["MAVBLCKSCTN"]).copy()
        rows["key"] = rows["MAVBLCKSCTN"].map(canonical)
        one = rows.drop_duplicates(["MAVTRAINNUMBER", "key"]).copy()
        days = self.days()
        one["d"] = one["MAVTRAINNUMBER"].map(lambda t: days.get(int(t), 0))
        g = one.groupby("key")
        load = g["d"].sum() / 7.0 if day_weighted else g["MAVTRAINNUMBER"].nunique()
        lines = self.block_line_counts()
        return load / pd.Series({k: lines.get(k, 1) for k in load.index})

    # ------------------------------------------------------------------ metric -> arrays along the trunk
    def station_arrays(self, series):
        """(load, cost) per trunk index: load = the station's value plus its spur stations' (additive, what a segment
        accumulates); cost = the station's own value (what a cut at that station is charged)."""
        load, cost = np.zeros(len(self.trunk)), np.zeros(len(self.trunk))
        for s, value in series.items():
            i = self.position.get(s)
            if i is not None:
                load[i] += value
        for i, s in enumerate(self.trunk):
            cost[i] = series.get(s, 0.0)
        return load, cost

    def block_arrays(self, series):
        """(load, cost) per trunk index: load = the blocks that start at the station (and the spur blocks that hang
        off it); cost = the trunk block between station i and i+1 (what a cut at station i is charged)."""
        n = len(self.trunk)
        load, cost = np.zeros(n), np.zeros(n)
        on_trunk = {s: i for i, s in enumerate(self.trunk)}
        for block, endpoints in zip(self.edges["canonical_block"], self.edges["endpoints"]):
            ends = ast.literal_eval(endpoints) if isinstance(endpoints, str) else endpoints
            if len(ends) != 2 or block not in series.index:
                continue
            pu, pv = self.position.get(ends[0]), self.position.get(ends[1])
            if pu is None or pv is None:
                continue
            lo, hi = min(pu, pv), max(pu, pv)
            load[lo] += series[block]
            if hi == lo + 1 and ends[0] in on_trunk and ends[1] in on_trunk:
                cost[lo] = series[block]
        return load, cost
