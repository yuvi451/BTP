# The exact maths

Everything here matches the code. File names point to where each piece is implemented.

## 0. Notation

| Symbol | Meaning |
|---|---|
| T, S | set of trains, set of stations |
| route of t | nodes v₀, v₁, …, v_n alternating station, block, station … |
| E_{t,v}, X_{t,v} | entry and exit time of train t at node v (seconds) |
| ℓ_{t,v} | track (line) used by t at v |
| Dur_{t,v} | X − E |
| h_{t,s} | required halt of t at station s |
| r_{t,b}, L_b | minimum running time of t on block b, length of b |
| D_t | weekdays on which t runs (Train_Master) |
| o_t | scheduled start time of t |
| P(u,v) | allowed (line at u, line at v) pairs for consecutive nodes u, v |
| N_κ | number of lines recorded for node κ (a column of the data) |
| V_κ | lines the no-overlap rule covers at κ: {1, …, N_κ} ∪ every line a pair of P names at κ |

## 1. The base model (what one solve does)

Implemented in `btp/problem/model.py`, solved with CP-SAT by `btp/problem/solver.py` (inputs from
`btp/problem/preprocessing.py`). `tests/test_model.py::test_model_optima` checks its proven optimum on every
synthetic slice.

```
Domains      E, X ∈ [0, 21·86400]    Dur ∈ [0, 14400]    ℓ ∈ [1, 100]

Continuity   X_{v_i} = E_{v_{i+1}}           X_v = E_v + Dur_v

Connections  exactly one pair (a,b) ∈ P(v_i, v_{i+1}) is chosen (binary variables y_{i,j}):
                 ℓ_{v_i} = a   and   ℓ_{v_{i+1}} = b          (so consecutive pairs agree on the node they share)

Stops        X_s ≥ E_s + h_s          E_{next} ≥ E_s + h_s
Blocks       E_{s'} ≥ E_b + r_b + α^eng_b + α^traf_b          (s' = station after block b)

Allowance    base:   α^eng_b = α^traf_b = ⌊ 480·L_b / 100 ⌋ = ⌊4.8·L_b⌋
             a counter c starts at c₀ (0 at the train's first block of the model); for blocks in order:
                     c ← c + L_b
                     if c ≥ 25 :   α^eng_b = α^traf_b = 60   and   c ← c − 25

Start        o_t − w ≤ E_{t,v₀} ≤ o_t + w          w = 600 s, for trains that are not pinned, and (single pass only,
             `true_origins`) for a pinned train whose first node in the model is its true origin

No overlap   for every canonical node κ (A–B and B–A are the same block) and every line ℓ ∈ V_κ:
             the intervals [E + 86400·d, X + 86400·d) and the same shifted by +604800 s,
             over all trains using (κ, ℓ) and all d ∈ D_t, are pairwise disjoint.
             (the interval of a train is present only if ℓ_{t,v} = ℓ)

Objective    minimise   Σ_t ( E_{t,last} − E_{t,first} )          total journey time
Solver       CP-SAT, 1 worker, stop at 3% relative gap or at the time limit
             (mode first_feasible: stop at the first solution, the time limit only a cap)
```

**Two properties of the model that matter later**

1. *The counter c has memory.* Whether a block gets the flat 120 s (60 + 60) depends on all blocks
   before it, so the model is not local to a segment.
2. *Lines are numbered above N_κ at some nodes* (a block recorded with N = 2 whose lines are numbered 1 and
   3). A rule over 1..N_κ alone would leave such lines unprotected; V_κ covers every line a run can be on.

## 2. Cutting the corridor (`btp/decomposition/segments.py`)

```
Graph        G = (S, E): stations joined by blocks (A–B and B–A identified)
Trunk        A = farthest station from an arbitrary one (BFS),  B = farthest from A (BFS);
             trunk = the BFS path A → B.  A station off the trunk (a spur) is attached to the
             trunk station its BFS-parent chain leads back to.
Complexity   T(s) = trains visiting s ;      C(P) = | ⋃_{s∈P} T(s) |        (a union, not a sum)
Parameters   budget Q = 100,  hard cap 1.2·Q,  junction lookahead 3
Walk         add trunk stations to P one at a time:
               • if |P| ≥ 2, C(P) < Q and adding the next station would give C > 1.2·Q: close P early
               • when C(P) ≥ Q: close P, at a junction within the next 3 stations if the cap allows
             the closing station is the first station of the next segment (shared)
Branches     each segment also takes every station adjacent to its spur stations
             (so no block is left in no segment)
Result       segments P₀ … P₂₅₀
Overlap      P'_k = P_k ∪ { second station of P_{k+1} }          (neighbours share a block)
```
With Q = 100 this gives 251 segments, almost all 2 stations wide (3 with the overlap).

Other ways of cutting (basic division, congestion metrics M1–M3, junctions) and of ordering the solves (single pass, train
priority) are written as formulas in `docs/DECOMPOSITION_STRATEGIES.md`; the cut above is `cuts/current.py`.

## 3. Which trains are decided where (`btp/decomposition/assignment.build_assignment`)

