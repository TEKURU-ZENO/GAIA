from fastapi import Header,HTTPException
import os,hmac

def tenant_context(x_gaia_tenant:str|None=Header(default=None),authorization:str|None=Header(default=None)):
    """Strict tenant-key mapping when GAIA_API_KEYS is configured; isolated dev tenant otherwise."""
    configured=os.getenv('GAIA_API_KEYS','').strip()
    if not configured:
        if x_gaia_tenant not in (None,'development'):raise HTTPException(403,'Only the isolated development tenant is enabled')
        return 'development'
    if not authorization or not authorization.lower().startswith('bearer '):raise HTTPException(401,'Bearer token required')
    token=authorization.split(' ',1)[1]
    pairs=dict(item.split(':',1) for item in configured.split(',') if ':' in item)
    tenant=next((value for key,value in pairs.items() if hmac.compare_digest(key,token)),None)
    if not tenant or (x_gaia_tenant and x_gaia_tenant!=tenant):raise HTTPException(403,'Tenant authorization failed')
    return tenant
