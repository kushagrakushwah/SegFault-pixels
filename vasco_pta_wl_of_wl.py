from pta_helper import *
from collections import deque
import copy
import heapq

def is_equal(ptr_dict1:PointerDict, ptr_dict2:PointerDict):
    if (len(ptr_dict1)!=len(ptr_dict2)) or (set(ptr_dict1.keys())!=set(ptr_dict2.keys())):
        return False
    
    for key, val in ptr_dict1.items():
        for key2, val2 in ptr_dict2[key].items():
            if val2!=val[key2]:
                return False
            
    return True

def add_ptr_dict(ptr_dict:PointerDict, extra_ptr_dict:PointerDict, f_args, a_args):
    init_len = len(extra_ptr_dict)
    for f, a in zip(f_args, a_args):
        if a in extra_ptr_dict:
            ptr_dict[f] = copy.deepcopy(extra_ptr_dict[a])

    for key, val in extra_ptr_dict.items():
        if key in ptr_dict:
            flds = ptr_dict[key]
            for key1, val1 in val.items():
                if key1 in flds:
                    flds[key1].update(val1)
                else:
                    flds[key1] = val1.copy()
        else:
            flds = {}
            for key1, val1 in val.items():
                flds[key1] = val1.copy()
            ptr_dict[key] = flds
    
    return init_len!=len(ptr_dict)

def ensure_all_keys(ptr_dicts, new_dict):
    for k in list(ptr_dicts[0].keys()):
        if k not in new_dict:
            flds = {}
            for fld in ptr_dicts[0][k].keys():
                flds[fld] = set()
            new_dict[k] = flds

    for k, v in new_dict.items():
        if k not in ptr_dicts[0]:
            for p_dict in ptr_dicts:
                flds = {}
                for fld in v.keys():
                    flds[fld] = set()
                p_dict[k] = flds

def is_subset_dict(sub_dict:PointerDict, sup_dict:PointerDict) -> bool:
    """Return True if every points-to set in sub_dict is a subset of sup_dict."""
    for key, flds in sub_dict.items():
        if key not in sup_dict:
            for val in flds.values():
                if val:
                    return False
            continue
        sup_flds = sup_dict[key]
        for fld, val in flds.items():
            if fld not in sup_flds:
                if val:
                    return False
            elif not val.issubset(sup_flds[fld]):
                return False
    return True

def build_var_to_stmts(stmt_lst):
    """Precompute {varName -> set of stmt indices that read varName} and call_stmts."""
    var_to_stmts = {}
    call_stmts = set()
    read_rhs_types = (elem_types.VAR, elem_types.PTR, elem_types.FLD, elem_types.FLP)
    deref_lhs_types = (elem_types.PTR, elem_types.FLP)

    for idx, stmt in enumerate(stmt_lst):
        if not hasattr(stmt, 'stmtType'):
            continue
        if stmt.stmtType == stmt_types.ASG:
            rhs = stmt.get_rhs()
            if rhs.elemType in read_rhs_types:
                var_to_stmts.setdefault(rhs.varName, set()).add(idx)
            lhs = stmt.get_lhs()
            if lhs.elemType in deref_lhs_types:
                var_to_stmts.setdefault(lhs.varName, set()).add(idx)
        elif stmt.stmtType == stmt_types.CAL:
            call_stmts.add(idx)
            for arg in stmt.args:
                var_to_stmts.setdefault(arg.varName, set()).add(idx)

    return var_to_stmts, call_stmts

def get_updated_func_dict(struct_dict, func_dict:dict, global_var_dict:dict):
    updated_func_dict = {}

    func_val = {'main':0}
    count = 1
    for func in func_dict.keys():
        if func=='main':
            continue
        func_val[func] = count
        count += 1

    for func, func_tuple in func_dict.items():
        args, var_dict, stmt_lst = func_tuple[:3]
        funcID = "_"+str(func_val[func])

        new_stmt_lst, successors, predecessors = get_fspta_stmts(struct_dict, stmt_lst, vasco=True)

        new_args = []
        for arg in args:
            new_args.append(arg+funcID)

        new_var_dict = {}
        for varName, varType in var_dict.items():
            new_var_dict[varName+funcID] = varType

        mangled_stmt_lst = []
        for stmt in new_stmt_lst:
            new_stmt = copy.deepcopy(stmt)
            new_stmt.add_funcID(funcID)
            mangled_stmt_lst.append(new_stmt)
        
        updated_func_dict[func] = (new_args, new_var_dict, mangled_stmt_lst, successors, predecessors)

    return updated_func_dict


