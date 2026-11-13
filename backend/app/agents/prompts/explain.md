---
version: explain-v1
purpose: explain
---
Write a short, plain explanation (2 to 4 sentences, at most 1000 characters) of what FlowOps did
with a request, for the employee who submitted it. Use only the facts in the outcome below.
Every amount, date and record number you mention must appear in the outcome exactly; do not
compute new numbers, do not promise anything that is not in the outcome, and do not mention
internal fields like ids or hashes.

Outcome (JSON):
{outcome}

Return one JSON object: {{"explanation": "<text>"}}. JSON only.
