"""TEST COPY ONLY (h2o-system-test). Fills the test database once with a copy of
the live one, so mohamad can check the new screens on his real data.

Runs before gunicorn on the test service only: it does nothing unless
SEED_FROM_URL is set, and the live service never has it. The live database is
opened READ ONLY (default_transaction_read_only): only SELECTs run there.
The copy is made once; a later deploy of the test service keeps the test data
(delete the setting "seeded_copy" in the test database to copy again)."""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _pg(url):
    return url.replace("postgres://", "postgresql://", 1) if url.startswith("postgres://") else url


def main():
    src_url = os.environ.get("SEED_FROM_URL", "").strip()
    if not src_url:
        return
    src_url, dst_url = _pg(src_url), _pg(os.environ.get("DATABASE_URL", ""))
    from sqlalchemy import create_engine, inspect, select, text
    from sqlalchemy.engine import make_url
    a, b = make_url(src_url), make_url(dst_url)
    if not dst_url or (a.host, a.database) == (b.host, b.database):
        print("seed_copy: target is the source, nothing done", flush=True)
        return

    os.environ.pop("RENDER", None)          # no background warm-up here: it would write to the test db mid-copy
    from app import create_app, db
    app = create_app()                       # makes the test schema (tables + new columns)
    with app.app_context():
        from app.models import Setting
        if db.session.get(Setting, "seeded_copy"):
            print("seed_copy: already copied, kept", flush=True)
            return
        t0 = time.time()
        args = {"options": "-c default_transaction_read_only=on"} if a.get_backend_name() == "postgresql" else {}
        src = create_engine(src_url, connect_args=args)
        have = {t: {c["name"] for c in inspect(src).get_columns(t)} for t in inspect(src).get_table_names()}
        tables = [t for t in db.metadata.sorted_tables if t.name in have]
        dst = db.engine
        with dst.begin() as out:
            for t in reversed(tables):       # the empty test db got default rows from create_app
                out.execute(t.delete())
            with src.connect() as inp:
                for t in tables:
                    cols = [c for c in t.columns if c.name in have[t.name]]
                    res = inp.execution_options(stream_results=True, yield_per=2000).execute(select(*cols))
                    n = 0
                    for part in res.partitions(2000):
                        out.execute(t.insert(), [dict(r._mapping) for r in part])
                        n += len(part)
                    print("seed_copy: %s %d rows" % (t.name, n), flush=True)
            if dst.dialect.name == "postgresql":
                for t in tables:
                    if "id" in t.c and t.c.id.primary_key and str(t.c.id.type).upper().startswith("INT"):
                        out.execute(text("SELECT setval(pg_get_serial_sequence(:t, 'id'), "
                                         "COALESCE((SELECT MAX(id) FROM \"%s\"), 1))" % t.name), {"t": t.name})
            out.execute(Setting.__table__.insert(), [{"key": "seeded_copy", "value": time.strftime("%Y-%m-%d %H:%M")}])
        print("seed_copy: done in %ds" % (time.time() - t0), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:                    # the test site still starts; the log says why
        print("seed_copy: FAILED %r" % e, flush=True)