class ContextState:
    """Per-(function, entry_context) state with its own RPO statement worklist."""
    def __init__(self, ctx_id:int, func_name:str, entry_dict:PointerDict, actual_args:list, func_tuple, struct_dict, global_var_dict, base_ctx=None, var_to_stmts=None, call_stmts=None):
        self.ctx_id = ctx_id
        self.func_name = func_name
        self.entry_dict = copy.deepcopy(entry_dict)
        self.actual_args = actual_args

        args, var_dict, stmt_lst, successors, predecessors = func_tuple
        self.var_dict = var_dict
        self.stmt_lst = stmt_lst
        self.successors = successors
        self.predecessors = predecessors

        if base_ctx is not None and var_to_stmts is not None:
            # Incremental / diff-based warm start from completed subset base_ctx
            self.ptr_dicts = copy.deepcopy(base_ctx.ptr_dicts)
            changed_vars = set()
            global_changed = False
            delta = {}  # var -> {fld -> set of newly added targets}

            def record_delta(target_var:str, old_flds:dict, new_flds:dict, is_global:bool):
                nonlocal global_changed
                for fld, new_vals in new_flds.items():
                    old_vals = old_flds.get(fld, set())
                    diff = new_vals - old_vals
                    if diff:
                        changed_vars.add(target_var)
                        if is_global:
                            global_changed = True
                        delta.setdefault(target_var, {}).setdefault(fld, set()).update(diff)

            # 1) Diff formal parameters
            for f_arg, a_arg, old_a_arg in zip(args, actual_args, base_ctx.actual_args):
                if a_arg in self.entry_dict:
                    old_flds = base_ctx.entry_dict.get(old_a_arg, {})
                    record_delta(f_arg, old_flds, self.entry_dict[a_arg], False)

            # 2) Diff globals / shared keys
            for key, new_flds in self.entry_dict.items():
                old_flds = base_ctx.entry_dict.get(key, {})
                record_delta(key, old_flds, new_flds, key in global_var_dict)

            # Ensure any brand-new keys from entry_dict exist across all ptr_dicts
            ensure_all_keys(self.ptr_dicts, copy.deepcopy(self.ptr_dicts[0]))
            for k in self.entry_dict:
                if k not in self.ptr_dicts[0]:
                    for pd in self.ptr_dicts:
                        pd[k] = {fld: set() for fld in self.entry_dict[k]}

            seed = set()
            for v in changed_vars:
                seed.update(var_to_stmts.get(v, ()))
            if global_changed and call_stmts:
                seed.update(call_stmts)

            # Propagate delta[v] across ptr_dicts along paths that do not kill v
            for v, fld_diffs in delta.items():
                visited = set()
                q = deque([0])
                while q:
                    idx = q.popleft()
                    if idx in visited:
                        continue
                    visited.add(idx)
                    stmt = stmt_lst[idx]
                    # Check if stmt kills or indirectly writes v
                    killed = False
                    if hasattr(stmt, 'stmtType') and stmt.stmtType == stmt_types.ASG:
                        lhs = stmt.get_lhs()
                        if lhs.elemType in (elem_types.VAR, elem_types.FLD) and lhs.varName == v:
                            killed = True
                        elif lhs.elemType in (elem_types.PTR, elem_types.FLP):
                            # Indirect write might overwrite v; re-evaluate stmt instead of skipping
                            seed.add(idx)
                            killed = True
                    if not killed:
                        target_dict = self.ptr_dicts[idx].setdefault(v, {})
                        for fld, diff_vals in fld_diffs.items():
                            target_dict.setdefault(fld, set()).update(diff_vals)
                        if successors[idx]:
                            for succ in successors[idx]:
                                if succ not in visited:
                                    q.append(succ)

            self.worklist_heap = sorted(seed)
            heapq.heapify(self.worklist_heap)
            self.in_worklist = set(self.worklist_heap)
        else:
            ptr_dicts = [{}]
            set_ptr_dict(var_dict, struct_dict, ptr_dicts[0])
            set_ptr_dict(global_var_dict, struct_dict, ptr_dicts[0])
            add_ptr_dict(ptr_dicts[0], self.entry_dict, args, actual_args)

            temp_ptr_dict = copy.deepcopy(ptr_dicts[0])
            for p_dict in temp_ptr_dict.values():
                for f_set in p_dict.values():
                    f_set.clear()

            for _ in range(len(stmt_lst) - 1):
                ptr_dicts.append(copy.deepcopy(temp_ptr_dict))
            del temp_ptr_dict

            self.ptr_dicts = ptr_dicts
            self.worklist_heap = list(range(len(stmt_lst)))
            heapq.heapify(self.worklist_heap)
            self.in_worklist = set(self.worklist_heap)

        self.ret_dict = self.compute_ret_dict() if not self.worklist_heap else None
        self.dependents = set()  # set of (caller_ctx_id, call_stmt_no)

    def push_stmt(self, stmt_idx:int):
        if stmt_idx not in self.in_worklist:
            self.in_worklist.add(stmt_idx)
            heapq.heappush(self.worklist_heap, stmt_idx)

    def compute_ret_dict(self):
        ret_dict = copy.deepcopy(self.ptr_dicts[-1])
        if self.func_name != 'main':
            for var in self.var_dict.keys():
                if not var.startswith('$o'):
                    if var in ret_dict:
                        del ret_dict[var]
                    for p_dict in ret_dict.values():
                        for f_set in p_dict.values():
                            f_set.discard(var)
        return ret_dict


