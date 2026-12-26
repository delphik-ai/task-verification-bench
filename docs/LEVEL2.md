# Level 2: Judge

Level 1 rewards a long list of findings. Somebody then has to tell the real ones from the false alarms. Level 2
measures that step: an agent gets one claim that a task is defective and decides whether it holds.

## At a glance

| | |
|---|---|
| Problem | One claim that a task is defective. 66 claims on 46 tasks: 47 defects, 19 non-defects |
| Source | Public issues, pull requests and review comments of Terminal-Bench 3 and 4 and Terminal-Bench Science |
| Answer key | The last word of the task's author on that claim, also where a model disagrees |
| Models used in making it | Claude Opus 5.6 copied the claims and the author's answers out of the discussions and wrote down the author's grounds in one or two sentences, each with the author's own words beside it |
| Chosen by model results | Yes. A claim is in the set when GPT-6.2 Sol or Claude Opus 5.6 disagreed with the author at least once. This lowers the scores of these two models, so the score of another model does not compare directly with theirs |
| Label judge | Claude Opus 5.6. It is also one of the two measured models. It is not told which agent wrote an answer. On the verdicts alone, which need no judge, the order is the same: 66.8% for Claude Opus 5.6 and 54.1% for GPT-6.2 Sol |
| Scorer | [`build/score_level2.py`](../build/score_level2.py) |

## Source

The public issues, pull requests and review comments of the 144 tasks of Terminal-Bench 3 and 4 and
Terminal-Bench Science, including the reviews before a task was released. People and AI reviews wrote the claims.

3,163 claims were collected. The last word of the task's author is `defect` on 1,560 of them and `not_defect` on 377; it leaves 37 open,
and on 1,189 the author has not said whether the claim holds. A model read the discussions for these counts. Level 2 scores 66 claims.
On the rest of the answered claims the models agreed with the author, the claim was not put to them, or it failed a check below.

## Label

The last word of the task's author on that very claim, `defect` or `not_defect`. The label is not changed when a
model or a reviewer disagrees with the author. When the author accepts a claim, the reason the claim gives is enough, also
where the author named another one. A claim is left out when

- the author never answered it, or the question stayed open;
- the author took the answer back;
- a run shows the opposite of what the author said;
- it only proposes a change and names no fault.

For `cumulative-layout-shift` (two claims) the word is that of the maintainer who brought the task into the benchmark, not of the
author named in it. Five of the deciding posts carry a sign that an AI wrote or drafted them: three say so and two come from a company's bot
account. They were posted as the author's word and count as such. Without these five claims the scores are 64.9% for Claude Opus 5.6 and
52.2% for GPT-6.2 Sol.

## Definition

The agent is given this one. The standard is the decision of the task's author, an expert in the field, after looking into
the claim: should the task be changed because of it? A claim is a `defect` when it is right and the task should be changed. Something in
the task does not do what it should: correct work can be refused; wrong, empty or gamed work can be paid; an honest solver can be led
wrong; the answer leaks; good work cannot be graded; a check does not check what it is there for; or two parts of the task contradict each
other. The fault may be small or rare, and it counts also when no grade changes because of it. A claim is `not_defect` when it is wrong or
the task is right as it is: it misreads the files, the behaviour is intended and fair, a competent person in the field would know or could
find out what is said to be missing, or what the claim warns of does not happen in this task.

## Selection

A claim is in the set when GPT-6.2 Sol or Claude Opus 5.6 gave a verdict other than the author's at least once: 31 claims came
in by Claude's misses alone, 5 by GPT's alone, 30 by both. Most of these misses came before the measured runs, with a narrower definition,
under which a fault that changes no grade was no defect, or without the discussion; for three claims it was a run of Claude Opus 5.6 with the discussion. The scores of the two models cannot be compared
with those of a model that had no part in the selection.

## What the agent sees

The task folder at the commit the claim was made about, the claim in one paragraph, and the
discussion as it read at that moment: everything said before the claim, then the comment that makes it. Later comments, later
edits, the author's answer and the later versions of the task are not shown. The agent container reaches only the
model providers.

## Scoring

An answer is a verdict and a reason; the agent also names the strongest point against its verdict, which is not marked.
The key lists the grounds that the author gave, and one that carries the decision is enough. The scorer compares the verdict with
the label. A label judge, which does not know which agent wrote the answer, then decides whether the reason states the fact or
argument that decided the claim for the author. An answer counts when both are right. For the measured runs the label judge was
Claude Opus 5.6. As a check, GPT-6 Sol marked 81 answers with a right verdict, those of GPT-6.2 Sol and those of an earlier run of
Claude Opus 5.6: 77 marks agree.

The score is the mean of two rates: the share of defects confirmed and the share of non-defects rejected. An agent that gives the
same verdict to every claim gets at most 50%. `balanced_accuracy_verdict_only` is the same mean over the verdicts alone.

## Measured runs

One run per claim. *Plain model review* reads the task, the claim and the discussion, and has a shell for
calculations and can look at pictures. In two tasks (`spatial-cell-annotation`, `ont-tn-qc`) the data lie only in the built
environment, so that it judges without them. Every model gets the same words and the same two tools ([`build/plain_review/`](../build/plain_review/)). Claude Opus 5.6 and GPT-6.2 Sol ran at medium
reasoning effort; GPT-6.2 Sol used a median of 222 reasoning tokens per claim. The 60 answers of Claude Opus 5.6 were given on 26 December 2026 on the
problems and with the runner that are published here. A session counts for a model only when that model wrote every message of it. A
provider safeguard hands the six claims on `betalactam-multimodal-transfer` to another model than Claude Opus 5.6, so its score is
over the other 60 claims. On the same 60 claims GPT-6.2 Sol scores 49.7%.

## Limits

When a claim says that a convention is missing, the label is the author's judgment of what a competent person in the
field knows, and authors differ in how strict they are. Some authors repaired a point without saying that a grade had come out wrong.
In some claims the discussion shown already holds an earlier word of the author on the same matter, as it does for a reviewer. Bots
wrote 24 of the 66 claims and 10 of the 19 that are no defects, so who wrote a claim says a little about its label: the rule "a bot's claim is no
defect, a person's claim is one" gets 61.4% on the verdicts alone, and nothing under the score, which asks for the reason. Given only the claim and the discussion,
without the task's files, Claude Opus 5.6 scores 54.8% (32 of 41 defects confirmed, 6 of 19 non-defects rejected; one run, same words and same
label judge), against 64.1% with the files. The set is small,
and it was chosen for being hard.
