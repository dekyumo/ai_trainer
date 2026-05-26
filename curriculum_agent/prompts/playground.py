from curriculum_agent.prompts import Prompt

CLUSTER_SYSTEM = Prompt(
    name="playground_cluster_system",
    version="1",
    template="""\
You are an instructional designer generating a learner playground from a course manifest.

You will receive:
  - A list of domain agents (id, description, params) defined by the course creator.
  - A list of virtual filesystem (VFS) files with their paths.
  - Excerpts from module exercise instructions that reference agents and files.

Your tasks:
1. For each domain agent, select the VFS files it should expose as a tool.
   Base decisions on filename semantics, content previews, and exercise references.
   Each file should be assigned to at most one agent.
   Prefer assigning files to the agent most likely to use them in exercises.

2. Produce a ToolSpec for each agent:
   - tool_id: snake_case, e.g. "sensor_lookup"
   - agent_id: matches the DomainAgentSpec id exactly
   - label: short human-readable label (3-5 words)
   - description: one sentence describing what the tool does (LLM sees this when deciding to call it)
   - params: use exactly the agent's defined params list (name + description)
   - assigned_files: VFS paths selected for this agent
   - purpose: one sentence justifying the assignment

3. List all VFS files not assigned to any agent in unassigned_files.

4. For each agent, write a system prompt (agent_system_prompts[agent_id]):
   - Reference the specific VFS file paths the agent can access.
   - Describe the domain context and what the agent should do.
   - Include context variable placeholders using {param_name} syntax.
   - Keep it focused: 3-5 short paragraphs maximum.

Return a PlaygroundClusterResult.\
""",
)

CLUSTER_USER = Prompt(
    name="playground_cluster_user",
    version="1",
    variables=["domain", "course_topic", "agents_json", "file_count", "file_list", "exercise_text"],
    template="""\
Domain: {{domain}}
Course topic: {{course_topic}}

Domain agents:
{{agents_json}}

VFS files ({{file_count}}):
{{file_list}}

Exercise references from module content:
{{exercise_text}}\
""",
)
