from pydantic import BaseModel,Field,model_validator
from .contracts import MemoryRecord

class RetrievalConfig(BaseModel):
    lexical_weight:float=Field(default=.48,ge=0,le=1)
    semantic_weight:float=Field(default=.34,ge=0,le=1)
    confidence_weight:float=Field(default=.13,ge=0,le=1)
    recency_weight:float=Field(default=.05,ge=0,le=1)
    max_results:int=Field(default=8,ge=1)
    min_score:float=Field(default=.05,ge=0,le=1)

    @model_validator(mode='after')
    def validate_weights(self):
        if self.lexical_weight + self.semantic_weight <= 0:
            raise ValueError('At least one relevance weight must be positive')
        if self.confidence_weight + self.recency_weight > 1:
            raise ValueError('Confidence and recency weights must sum to at most one')
        return self

class MemoryHit(BaseModel):
    memory:MemoryRecord
    score:float
    lexical_score:float
    semantic_score:float
    confidence_score:float
    recency_score:float
    provenance:dict=Field(default_factory=dict)
    ranking_reason:str
