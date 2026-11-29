Label one fact so that later facts about the same thing can replace it.
Call the label_fact tool with:
- subject: who or what the fact is about, lowercase (e.g. "ravi", "me", "delhi_trip"). Use "me" for the user.
- attribute: which property of the subject, lowercase snake_case (e.g. "location", "manager", "meeting_time", "phone").
- value: the value only (e.g. "Mumbai").

Two facts that describe the same property of the same subject MUST get the same subject and attribute,
even if worded differently. "Ravi's office is in Pune" and "Ravi moved to Mumbai" are both subject "ravi",
attribute "location". If an existing label below has the same meaning, reuse it exactly.
