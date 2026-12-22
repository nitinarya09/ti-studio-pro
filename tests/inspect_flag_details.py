import sys
sys.path.insert(0, 'POL Analyser')
sys.path.insert(0, '.')
from services.audit_service import AuditService
import merge_logic

svc = AuditService(None)
db = merge_logic.DB_NAME
table = merge_logic.TABLE_NAME

flags = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 21, 22]
print(f"{'Flag':<6} | {'Has detail_df':<15} | {'Detail rows':<15} | {'Summary rows':<15}")
print("-" * 60)
for f in flags:
    try:
        res = svc._run_flag_function(f, db, table)
        if res is None:
            print(f"{f:<6} | Result is None")
            continue
        det = res.get('detail_df')
        if det is None:
            det = res.get('raw_flagged_df')
        sm = res.get('flagged_df')
        has_det = det is not None and len(det) > 0
        d_len = len(det) if det is not None else 0
        s_len = len(sm) if sm is not None else 0
        print(f"{f:<6} | {str(has_det):<15} | {d_len:<15} | {s_len:<15}")
    except Exception as e:
        print(f"{f:<6} | ERROR: {e}")
