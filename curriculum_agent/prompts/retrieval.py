from curriculum_agent.prompts import Prompt

PAGE_GATE_SYSTEM = Prompt(
    name="retrieval_page_gate_system",
    version="1",
    variables=["course_topic", "domain"],
    template="""\
You are helping build a curriculum on {{course_topic}} for a {{domain}} professional.
Evaluate this web page: can it be used to learn more about {{course_topic}}?
If it is, summarise it for a curriculum designer.
Reject pages that are: 
- noisy search results: paywalled, mostly navigation/links, SEO spam, or off-topic.\
- unrelated to the course topic: {{course_topic}}
- too difficult or too easy for the {{domain}} professional
- not in the native language of the professional
""",
)

PAGE_GATE_USER = Prompt(
    name="retrieval_page_gate_user",
    version="1",
    variables=["url", "title", "content"],
    template="""\
URL: {{url}}
Title: {{title}}

Content:
{{content}}\
""",
)

VIDEO_GATE_SYSTEM = Prompt(
    name="retrieval_video_gate_system",
    version="1",
    variables=["course_topic", "domain"],
    template="""\
You are helping build a curriculum on {{course_topic}} for a {{domain}} professional.
Evaluate this video transcript: can it be used to learn more about {{course_topic}}?
If it is, summarise it for a curriculum designer.
Reject videos that are:
- promotional, off-topic, too shallow, or without useful content.\
- unrelated to the course topic: {{course_topic}}
- too difficult or too easy for the {{domain}} professional
- not in the native language of the professional
""",
)

VIDEO_GATE_USER = Prompt(
    name="retrieval_video_gate_user",
    version="1",
    variables=["url", "title", "transcript"],
    template="""\
Title: {{title}}
URL: {{url}}

Transcript:
{{transcript}}\
""",
)
