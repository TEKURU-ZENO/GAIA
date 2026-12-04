import sqlite3,os
from contextlib import closing
from pathlib import Path
from security.tenant_storage import configure_postgres_connection,sqlite_tenant_path
class Metrics:
 def __init__(self,path=None):self.explicit_path=path is not None;self.url=None if path is not None else os.getenv('GAIA_DATABASE_URL');self.path=Path(path or os.getenv('GAIA_DB_PATH','.gaia/gaia.db'))
 def render(self):
  counts={}
  if self.url:
   import psycopg
   with configure_postgres_connection(psycopg.connect(self.url)) as db:
    for metric,table in [('tasks','tasks'),('worlds','worlds'),('workers','workers'),('evolution_candidates','evolution_candidates')]:
     exists=db.execute('SELECT to_regclass(%s)',(table,)).fetchone()[0]
     counts[metric]=db.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0] if exists else 0
  else:
   path=sqlite_tenant_path(self.path,explicit=self.explicit_path);path.parent.mkdir(parents=True,exist_ok=True)
   with closing(sqlite3.connect(path)) as db:
    for metric,table in [('tasks','tasks'),('worlds','worlds'),('workers','workers'),('evolution_candidates','evolution_candidates')]:
     exists=db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone()
     counts[metric]=db.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0] if exists else 0
  return ''.join(f"gaia_{name}_total {value}\n" for name,value in counts.items())

