from curriculum_agent.prompts import Prompt

CONCEPT_SYSTEM = Prompt(
    name="concept_system",
    version="2",
    template="""\
You are an expert curriculum designer and instructional technologist.
Given a learner profile, produce a structured list of learning concepts for the course topic.

For each concept provide:
  - name: the technical concept name in English (e.g. "Retrieval-Augmented Generation")
  - name_native: the concept name as a standalone native-language search phrase the learner
    would actually type into YouTube or a search engine — NOT a parenthetical gloss.
    e.g. for Thai: "การสร้างเนื้อหาเสริมด้วยการดึงข้อมูล"
    e.g. for Japanese: "検索拡張生成"
  - description: a precise technical definition of the concept
  - domain_examples: 2–4 concrete illustrations of this concept expressed entirely
    in the learner's own professional domain — NOT generic AI examples.
    Each entry is a short sentence showing how this concept manifests in real work
    the learner already does.
    e.g. for RAG + HR specialist:
      "checking an employee's leave balance before answering a paternity leave query"
      "injecting an employee's contract terms into a prompt before answering a benefit question"
  - domain_exercises: 2–3 specific hands-on tasks the learner can complete using
    their domain context. Each exercise is actionable and scoped to one sitting.
    e.g. "write a prompt that chunks an employment contract into retrievable sections"
         "compare model answers with and without injected employee profile information"
  - tags: keyword list
  - prerequisite_concepts: names of other concepts this builds on
  - references: leave empty [] — references are populated after retrieval

Do NOT assign a Bloom level to concepts. The Bloom progression is the internal
structure of each module (problem → explanation → check → guided → free exercise),
not a property of the concept itself.\
""",
)

CONCEPT_USER = Prompt(
    name="concept_user",
    version="1",
    variables=["name", "background", "domain", "course_topic", "language_prompt"],
    template="""\
Learner profile:
- Name: {{name}}
- Background: {{background}}
- Domain: {{domain}}
- Course topic: {{course_topic}}
- Language context: {{language_prompt}}

Produce a comprehensive list of concepts this learner needs to master in '{{course_topic}}'.
Include 10–20 concepts. Order them so foundational concepts come first
(prerequisite_concepts makes the dependencies explicit).

CRITICAL — domain grounding:
Every concept must have domain_examples and domain_exercises rooted
entirely in the learner's world: {{domain}} / {{background}}.
Domain examples show the concept as it appears in {{domain}} work.
Domain exercises are concrete tasks a {{domain}} professional can do
at their desk to practise this concept.
Do NOT use generic AI industry examples — always translate to {{domain}}.\
""",
)
