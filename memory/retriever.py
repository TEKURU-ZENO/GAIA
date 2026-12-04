from collections import Counter
from datetime import datetime,timezone
import math
import re
from .contracts import MemoryRecord
from .embeddings import EmbeddingProvider,LocalHashEmbeddings,cosine
from .retrieval import RetrievalConfig,MemoryHit

class HybridMemoryRetriever:
    def __init__(self,embeddings:EmbeddingProvider|None=None,config:RetrievalConfig|None=None):
        self.embeddings=embeddings or LocalHashEmbeddings();self.config=config or RetrievalConfig()
    def rank(self,query:str,memories:list[MemoryRecord],limit:int|None=None)->list[MemoryHit]:
        if not query.strip() or not memories:return []
        if limit is not None and limit < 1:raise ValueError('Retrieval limit must be positive')
        tokenize=lambda text: re.findall(r"[a-z0-9]+",text.lower())
        qterms=Counter(tokenize(query));docs=[Counter(tokenize(m.content)) for m in memories];n=len(docs);avgdl=sum(sum(d.values()) for d in docs)/max(n,1)
        if not qterms:return []
        dfs=Counter(t for doc in docs for t in doc);raw=[]
        qvec=self.embeddings.embed(query)
        now=datetime.now(timezone.utc)
        for m,doc in zip(memories,docs):
            dl=max(1,sum(doc.values()));lex=0.0
            for term,qtf in qterms.items():
                tf=doc.get(term,0)
                if not tf:continue
                idf=math.log(1+(n-dfs[term]+.5)/(dfs[term]+.5))
                lex+=idf*(tf*2.2)/(tf+1.2*(.25+.75*dl/max(avgdl,1)))*min(qtf,2)
            sem=cosine(qvec,self.embeddings.embed(m.content));confidence=m.confidence
            age=max(0,(now-m.created_at).total_seconds())/86400;recency=1/(1+age/180)
            raw.append((lex,sem,confidence,recency,m))
        max_lex=max((x[0] for x in raw),default=0) or 1
        cfg=self.config;hits=[]
        for lex,sem,conf,rec,m in raw:
            lexical=lex/max_lex
            relevance=(cfg.lexical_weight*lexical+cfg.semantic_weight*sem)/max(cfg.lexical_weight+cfg.semantic_weight,1e-9)
            quality=(1-cfg.confidence_weight-cfg.recency_weight)+cfg.confidence_weight*conf+cfg.recency_weight*rec
            score=relevance*quality
            if score<cfg.min_score:continue
            hits.append(MemoryHit(memory=m,score=score,lexical_score=lexical,semantic_score=sem,confidence_score=conf,recency_score=rec,provenance=m.provenance,ranking_reason='hybrid BM25-style lexical + deterministic local embedding + confidence + recency'))
        hits.sort(key=lambda h:(h.score,h.lexical_score,h.memory.confidence),reverse=True)
        return hits[:limit or cfg.max_results]
