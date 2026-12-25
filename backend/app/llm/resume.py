"""Resume exact successful structured calls after a failed run. Never cache a test outcome."""

import hashlib
import json
import sqlite3
from contextlib import closing
from time import time


class Resume:
    def __init__(self, provider, root, *identity):
        self.provider = provider
        self.meter = provider.meter
        self.hits = []
        self.scope = self.digest([self.meter.model, *identity])
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = root / "resume.db"
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS stages(scope TEXT,k TEXT,data TEXT,expires REAL,PRIMARY KEY(scope,k))"
            )
            db.execute("DELETE FROM stages WHERE expires<?", (time(),))

    @staticmethod
    def digest(data):
        return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()

    async def structured(self, system, user, schema):
        k = self.digest([system, user, schema.model_json_schema()])
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute(
                "SELECT data FROM stages WHERE scope=? AND k=? AND expires>?",
                (self.scope, k, time()),
            ).fetchone()
        if row:
            answer = schema.model_validate_json(row[0], strict=True)
            self.hits.append(schema.__name__)
            return answer
        answer = await self.provider.structured(system, user, schema)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                "INSERT OR REPLACE INTO stages VALUES(?,?,?,?)",
                (self.scope, k, answer.model_dump_json(), time() + 86400),
            )
        return answer

    def finish(self, result):
        result["resumed_stages"] = self.hits
        if result["status"] == "proposal_ready":
            with closing(sqlite3.connect(self.path)) as db, db:
                db.execute("DELETE FROM stages WHERE scope=?", (self.scope,))
