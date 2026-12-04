from typing import Protocol,Sequence
from hashlib import sha256
import math,re

class EmbeddingProvider(Protocol):
    def embed(self,text:str)->Sequence[float]:...

class LocalHashEmbeddings:
    """Deterministic offline feature hashing over words and character n-grams."""
    def __init__(self,dimensions:int=256):
        if dimensions<64:raise ValueError('Embedding dimensions must be >=64')
        self.dimensions=dimensions
    def embed(self,text:str)->list[float]:
        features=[]
        for token in re.findall(r"[a-z0-9]+",text.lower()):
            features.append('w:'+token)
            padded='^'+token+'$'
            features.extend('c:'+padded[i:i+3] for i in range(max(1,len(padded)-2)))
        vec=[0.0]*self.dimensions
        for feat in features:
            digest=sha256(feat.encode()).digest();bucket=int.from_bytes(digest[:4],'big')%self.dimensions
            vec[bucket]+=1.0 if digest[4]&1 else -1.0
        norm=math.sqrt(sum(v*v for v in vec))
        return [v/norm for v in vec] if norm else vec

def cosine(a:Sequence[float],b:Sequence[float])->float:
    if len(a)!=len(b) or not a:return 0.0
    return max(0.0,min(1.0,sum(x*y for x,y in zip(a,b))))
