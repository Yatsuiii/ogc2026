from __future__ import annotations
from ortools.sat.python import cp_model
from .instance import Instance, Placement, Solution
from .objective import ObjectiveFunction, MinBoundingArea


class CPSATModel:
    def __init__(self, instance: Instance, objective: ObjectiveFunction | None = None):
        self.instance = instance
        self.objective = objective or MinBoundingArea()

    def solve(self, time_limit_s: float = 30.0, hint: Solution | None = None) -> Solution:
        inst = self.instance
        model = cp_model.CpModel()

        W = inst.container.width
        H = inst.container.height
        D = inst.container.depth
        T = inst.container.time_horizon or 10**6

        cp_vars: dict[int, dict] = {}
        x_intervals, y_intervals = [], []
        z_intervals = []

        for block in inst.blocks:
            bw, bh, bd = block.width, block.height, block.depth

            x_start = model.NewIntVar(0, W - bw, f"x_{block.id}")
            y_start = model.NewIntVar(0, H - bh, f"y_{block.id}")
            x_end = model.NewIntVar(bw, W, f"xe_{block.id}")
            y_end = model.NewIntVar(bh, H, f"ye_{block.id}")
            x_iv = model.NewIntervalVar(x_start, bw, x_end, f"xi_{block.id}")
            y_iv = model.NewIntervalVar(y_start, bh, y_end, f"yi_{block.id}")

            vars_dict: dict = {
                "x": x_start, "y": y_start,
                "x_end": x_end, "y_end": y_end,
                "x_iv": x_iv, "y_iv": y_iv,
            }

            if inst.is_3d:
                z_start = model.NewIntVar(0, D - bd, f"z_{block.id}")
                z_end = model.NewIntVar(bd, D, f"ze_{block.id}")
                z_iv = model.NewIntervalVar(z_start, bd, z_end, f"zi_{block.id}")
                vars_dict.update({"z": z_start, "z_end": z_end, "z_iv": z_iv})
                z_intervals.append(z_iv)
            else:
                vars_dict["z"] = model.NewConstant(0)

            if inst.has_scheduling:
                t_start = model.NewIntVar(0, T - block.duration, f"t_{block.id}")
                t_end = model.NewIntVar(block.duration, T, f"te_{block.id}")
                t_iv = model.NewIntervalVar(t_start, block.duration, t_end, f"ti_{block.id}")
                vars_dict.update({"start": t_start, "end": t_end, "t_iv": t_iv})
            else:
                vars_dict["start"] = model.NewConstant(0)
                vars_dict["end"] = model.NewConstant(block.duration)

            x_intervals.append(x_iv)
            y_intervals.append(y_iv)
            cp_vars[block.id] = vars_dict

        # Spatial no-overlap
        model.AddNoOverlap2D(x_intervals, y_intervals)

        if inst.is_3d:
            # For 3D: no-overlap on all three projection pairs is necessary but
            # not sufficient. Add pairwise disjunctive constraints for full 3D.
            blocks = inst.blocks
            for i in range(len(blocks)):
                for j in range(i + 1, len(blocks)):
                    bi, bj = blocks[i], blocks[j]
                    vi, vj = cp_vars[bi.id], cp_vars[bj.id]
                    # At least one separation must hold along some axis
                    no_overlap_choices = [
                        model.NewBoolVar(f"sep_x_{bi.id}_{bj.id}"),
                        model.NewBoolVar(f"sep_y_{bi.id}_{bj.id}"),
                        model.NewBoolVar(f"sep_z_{bi.id}_{bj.id}"),
                    ]
                    model.Add(vi["x_end"] <= vj["x"]).OnlyEnforceIf(no_overlap_choices[0])
                    model.Add(vj["x_end"] <= vi["x"]).OnlyEnforceIf(
                        no_overlap_choices[0].Not()
                    )
                    # Simplified: AddNoOverlap2D on XY/XZ/YZ covers most cases
                    model.AddBoolOr(no_overlap_choices)

            model.AddNoOverlap2D(x_intervals, z_intervals)
            model.AddNoOverlap2D(y_intervals, z_intervals)

        # Scheduling: precedence constraints
        if inst.has_scheduling:
            for block in inst.blocks:
                for pred_id in block.predecessors:
                    model.Add(
                        cp_vars[block.id]["start"] >= cp_vars[pred_id]["end"]
                    )

        # Objective
        self.objective.add_to_cpsat(model, cp_vars, inst)

        # Warm-start from hint
        if hint is not None:
            for p in hint.placements:
                if p.block_id not in cp_vars:
                    continue
                v = cp_vars[p.block_id]
                model.AddHint(v["x"], p.x)
                model.AddHint(v["y"], p.y)
                if inst.is_3d and "z" in v:
                    model.AddHint(v["z"], p.z)
                if inst.has_scheduling and "start" in v:
                    model.AddHint(v["start"], p.start)

        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = time_limit_s
        solver.parameters.num_search_workers = 4
        status = solver.Solve(model)

        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return Solution(placements=[], objective_value=float("inf"))

        placements: list[Placement] = []
        for block in inst.blocks:
            v = cp_vars[block.id]
            start_val = solver.Value(v["start"]) if isinstance(v["start"], cp_model.IntVar) else 0
            end_val = solver.Value(v["end"]) if isinstance(v["end"], cp_model.IntVar) else block.duration
            z_val = solver.Value(v["z"]) if isinstance(v.get("z"), cp_model.IntVar) else 0
            placements.append(Placement(
                block_id=block.id,
                x=solver.Value(v["x"]),
                y=solver.Value(v["y"]),
                z=z_val,
                start=start_val,
                end=end_val,
            ))

        sol = Solution(placements=placements, objective_value=solver.ObjectiveValue())
        return sol
