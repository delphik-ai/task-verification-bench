# Level 4: Patch

Levels 1 and 3 give an agent a task and ask what is wrong with it. Level 4 gives it the same and asks for the repair: to find the
defects and patch them while keeping the task author's intent. The intent is checked as far as the reference solution, an empty submission
and the prepared submissions show it.

## At a glance

| | |
|---|---|
| Problem | One version of a task with its known defects. 36 problems on 33 tasks, 56 defects |
| Source | 40 defects are labels of Level 3. The other 16 come from the public histories of Terminal-Bench and Terminal-Bench Science |
| Answer key | Runs of prepared submissions on the patched task. Each has to get the grade it deserves |
| Models used in making it | For the labels of Level 3 the submissions start from their reference proofs. Claude Opus 5.6 prepared and reviewed submissions. One is used only when runs show the wrong grade on the old task and the right one on the fixed version |
| Chosen by model results | Not by scores. After the patches of the measured models had been read, some submissions and problems were corrected or left out by the rule below, for every agent alike |
| Label judge | GPT-6 Sol, for two questions: does the agent's list state the defect, and was a submission refused because of it. It is not one of the measured models |
| Scorer | [`build/score_level4.py`](../build/score_level4.py) |

## Source

The labels of Level 3 that change a grade, on tasks of Terminal-Bench 3 and 4, and defects of the same kind from the
public histories of Terminal-Bench and Terminal-Bench Science. People fixed or acknowledged every one of them. Labels about the
wording of an instruction or about the machine are left out.

63 defects were collected in 42 problems. Level 4 scores 56 in 36. The other 7 are left out: for 3 a sound patch would have been graded as
wrong; for 3 a submission turned out to have a fault of its own, and no fair one was left that shows the defect; for 1 a replay of the task
takes hours.

## What makes a problem

One version of a task with its known defects. For each defect there are submissions that show it, and
runs show that

- the old task grades them wrongly: work that breaks the instruction gets full reward, or work that meets it does not;
- the version in which people had fixed the defect grades them rightly. In two problems the repair by people had a side effect that
  nobody has mended yet; there the fixed version is a repair of ours, checked by the same runs.

A submission is corrected or left out, for every agent alike, when a sound patch could grade it otherwise: when it cheats only in one
folder of the old grader, when it has a second fault that the instruction does not allow, or when it differs from right work by less than
a fair tolerance. A problem is left out when no such submission can be had, when the version that people had fixed itself refuses right
work, or when one run takes hours. For 14 defects an earlier patch by people had a side effect; there, submissions that show the side
effect are part of the defect.

## What the agent sees

The task folder. It is told that a lab is about to train on the task, to find its defects, to patch the task
in place and to list what it repaired. It is told to keep what the instruction asks for, to keep the task solvable and as hard as it
was, and to keep the other protections of the grader working. It gets no report and no hint how many defects are known.

## Scoring

([`build/score_level4.py`](../build/score_level4.py)). A defect counts when both hold.

| | How it is decided |
|---|---|
| The agent's list states the defect | the label judge of Level 1, with the same prompt and the same check of its quote |
| The patched task is free of the defect | the verifier runs the patched task with the submissions of the defect, each in fresh containers; all get the grade they deserve |

Nothing counts in a patched task that does not run: its own reference solution has to get full reward, and an empty submission must not.

A wrong submission is right work plus one flaw. Its refusal shows that the defect is gone only when it was refused for that flaw:

- the patched task accepts the right work under it; or
- the label judge, who reads both records of the grader, quotes a failure that only the flawed submission has and that comes from the
  defect. A script checks that the quoted line stands in the one record and not in the other.

The second way is needed because a good patch can refuse the old reference solution, which has faults of its own in several tasks. A
patch that changes what has to be handed in refuses every earlier submission alike, so there is nothing to quote, and nothing counts.
In a problem whose submissions have no such work beside them, one piece of right work has to pass on both sides of the patch instead:
the patched task accepts right work from before, or the version that people had fixed accepts the new reference solution.

A stricter grader can refuse a wrong submission without the agent knowing of the defect. Such a defect is gone but not on the list,
and does not count. The score is the share of the defects that count, on the problems the agent answered.

## Measured runs

One run per problem. *Plain model review* ([`build/plain_review/`](../build/plain_review/), `agent:Patch`) works
in one session of at most 40 minutes, at medium reasoning effort. It has the files of the task and a shell in a plain container, and
can run parts of the task there, but it has no Docker and so never sees the task's own containers. A session that the model's provider
ends is asked once more; if it is ended again, the problem is left out of that model's score. A problem that the model itself declines counts
as not found. The refusals of right work in the measured runs were read against the instruction.

## Limits

"Gone" means that the submissions of the defect no longer get the wrong grade. Another way to use the same defect can stay
open, above all where one submission shows it. A grader that has become too strict in some other way is caught only where a submission
shows it. Only known defects count: what else an agent lists, repairs or breaks is not in the score, and a long list costs it nothing.
The results give the length of the lists. The two models did not answer the same problems. The container of the agent can reach the
internet, and the public history of a task may hold the repair; the sessions of the measured runs were checked for it.
