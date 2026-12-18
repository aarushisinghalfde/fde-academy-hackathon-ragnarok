"""Read-only access to the claims database. Writes are impossible: the file is opened with mode=ro
and query_only is set, and ad-hoc SQL must pass is_safe_select()."""
import os
import re
import sqlite3

import tracing

_SQL_IN = lambda d: {"sql": " ".join(d["sql"].split()), "args": list(d.get("args") or ())}


class DB:
    def __init__(self, data_dir):
        path = os.path.abspath(os.path.join(data_dir, "database", "lanesure_claims.db"))
        self.con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)
        self.con.row_factory = sqlite3.Row
        self.con.execute("PRAGMA query_only = ON")

    @tracing.traceable(name="sql", run_type="tool", process_inputs=_SQL_IN,
                       process_outputs=lambda o: {"rows": len(o), "data": o[:20]})
    def all(self, sql, *args):
        return [dict(r) for r in self.con.execute(sql, args)]

    @tracing.traceable(name="sql", run_type="tool", process_inputs=_SQL_IN,
                       process_outputs=lambda o: {"rows": int(o is not None), "data": o})
    def one(self, sql, *args):
        r = self.con.execute(sql, args).fetchone()
        return dict(r) if r else None

    @tracing.traceable(name="sql", run_type="tool", process_inputs=_SQL_IN,
                       process_outputs=lambda o: {"value": o})
    def scalar(self, sql, *args):
        r = self.con.execute(sql, args).fetchone()
        return r[0] if r else None


FORBIDDEN = re.compile(r"\b(insert|update|delete|drop|alter|create|replace|attach|detach|pragma|vacuum)\b", re.I)


def is_safe_select(sql):
    s = sql.strip().rstrip(";")
    return s.lower().startswith(("select", "with")) and ";" not in s and not FORBIDDEN.search(s)
