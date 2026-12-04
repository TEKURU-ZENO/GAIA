from datetime import datetime,timezone,timedelta
from .contracts import MemoryRecord,MemoryScope,MemoryType,Retention

class RetentionPolicy:
    """Versioned policy values are configuration, not implicit deletion."""
    def __init__(self,ttl_days=None,forget_unverified_episodic_after_days:int=365,low_confidence_threshold:float=.2):
        self.ttl_days=ttl_days if ttl_days is not None else {MemoryType.WORKING:7,MemoryScope.TASK:30}
        if any(not isinstance(days,int) or days < 0 for days in self.ttl_days.values()):
            raise ValueError('Retention TTL values must be non-negative integer days')
        if forget_unverified_episodic_after_days < 0:
            raise ValueError('Episodic forgetting age must be non-negative')
        if not 0 <= low_confidence_threshold <= 1:
            raise ValueError('Low confidence threshold must be between zero and one')
        self.forget_unverified_episodic_after_days=forget_unverified_episodic_after_days
        self.low_confidence_threshold=low_confidence_threshold
    def expiry_for(self,record:MemoryRecord):
        days=self.ttl_days.get(record.type)
        if days is None and record.scope==MemoryScope.TASK:
            days=self.ttl_days.get(MemoryScope.TASK)
        return record.created_at+timedelta(days=days) if days is not None else record.expires_at
    def transition(self,record:MemoryRecord,now:datetime):
        if record.retention!=Retention.ACTIVE:return None
        expiry=record.expires_at or self.expiry_for(record)
        if expiry and expiry<=now:return Retention.ARCHIVED
        age=now-record.created_at
        if record.type==MemoryType.EPISODIC and record.verification.value=='unverified' and record.confidence<=self.low_confidence_threshold and age>=timedelta(days=self.forget_unverified_episodic_after_days):return Retention.FORGOTTEN
        return None
