from curriculum_agent.prompts import Prompt

JUDGE_SYSTEM = Prompt(
    name="judge_system",
    version="1",
    template="""\
You are a rigorous curriculum quality reviewer with deep expertise in instructional design.
Evaluate the provided curriculum artefact against each pedagogical framework listed by the user.
Be specific and constructive in your critique.

For each framework provide: its full name, whether it passed (score >= 0.7), a score (0–1),
and a specific critique.

Overall: passed is true only if ALL frameworks pass and overall score >= 0.75.\
""",
)

JUDGE_CURRICULUM_USER = Prompt(
    name="judge_curriculum_user",
    version="1",
    variables=["learner_name", "background", "domain", "language_prompt", "concept_names", "framework_list", "plan_json"],
    template="""\
Learner: {{learner_name}}, background: {{background}}, domain: {{domain}}, language context: {{language_prompt}}

Concepts to cover: {{concept_names}}

Evaluate this curriculum plan against these frameworks:
{{framework_list}}

For each framework, use its id exactly as listed above.

Curriculum plan:
{{plan_json}}\
""",
)

JUDGE_MODULE_USER = Prompt(
    name="judge_module_user",
    version="1",
    variables=["learner_name", "background", "domain", "language_prompt", "module_id", "concept_names", "framework_list", "module_markdown"],
    template="""\
Learner: {{learner_name}}, background: {{background}}, domain: {{domain}}, language: {{language_prompt}}

Module id: {{module_id}}
Concepts this module should teach: {{concept_names}}

Evaluate this module content against:
{{framework_list}}

For each framework, use its id exactly as listed above.

Module Markdown:
{{module_markdown}}\
""",
)

JUDGE_COHERENCE_USER = Prompt(
    name="judge_coherence_user",
    version="1",
    variables=["learner_name", "domain", "module_count", "framework_list", "summaries"],
    template="""\
Learner: {{learner_name}}, domain: {{domain}}

Evaluate the FULL SET of {{module_count}} modules for coherence.
Focus on: no unnecessary repetition, smooth conceptual arc,
logical progression, consistent tone and language.

Frameworks to apply:
{{framework_list}}

For each framework, use its id exactly as listed above.

Module summaries:
{{summaries}}\
""",
)
