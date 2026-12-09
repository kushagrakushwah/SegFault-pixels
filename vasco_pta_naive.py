from pta_helper import *
import copy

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


total_eval_count = 0

def perform_vascopta(struct_dict, func_dict, global_var_dict, result_dest):
    updated_func_dict = get_updated_func_dict(struct_dict, func_dict, global_var_dict)

    startedAnalysis = {}
    completedAnalysis = {}

    for func in func_dict.keys():
        startedAnalysis[func] = []
        completedAnalysis[func] = []

    context = ('main', {}, [])

    res = vasco_pta_proc(struct_dict, updated_func_dict, global_var_dict, context, result_dest, startedAnalysis, completedAnalysis)
    save_dict_to_json(res, result_dest + 'pta/final_out.json')
    save_dict_to_json({'status': 'completed'}, result_dest + 'info.json')
    print("VASCO PTA (confirmation)")
    global total_eval_count
    print(f'Total statements evaluated (VASCO PTA): {total_eval_count}')
    return res

def vasco_pta_proc(struct_dict, func_dict, global_var_dict, context, result_dest, startedAnalysis:dict[str, list], completedAnalysis:dict[str, list]):

    args, var_dict, stmt_lst, successors, predecessors = func_dict[context[0]]

    ptr_dicts = [{}]
    set_ptr_dict(var_dict, struct_dict, ptr_dicts[0])
    set_ptr_dict(global_var_dict, struct_dict, ptr_dicts[0])
    add_ptr_dict(ptr_dicts[0], context[1], args, context[2])

    temp_ptr_dict = copy.deepcopy(ptr_dicts[0])
    for p_dict in temp_ptr_dict.values():
        for f_set in p_dict.values():
            f_set.clear()

    for _ in range(len(stmt_lst)-1):
        ptr_dicts.append(copy.deepcopy(temp_ptr_dict))
    del temp_ptr_dict

    startedAnalysis[context[0]].append(copy.deepcopy(context[1]))

    global total_eval_count
    iter = 0
    change = True
    while change:
        change = False
        iter += 1

        stmt_no = 0
        for stmt in stmt_lst:
            total_eval_count += 1
            old_dict = copy.deepcopy(ptr_dicts[stmt_no])
            ptr_dict_out = ptr_dicts[stmt_no]

            if predecessors[stmt_no]:
                for p_dict in ptr_dict_out.values():
                    for f_set in p_dict.values():
                        f_set.clear()
                pred_ptr_dicts = [ptr_dicts[pred] for pred in predecessors[stmt_no]]
                set_pin(ptr_dict_out, pred_ptr_dicts)

            if stmt.is_stmt_type(stmt_types.CAL):
                if not change:
                    funcID = stmt.get_uid()
                    if funcID not in func_dict:
                        if not is_equal(ptr_dicts[stmt_no], old_dict):
                            change = True
                        stmt_no += 1
                        continue
                    found = False
                    for sa_context in startedAnalysis[funcID]:
                        if is_equal(sa_context, ptr_dict_out):
                            found = True
                            break
                    if found:
                        if not is_equal(ptr_dicts[stmt_no], old_dict):
                            change = True
                        stmt_no += 1
                        continue
                    found = False
                    for ca_context in completedAnalysis[funcID]:
                        if is_equal(ca_context[0], ptr_dict_out):
                            new_dict = copy.deepcopy(ca_context[1])
                            found = True
                            break
                    if not found:
                        actual_args = [arg.varName for arg in stmt.args]
                        new_dict = copy.deepcopy(vasco_pta_proc(struct_dict, func_dict, global_var_dict, (funcID, ptr_dict_out, actual_args), result_dest, startedAnalysis, completedAnalysis))
                    
                    ensure_all_keys(ptr_dicts, new_dict)
                    ptr_dicts[stmt_no] = new_dict
                if not is_equal(ptr_dicts[stmt_no], old_dict):
                    change = True
                stmt_no += 1
                continue

            set_pout(ptr_dict_out, stmt)

            if not is_equal(ptr_dicts[stmt_no], old_dict):
                change = True

            stmt_no += 1

    entry_dict = startedAnalysis[context[0]].pop()
    ret_dict = copy.deepcopy(ptr_dicts[-1])
    if context[0] != 'main':
        for var in var_dict.keys():
            if not var.startswith('$o'):
                if var in ret_dict:
                    del ret_dict[var]
                for p_dict in ret_dict.values():
                    for f_set in p_dict.values():
                        f_set.discard(var)

    completedAnalysis[context[0]].append((entry_dict, ret_dict))
    return ret_dict

