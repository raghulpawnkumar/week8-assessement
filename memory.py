import hashlib
import math
from database import all_memories, store_memory

def embed(text, dimensions=64):
    # Offline deterministic hashed-token vector (demonstration embedding).
    vector=[0.0]*dimensions
    for token in text.lower().split():
        digest=hashlib.sha256(token.encode()).digest()
        idx=int.from_bytes(digest[:4],"big")%dimensions
        vector[idx]+=1.0 if digest[4]%2 else -1.0
    norm=math.sqrt(sum(x*x for x in vector)) or 1.0
    return [x/norm for x in vector]

def remember_facts(run_id, facts):
    for fact in facts[:3]:
        store_memory(run_id,fact,embed(fact))

def retrieve_memory(query, limit=3):
    q=embed(query)
    scored=[]
    for row in all_memories():
        v=__import__("json").loads(row["embedding"])
        score=sum(a*b for a,b in zip(q,v))
        scored.append((score,row["fact"]))
    return [fact for _,fact in sorted(scored,reverse=True)[:limit]]

class ShortTermMemory:
    def __init__(self, window=8): self.window=window; self.messages=[]
    def add(self, role, content):
        self.messages.append({"role":role,"content":content})
        self.messages=self.messages[-self.window:]
