#!/usr/bin/env python3
"""Run `kicad-route run` on a placed board with the base flags agent-ee's adapter passes.

Used only as the labelled secondary measurement when `agent-ee place run`
refuses a board. Runs on the host (PYTHONPATH=src):

    direct_route.py BOARD.kicad_pcb OUT_DIR BUDGET_S [ROUTER_CHECKOUT]
"""
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

from agent_ee import routing_adapter


def routing_checkout():
    from agent_ee.design_generate import router_checkout
    return router_checkout()['path']


def _summarize_operation_result(op_result):
    phases = op_result.get('phases') or []
    phase_ms = {}
    for row in phases:
        name = row.get('phase')
        if name:
            phase_ms[name] = phase_ms.get(name, 0) + int(row.get('elapsed_ms') or 0)
    routing = op_result.get('routing')
    pub = op_result.get('publication') or {}
    board_path = None
    dest = pub.get('destination_path')
    if pub.get('published') and dest and Path(dest).is_file():
        board_path = str(Path(dest).resolve())
    reason = op_result.get('reason')
    return {
        'board': board_path,
        'status': op_result.get('status'),
        'reason': reason,
        'wall_elapsed_ms': (op_result.get('budgets') or {}).get('wall_elapsed_ms'),
        'phases': phases,
        'phase_ms': phase_ms,
        'rust_route_s': round(phase_ms.get('rust_route', 0) / 1000.0, 3),
        'export_apply_s': round(
            (
                phase_ms.get('native_export', 0)
                + phase_ms.get('native_apply_validate', 0)
                + phase_ms.get('rust_refill_repair', 0)
                + phase_ms.get('final_publish', 0)
            )
            / 1000.0,
            3,
        ),
        'export_backend': op_result.get('export_backend'),
        'apply_backend': op_result.get('apply_backend'),
        'export_fallback_reason': op_result.get('export_fallback_reason'),
        'apply_fallback_reason': op_result.get('apply_fallback_reason'),
        'threads_used': op_result.get('threads_used'),
        'winning_arm': op_result.get('winning_arm'),
        'routing': routing,
        'expanded_states': routing.get('expanded_states') if isinstance(routing, dict) else None,
        'work_used': routing.get('work_used') if isinstance(routing, dict) else None,
        'validation': {'status': op_result.get('status'), 'reasons': [reason] if reason else []},
    }


def _ensure_native_parent_dirs(out, argv):
    (out / 'out' / 'native').mkdir(parents=True, exist_ok=True)
    argv_list = [str(a) for a in argv]
    if 'route-native' in argv_list:
        idx = argv_list.index('route-native')
        if idx + 2 < len(argv_list):
            Path(argv_list[idx + 2]).parent.mkdir(parents=True, exist_ok=True)
        for flag in ('--operation-result', '--save-request'):
            if flag in argv_list:
                pos = argv_list.index(flag)
                if pos + 1 < len(argv_list):
                    Path(argv_list[pos + 1]).parent.mkdir(parents=True, exist_ok=True)


def main():
    board, out, budget = Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3])
    checkout = sys.argv[4] if len(sys.argv) > 4 else routing_checkout()
    staged = out / 'candidate' / board.stem
    staged.mkdir(parents=True)
    for suffix in ('.kicad_pcb', '.kicad_pro', '.kicad_dru'):
        if board.with_suffix(suffix).is_file():
            shutil.copyfile(board.with_suffix(suffix), staged / f'board{suffix}')
    argv = routing_adapter.board_route_argv(checkout, staged, out / 'out', design_name=board.stem, budget_s=budget)
    _ensure_native_parent_dirs(out, argv)
    env = routing_adapter.board_route_env(checkout, out / 'home')
    start = time.monotonic()
    with routing_adapter.route_process_env(argv, env) as child_env:
        proc = subprocess.run(argv, env=child_env, capture_output=True, text=True)
    (out / 'kicad-route.stdout').write_text(proc.stdout)
    (out / 'kicad-route.stderr').write_text(proc.stderr)
    record = {'argv': argv, 'exit_code': proc.returncode, 'elapsed_s': round(time.monotonic() - start, 1), 'board': None}
    argv_list = [str(a) for a in argv]
    op_candidates = []
    if '--operation-result' in argv_list:
        pos = argv_list.index('--operation-result')
        if pos + 1 < len(argv_list):
            op_candidates.append(Path(argv_list[pos + 1]))
    op_candidates.extend([out / 'out' / 'operation-result.json', out / 'operation-result.json'])
    op_result_path = next((p for p in op_candidates if p.is_file()), None)
    if op_result_path is not None:
        op_result = json.loads(op_result_path.read_text())
        record.update(_summarize_operation_result(op_result))
    else:
        results = sorted(out.glob('out/runs/*/*/*/result.json'))
        if results:
            result = json.loads(results[-1].read_text())
            record['routing'] = result.get('routing')
            candidate = (result.get('candidate') or {}).get('board')
            if candidate and (Path.cwd() / candidate).is_file():   # the router reports paths from its cwd
                record['board'] = str((Path.cwd() / candidate).resolve())
            record['validation'] = {key: (result.get('validation') or {}).get(key) for key in ('status', 'reasons')}
    (out / 'direct-route.json').write_text(json.dumps(record, indent=1) + '\n')
    print(json.dumps(record, indent=1))


if __name__ == '__main__':
    main()
