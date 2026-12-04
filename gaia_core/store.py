import os, sqlite3
from pathlib import Path
from security.tenant_storage import configure_postgres_connection,sqlite_tenant_path
from .contracts import Task, AgentIdentity, AgentState, AgentMessage, ExecutionEvent

class Store:
    """PostgreSQL if GAIA_DATABASE_URL is configured; SQLite for local development."""
    def __init__(self,path=None):
        self.explicit_path=path is not None
        self.url=None if path is not None else os.getenv("GAIA_DATABASE_URL"); self.pg=None
        if self.url:
            try: import psycopg
            except ImportError as e: raise RuntimeError("Install psycopg[binary] for PostgreSQL") from e
            self.pg=psycopg
        else:
            self.path=Path(path or os.getenv("GAIA_DB_PATH",".gaia/gaia.db")); self.path.parent.mkdir(parents=True,exist_ok=True)
        self.migrate()
    def connect(self):
        if self.pg:return configure_postgres_connection(self.pg.connect(self.url))
        path=sqlite_tenant_path(self.path,explicit=self.explicit_path);path.parent.mkdir(parents=True,exist_ok=True)
        return sqlite3.connect(path)
    def execute(self,db,sql,args=()): return db.execute(sql.replace("?","%s") if self.pg else sql,args)
    def migrate(self):
        with self.connect() as db:
            self.execute(db,"CREATE TABLE IF NOT EXISTS schema_migrations(version TEXT PRIMARY KEY)")
            migration=Path(__file__).resolve().parent.parent/"infrastructure"/"database"/"migrations"/"001_initial.sql"
            applied=self.execute(db,"SELECT version FROM schema_migrations WHERE version=?",("001_initial",)).fetchone()
            if not applied:
                for statement in migration.read_text(encoding="utf-8").split(";"):
                    if statement.strip(): self.execute(db,statement)
                self.execute(db,"INSERT INTO schema_migrations(version) VALUES(?)",("001_initial",))
    def save_agent(self,i,s):
        with self.connect() as d:self.execute(d,'INSERT INTO agents VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET identity=excluded.identity,state=excluded.state',(str(i.id),i.model_dump_json(),s.model_dump_json()))
    def agents(self):
        with self.connect() as d:return [(AgentIdentity.model_validate_json(i),AgentState.model_validate_json(s)) for i,s in self.execute(d,'SELECT identity,state FROM agents').fetchall()]
    def save_task(self,t):
        with self.connect() as d:self.execute(d,'INSERT INTO tasks VALUES(?,?) ON CONFLICT(id) DO UPDATE SET body=excluded.body',(str(t.id),t.model_dump_json()))
    def task(self,tid):
        with self.connect() as d:r=self.execute(d,'SELECT body FROM tasks WHERE id=?',(str(tid),)).fetchone()
        return Task.model_validate_json(r[0]) if r else None
    def tasks(self):
        with self.connect() as d:values=[Task.model_validate_json(x[0]) for x in self.execute(d,'SELECT body FROM tasks ORDER BY rowid DESC' if not self.pg else 'SELECT body FROM tasks').fetchall()]
        return values if not self.pg else sorted(values,key=lambda task:task.created_at,reverse=True)
    def event(self,e):
        with self.connect() as d:self.execute(d,'INSERT INTO events VALUES(?,?,?)',(str(e.id),str(e.task_id),e.model_dump_json()))
    def events(self,tid):
        q='SELECT body FROM events WHERE task_id=? ORDER BY rowid' if not self.pg else 'SELECT body FROM events WHERE task_id=?'
        with self.connect() as d:values=[ExecutionEvent.model_validate_json(x[0]) for x in self.execute(d,q,(str(tid),)).fetchall()]
        return values if not self.pg else sorted(values,key=lambda event:event.timestamp)
    def message(self,m):
        with self.connect() as d:self.execute(d,'INSERT INTO messages VALUES(?,?,?)',(str(m.id),str(m.task_id),m.model_dump_json()))
    def messages(self,tid):
        q='SELECT body FROM messages WHERE task_id=? ORDER BY rowid' if not self.pg else 'SELECT body FROM messages WHERE task_id=?'
        with self.connect() as d:values=[AgentMessage.model_validate_json(x[0]) for x in self.execute(d,q,(str(tid),)).fetchall()]
        return values if not self.pg else sorted(values,key=lambda message:message.timestamp)
