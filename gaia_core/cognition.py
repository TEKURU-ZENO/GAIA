import json, os, urllib.request
class Provider:
    def generate(self,role,instruction,context)->str: raise NotImplementedError
    def generate_with_tools(self,role,instruction,context,tools):
        """Backward-compatible structured action interface for providers."""
        return {"text":self.generate(role,instruction,context),"action":None}
class LocalProvider(Provider):
    def generate(self,role,instruction,context):
        return f"{role.title()} output (local deterministic provider): {instruction}\n\nContext: {context}"
class OpenAICompatibleProvider(Provider):
    def __init__(self):
        self.url=os.getenv("GAIA_LLM_BASE_URL","https://api.openai.com/v1/chat/completions"); self.key=os.getenv("GAIA_LLM_API_KEY"); self.model=os.getenv("GAIA_LLM_MODEL","gpt-4o-mini")
    def generate(self,role,instruction,context):
        if not self.key: raise RuntimeError("GAIA_LLM_API_KEY is required")
        body=json.dumps({"model":self.model,"messages":[{"role":"system","content":f"You are GAIA {role}. Follow the task, state assumptions, and be concise."},{"role":"user","content":instruction+"\n\n"+context}]}).encode()
        req=urllib.request.Request(self.url,data=body,headers={"Authorization":f"Bearer {self.key}","Content-Type":"application/json"})
        with urllib.request.urlopen(req,timeout=60) as r:return json.loads(r.read())["choices"][0]["message"]["content"]
    def generate_with_tools(self,role,instruction,context,tools):
        if not tools:return {"text":self.generate(role,instruction,context),"action":None}
        if not self.key:raise RuntimeError("GAIA_LLM_API_KEY is required")
        declared=[{"type":"function","function":{"name":t["name"],"description":t["description"] or t["name"],"parameters":t["parameters"]}} for t in tools]
        body=json.dumps({"model":self.model,"messages":[{"role":"system","content":f"You are GAIA {role}. Follow task constraints. Use a listed function only when needed; never invent tool permissions."},{"role":"user","content":instruction+"\n\n"+context}],"tools":declared,"tool_choice":"auto"}).encode()
        req=urllib.request.Request(self.url,data=body,headers={"Authorization":f"Bearer {self.key}","Content-Type":"application/json"})
        with urllib.request.urlopen(req,timeout=60) as r:message=json.loads(r.read())["choices"][0]["message"]
        calls=message.get("tool_calls") or []
        if calls:
            call=calls[0];arguments=json.loads(call["function"].get("arguments") or "{}")
            if not isinstance(arguments,dict):raise ValueError("Tool arguments must be a JSON object")
            return {"text":message.get("content") or "","action":{"action":call["function"]["name"],"parameters":arguments,"rationale":"Provider-selected structured tool call."}}
        return {"text":message.get("content") or "","action":None}
def provider(): return OpenAICompatibleProvider() if os.getenv("GAIA_LLM_API_KEY") else LocalProvider()
