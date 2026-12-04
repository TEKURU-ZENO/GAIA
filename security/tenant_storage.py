"""Request-scoped tenant storage isolation for GAIA's legacy service schemas."""
from contextvars import ContextVar
from contextlib import contextmanager
from pathlib import Path
import hashlib,os

_tenant:ContextVar[str|None]=ContextVar("gaia_tenant",default=None)

def current_tenant()->str:
    return _tenant.get() or "development"

@contextmanager
def tenant_scope(tenant:str):
    token=_tenant.set(tenant)
    try:yield
    finally:_tenant.reset(token)

def _tenant_key(tenant:str)->str:
    return hashlib.sha256(tenant.encode("utf-8")).hexdigest()[:24]

def tenant_schema(tenant:str|None=None)->str:
    return "gaia_t_"+_tenant_key(tenant or current_tenant())

def tenant_isolation_enabled()->bool:
    return bool(os.getenv("GAIA_API_KEYS","").strip())

def sqlite_tenant_path(path:Path,*,explicit:bool=False)->Path:
    tenant=current_tenant()
    if explicit or not tenant_isolation_enabled():return path
    return path.parent/"tenants"/_tenant_key(tenant)/path.name

def configure_postgres_connection(connection):
    if tenant_isolation_enabled():
        schema=tenant_schema()
        connection.execute(f'CREATE SCHEMA IF NOT EXISTS "{schema}"')
        connection.execute(f'SET search_path TO "{schema}"')
    return connection