```
pos(s) = position of s along the trunk ;    forward(t) ⇔ pos(last corridor station of t) ≥ pos(first corridor station of t)

Pass A  (k = 0 … 250)
   owner_A(s)  = min{ k : s ∈ P_k }               home_A(t) = min over t's stations of owner_A
   t ∈ S_k  ⇔  forward(t) ∧ ( home_A(t) = k  ∨  ( home_A(t) < k ∧ P'_k[0] ∈ stations(t) ) )

Pass B  (k = 250 … 0)
   owner_B(s)  = max{ k : s ∈ P_k minus its first station }       home_B(t) = max over t's stations of owner_B
   t ∈ S_k  ⇔  ¬forward(t) ∧ ( home_B(t) = k  ∨  ( home_B(t) > k ∧ P'_{k+1}[1] ∈ stations(t) ) )
   F_k = forward trains touching P'_k, held fixed at their pass-A values

Two corrections applied afterwards
   drop : t is removed from S_k unless some block of t's route has BOTH ends in P'_k
   fill : for each block of t's route lying in no segment that contains t, add t to a segment that
          covers it (the smallest such k in pass A, the largest in pass B)
```
Result: every train is decided in one home segment, and every block of every route is covered.
Single pass (`all_forward=True`): every train counts as forward, so there is only pass A, with both directions.

## 4. One segment's problem M_k

Let **Σ** be the merged results of all segments of the same pass solved before k (the later one wins).

```
Model        the base model restricted to the nodes of P'_k, for the trains S_k ∪ F_k
Fixed trains for t ∈ F_k: E, X, ℓ at every node = the pass-A value

Pin station  σ_k = P'_k[0] in pass A ;     σ_k = P'_{k+1}[1] in pass B
For t ∈ S_k having nodes in Σ:
    π_t = σ_k if t visited σ_k in Σ, otherwise the first node of t in M_k that is in Σ
    fix   E_{t,π_t} = Σ.E        ℓ_{t,π_t} = Σ.ℓ            (the exit X is left free)
    every node of t before π_t on its route that is in Σ :   fix E, X and ℓ
    the last node λ_t of t in M_k, if it is in Σ            :   fix E, X and ℓ

Obstacles    a train dropped from S_k by the "drop" correction of §3 whose stations in P'_k are all
             decided in Σ is held fixed there at its Σ values, like F_k (otherwise two trains of
             adjacent segments could meet on the shared block without either model seeing the other)

Start window applied only to trains with no node in Σ (and not to F_k)
Counter      c₀(t,k) = the value of the counter on arrival at t's first block in M_k,
             computed along t's route across the whole range being solved
Track domains ℓ_{t,v_i} ∈ D_{t,i} where
                 F₀ = first lines of P(v₀,v₁) ,          F_{i+1} = { b : (a,b) ∈ P(v_i,v_{i+1}), a ∈ F_i }
                 B_n = last lines of P(v_{n−1},v_n) ,     B_i     = { a : (a,b) ∈ P(v_i,v_{i+1}), b ∈ B_{i+1} }
                 D_i = F_i ∩ B_i
             computed along the train's route over the whole range; applied only where a node's
             neighbours in M_k are the same as on the full route (`btp/decomposition/lookahead.py`)
Objective    minimise Σ_{t ∈ S_k ∪ F_k} ( E_{t,last} − E_{t,first} )
```

Why each rule exists:

| Rule | Fixes |
|---|---|
| exit left free at the pin | pinning the exit made counter-flow trains infeasible |
| pin the line too | otherwise the two segments disagree on the line at most crossings |
| nodes before the pin pinned fully | a later segment overwrote values an earlier one had settled |
| last node pinned fully | the same, for a train leaving into already-solved territory |
| start window dropped for pinned trains | it contradicted a pinned mid-route time |
| counter carried | restarting it removed ~170 s of required time per train |
| track domains | a track chosen locally can dead-end in the next segment |
| obstacles | two trains of neighbouring segments on the shared block, neither model seeing the other |

## 5. Recovery

```
If M_k is INFEASIBLE:   for m = 1, 2, 3
      window W = {k−m … k} (pass A) or {k … k+m} (pass B)
      solve the union of their stations and trains as one model, pinned at the window's boundary
      on success: replace the saved results of every segment in W
If the solver status is UNKNOWN (no solution within the time limit): do not merge, allow more time.
```

## 6. Stitching and quality

```
Value of (t, v) in the final table = the value from the last segment solved that contains (t, v)
                                     and schedules t
Total        Z_dec = Σ_t ( E_{t,last} − E_{t,first} )

Reference on a stretch that also has a one-piece solve:     LB ≤ Z* ≤ Z_one ,     Z_dec ≥ Z*
      (Z_dec − Z*) / Z*   ≤   (Z_dec − LB) / LB
```
There is no reference for the whole corridor, so no gap can be given there.

## 7. What the checker tests (`btp/problem/checks.py`)

```
rows written twice agree        route alternates station/block      X_{v_i} = E_{v_{i+1}} , Dur ≥ 0
|E_{t,v₀} − o_t| ≤ 600          X_s − E_s ≥ h_s                     E_{s'} − E_b ≥ r_b + α^eng_b + α^traf_b
(ℓ_{v_i}, ℓ_{v_{i+1}}) ∈ P(v_i, v_{i+1})
no two trains on one (κ, ℓ) at the same time, on the repeating week 604 800 s
```
It uses the raw data, not the model's tables, so it is independent of the solver and of the stitching.

## 8. What is and is not guaranteed

- Each segment solve is a proper optimisation: within 3% of its own bound, or further for the segments
  that hit the time limit.
- The combination is a **heuristic**: segments are solved in sequence with fixed values, with no feedback
  to earlier segments and no bound for the whole corridor.
- Known limit: a train that revisits a station cannot be represented (the model keys nodes by name); it is
  left out of a solve in which the revisit falls.
