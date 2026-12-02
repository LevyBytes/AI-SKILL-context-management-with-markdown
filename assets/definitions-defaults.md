# Definition defaults

Project setup writes each definition below into the new project's `DEFINITIONS.md` through `definitions.py`, citing this file, the definition's line and its first six words as its source. Each line holds one term in bold, a colon and its definition, then its metadata in an HTML comment: `topic` and `subtopic`.

- **Rule type**: The kind of norm a rule states about an action: a permission, a prohibition or a duty. <!-- {"topic": "rules", "subtopic": ["type"]} -->
- **Permission**: A rule that allows an action without requiring it, such as an exception to a prohibition. <!-- {"topic": "rules", "subtopic": ["permission"]} -->
- **Prohibition**: A rule that forbids an action. <!-- {"topic": "rules", "subtopic": ["prohibition"]} -->
- **Duty**: A rule that requires an action, or a property that work or its output must have. <!-- {"topic": "rules", "subtopic": ["duty"]} -->
- **Rule condition**: A clause that limits when a rule applies, such as "unless the owner asks". It does not give the rule a second type. <!-- {"topic": "rules", "subtopic": ["condition"]} -->
- **In force**: Said of a rule from the owner's message that set it until the owner changes or withdraws it. <!-- {"topic": "rules", "subtopic": ["status"]} -->
- **Task**: One unit of owner-approved work. It records the owner's message that approved it, what it changes, what the approval allows and excludes, and its state. <!-- {"topic": "tasks", "subtopic": ["task"]} -->
- **Task state**: Where a task stands: always exactly one of queued, in progress, blocked, verified or dropped. <!-- {"topic": "tasks", "subtopic": ["state"]} -->
- **Queued task**: A task approved and waiting to start, held by no session. <!-- {"topic": "tasks", "subtopic": ["queued"]} -->
- **Task in progress**: A task that one session has started and holds. <!-- {"topic": "tasks", "subtopic": ["progress"]} -->
- **Blocked task**: A task that cannot go on until the owner answers, a recorded blocker is solved or a task it depends on is verified. <!-- {"topic": "tasks", "subtopic": ["blocked"]} -->
- **Verified task**: A task whose check command passed, or whose evidence file was written after it started. <!-- {"topic": "tasks", "subtopic": ["verified"]} -->
- **Dropped task**: A task the owner withdrew. <!-- {"topic": "tasks", "subtopic": ["dropped"]} -->
- **Task claim**: The record of which session holds a task in progress: its harness, its session id and when it took the task. <!-- {"topic": "tasks", "subtopic": ["claim"]} -->
- **Handover**: The owner moving a task from the session that holds it to another session. <!-- {"topic": "tasks", "subtopic": ["handover"]} -->
- **Session status**: Whether a session still holds its work. It is active while its hook state shows a recent event and no session end, ended once its session end is recorded, and stale otherwise. <!-- {"topic": "sessions", "subtopic": ["status"]} -->
- **Gotcha**: When an agent breaks an owner instruction or rule, takes a logical shortcut to avoid an instruction or rule, acts on an unverified assumption, or contradicts its own plan. <!-- {"topic": "records", "subtopic": ["gotcha"]} -->
- **Vulnerability**: A suspected weakness in a project's code. <!-- {"topic": "records", "subtopic": ["vulnerability"]} -->
