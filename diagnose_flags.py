import sys
import time
import traceback
sys.path.insert(0, 'POL Analyser')
sys.path.insert(0, '.')

from services.audit_service import AuditService
import merge_logic

svc = AuditService(None)
db = merge_logic.DB_NAME
table = merge_logic.TABLE_NAME

for f in [17, 18, 19, 21, 22, 32, 33]:
    print(f"Starting Flag {f}...", flush=True)
    t0 = time.time()
    try:
        res = svc._run_flag_function(f, db, table)
        elapsed = round(time.time() - t0, 2)
        if res is None:
            print(f"Flag {f}: None ({elapsed}s)", flush=True)
        elif res.get("error"):
            print(f"Flag {f}: ERROR: {res.get('error')} ({elapsed}s)", flush=True)
        else:
            fc = len(res.get("flagged_df")) if res.get("flagged_df") is not None else 0
            dc = len(res.get("detail_df")) if res.get("detail_df") is not None else 0
            print(f"Flag {f}: SUCCESS ({elapsed}s) -> flagged={fc}, detail={dc}", flush=True)
    except Exception as e:
        elapsed = round(time.time() - t0, 2)
        print(f"Flag {f}: EXCEPTION ({elapsed}s): {e}", flush=True)
        traceback.print_exc()