total_eval_count = 0

def perform_vascopta(struct_dict, func_dict, global_var_dict, result_dest):
    updated_func_dict = get_updated_func_dict(struct_dict, func_dict, global_var_dict)
    func_read_maps = {
        fn: build_var_to_stmts(updated_func_dict[fn][2])
        for fn in updated_func_dict.keys()
    }

    contexts_by_func = {func: [] for func in updated_func_dict.keys()}
    contexts_by_id = {}
    next_ctx_id = 0

    # 2] Worklist of worklists (outer worklist of context IDs)
    outer_worklist = deque()
    in_outer_worklist = set()

    # 3] Vector tracking last changed / caller-priority worklists (LIFO stack)
    last_changed = []

    def schedule_outer(ctx_id:int, prioritize:bool = False):
        if prioritize:
            last_changed.append(ctx_id)
        if ctx_id not in in_outer_worklist:
            in_outer_worklist.add(ctx_id)
            outer_worklist.append(ctx_id)

    def pop_next_context():
        while last_changed:
            cid = last_changed.pop()
            if contexts_by_id[cid].worklist_heap:
                return contexts_by_id[cid]
        while outer_worklist:
            cid = outer_worklist.popleft()
            in_outer_worklist.discard(cid)
            if contexts_by_id[cid].worklist_heap:
                return contexts_by_id[cid]
        return None

    def get_or_create_context(func_name:str, entry_dict:PointerDict, actual_args:list):
        nonlocal next_ctx_id
        for ctx in contexts_by_func[func_name]:
            if is_equal(ctx.entry_dict, entry_dict):
                return ctx, False

        # Look for a completed subset base context to warm-start incrementally
        base_ctx = None
        for ctx in contexts_by_func[func_name]:
            if ctx.ret_dict is not None and not ctx.worklist_heap and ctx.actual_args == actual_args:
                if is_subset_dict(ctx.entry_dict, entry_dict):
                    base_ctx = ctx
                    break

        var_to_stmts, call_stmts = func_read_maps[func_name]
        ctx = ContextState(
            next_ctx_id, func_name, entry_dict, actual_args,
            updated_func_dict[func_name], struct_dict, global_var_dict,
            base_ctx=base_ctx, var_to_stmts=var_to_stmts, call_stmts=call_stmts
        )
        contexts_by_func[func_name].append(ctx)
        contexts_by_id[next_ctx_id] = ctx
        next_ctx_id += 1
        return ctx, True

    main_ctx, _ = get_or_create_context('main', {}, [])
    schedule_outer(main_ctx.ctx_id, prioritize=True)

    global total_eval_count

    while True:
        ctx = pop_next_context()
        if ctx is None:
            break

        # Process this context's inner worklist until empty or preempted by a new callee
        while ctx.worklist_heap:
            stmt_no = heapq.heappop(ctx.worklist_heap)
            ctx.in_worklist.remove(stmt_no)
            stmt = ctx.stmt_lst[stmt_no]
            total_eval_count += 1

            old_dict = copy.deepcopy(ctx.ptr_dicts[stmt_no])
            ptr_dict_out = ctx.ptr_dicts[stmt_no]

            if ctx.predecessors[stmt_no]:
                for p_dict in ptr_dict_out.values():
                    for f_set in p_dict.values():
                        f_set.clear()
                pred_ptr_dicts = [ctx.ptr_dicts[pred] for pred in ctx.predecessors[stmt_no]]
                set_pin(ptr_dict_out, pred_ptr_dicts)

            if stmt.is_stmt_type(stmt_types.CAL):
                funcID = stmt.get_uid()
                if funcID not in updated_func_dict:
                    if not is_equal(ctx.ptr_dicts[stmt_no], old_dict) and ctx.successors[stmt_no]:
                        for succ in ctx.successors[stmt_no]:
                            ctx.push_stmt(succ)
                    continue

                actual_args = [arg.varName for arg in stmt.args]
                callee_ctx, is_new = get_or_create_context(funcID, ptr_dict_out, actual_args)
                callee_ctx.dependents.add((ctx.ctx_id, stmt_no))

                if is_new and callee_ctx.worklist_heap:
                    # Pause caller at this call site; prioritize new callee first
                    if ctx.worklist_heap:
                        schedule_outer(ctx.ctx_id, prioritize=False)
                    schedule_outer(callee_ctx.ctx_id, prioritize=True)
                    break

                if callee_ctx.ret_dict is not None:
                    new_dict = copy.deepcopy(callee_ctx.ret_dict)
                    ensure_all_keys(ctx.ptr_dicts, new_dict)
                    ctx.ptr_dicts[stmt_no] = new_dict
                    if not is_equal(ctx.ptr_dicts[stmt_no], old_dict) and ctx.successors[stmt_no]:
                        for succ in ctx.successors[stmt_no]:
                            ctx.push_stmt(succ)
                continue

            set_pout(ptr_dict_out, stmt)
            if not is_equal(ctx.ptr_dicts[stmt_no], old_dict) and ctx.successors[stmt_no]:
                for succ in ctx.successors[stmt_no]:
                    ctx.push_stmt(succ)

        # If this context finished its inner worklist, check if its summary changed
        if not ctx.worklist_heap:
            new_ret = ctx.compute_ret_dict()
            if ctx.ret_dict is None or not is_equal(ctx.ret_dict, new_ret):
                ctx.ret_dict = new_ret
                # Wake up callers in last_changed so they are processed FIRST
                for caller_id, call_stmt_no in ctx.dependents:
                    caller_ctx = contexts_by_id[caller_id]
                    old_call_out = copy.deepcopy(caller_ctx.ptr_dicts[call_stmt_no])
                    new_dict = copy.deepcopy(new_ret)
                    ensure_all_keys(caller_ctx.ptr_dicts, new_dict)
                    caller_ctx.ptr_dicts[call_stmt_no] = new_dict
                    if not is_equal(caller_ctx.ptr_dicts[call_stmt_no], old_call_out) and caller_ctx.successors[call_stmt_no]:
                        for succ in caller_ctx.successors[call_stmt_no]:
                            caller_ctx.push_stmt(succ)
                        schedule_outer(caller_id, prioritize=True)

    res = main_ctx.ret_dict if main_ctx.ret_dict is not None else main_ctx.compute_ret_dict()
    save_dict_to_json(res, result_dest + 'pta/final_out.json')
    save_dict_to_json({'status': 'completed'}, result_dest + 'info.json')
    print("VASCO PTA (confirmation)")
    print(f"Total statements evaluated (VASCO PTA): {total_eval_count}")
    return res
