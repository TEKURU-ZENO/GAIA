from .contracts import Subtask

def plan_task(description:str)->list[Subtask]:
    research=Subtask(description=f"Research evidence, assumptions, and constraints for: {description}",required_capabilities=["research"])
    deliver=Subtask(description=f"Produce the requested deliverable: {description}",required_capabilities=["architecture"],dependencies=[research.id])
    return [research,deliver]
