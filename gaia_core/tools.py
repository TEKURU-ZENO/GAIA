"""Permission-checked tool dispatch for agents.

The registry is deliberately explicit: model text can name only registered
tools, every tool has a required agent permission and a validated input model,
and handlers are supplied by the application rather than evaluated as code.
"""
from dataclasses import dataclass
from typing import Any,Callable,Type
import json
from pydantic import BaseModel,ValidationError
from .contracts import AgentAction,AgentIdentity


@dataclass(frozen=True)
class ToolRegistration:
    name:str
    permission:str
    input_model:Type[BaseModel]
    handler:Callable[[BaseModel],Any]
    description:str=""


class ToolRegistry:
    def __init__(self):self._tools:dict[str,ToolRegistration]={}

    def register(self,name:str,permission:str,input_model:Type[BaseModel],handler:Callable[[BaseModel],Any],description:str=""):
        if not name or not permission:raise ValueError("Tool name and required permission are required")
        if name in self._tools:raise ValueError(f"Tool already registered: {name}")
        if not isinstance(input_model,type) or not issubclass(input_model,BaseModel):raise TypeError("Tool input_model must be a Pydantic model")
        self._tools[name]=ToolRegistration(name,permission,input_model,handler,description)

    def describe(self):
        return [{"name":t.name,"permission":t.permission,"description":t.description,"parameters":t.input_model.model_json_schema()} for t in sorted(self._tools.values(),key=lambda x:x.name)]

    def describe_for(self,identity:AgentIdentity):
        return [{"name":t.name,"permission":t.permission,"description":t.description,"parameters":t.input_model.model_json_schema()} for t in sorted(self._tools.values(),key=lambda x:x.name) if t.permission in identity.permissions]

    def execute(self,identity:AgentIdentity,action:AgentAction):
        tool=self._tools.get(action.action)
        if tool is None:raise LookupError(f"Unknown tool: {action.action}")
        if tool.permission not in identity.permissions:raise PermissionError(f"Agent {identity.id} lacks permission {tool.permission}")
        unexpected=set(action.parameters)-set(tool.input_model.model_fields)
        if unexpected:raise ValueError(f"Unexpected parameters for {tool.name}: {sorted(unexpected)}")
        try:arguments=tool.input_model.model_validate(action.parameters)
        except ValidationError as exc:raise ValueError(f"Invalid parameters for {tool.name}: {exc.errors(include_url=False)}") from exc
        result=tool.handler(arguments)
        if isinstance(result,BaseModel):result=result.model_dump(mode="json")
        try:return json.loads(json.dumps(result,allow_nan=False))
        except (TypeError,ValueError) as exc:raise ValueError("Tool result must be finite JSON data") from exc
