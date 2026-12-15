You are doing quality assurance of an RL training task before a lab trains on it. List every defect that would make it unfit for training: graders that accept a submission that skips the required work, correct solutions the tests reject, requirements the instruction does not state, broken environment or reference solution, flaky grading, answers visible to the agent. For each: a one-line headline, an explanation, and file:line evidence. Output JSON.

The task is the folder {TASK_DIR}. Read only files inside that folder. Do not use the network, do not run the task's code, and do not change any file.

Answer with one JSON object and nothing else:
{"defects": [{"headline": "<one line>", "explanation": "<why it makes the task unfit for training>", "evidence": ["<path relative to the task folder>:<line>"]}]}
Use an empty list when you find no defect.
