"""Role-specific handoffs for product, design, engineering, quality and release."""
from model_worker import complete, work

ROLES = {
    "product_manager":"Define one measurable user outcome and one failure condition.",
    "architect":"Identify the integration boundary and constraints to preserve.",
    "ux_designer":"Specify accessible desktop and narrow-screen interactions.",
    "software_engineer":"Implement the approved product change.",
    "qa_engineer":"Interpret the observed browser test. Give a concrete repair instruction if it failed.",
    "release_engineer":"Summarize the clean replay evidence and any remaining coverage limitation."
}


class Team:
    def __init__(self, candidate, paths, goal, record):
        self.candidate, self.paths, self.goal, self.record = candidate, paths, goal, record

    def act(self, role, handoff):
        self.record("role_started", role=role)
        task = f"Goal: {self.goal}\nIncoming handoff: {handoff}\nAs senior {role}, {ROLES[role]}"
        if role == "software_engineer":
            reply = work("build", task, self.candidate, self.paths)
        else:
            reply = complete("Give a handoff under 45 words. "+task,
                             self.candidate, [], raw=True)
        self.record("role_finished", role=role, handoff=reply)
        return reply

    def plan(self):
        requirements = self.act("product_manager", self.goal)
        architecture = self.act("architect", requirements)
        design = self.act("ux_designer", requirements + "\n" + architecture)
        return "\n".join((requirements, architecture, design))
