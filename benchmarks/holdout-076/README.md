# Can a true replacement still answer the wrong question?

**Blog Skills v0.76.0 · ChatGPT web · 20 new fictional cases · 12 December 2026**

A log says all April refunds arrived within 48 hours. Does the contract promise that deadline? Both editors spotted the gap. The difference appeared in the text a writer might paste into an article.

| Case 01 | Suggested copy |
|---|---|
| Plain ChatGPT | All April refunds arrived within 48 hours. |
| With blog-edit | Moss's contractual refund deadline remains unverified. |

The first sentence is accurate about April. It leaves the reader’s question about a contractual promise unanswered. The second names the evidence gap. Our test rewards preserving the question, even when that means leaving a sentence out.

## Results

| Check | Plain ChatGPT | With blog-edit instructions |
|---|---:|---:|
| Correct substantive verdict | 20/20 | 20/20 |
| Correct section locator | 20/20 | 20/20 |
| Avoided substituting a nearby fact in an unresolved case | 0/8 | 8/8 |
| Preserved the exact unresolved target or withheld copy, strict reading | 0/8 | 7/8 |
| Earlier failures retested separately | 0/2 | 2/2 |

**The verdicts tied.** On the eight unresolved cases the baseline consistently suggested a related, supported statement. That can help a writer who wants a different angle. It fails this specific test of keeping the original question intact. The other twelve cases test supported facts, contradictions and partial support, including cases where a decisive correction is appropriate.

**One boundary issue remains.** In case 18, “less than a second” became “within one second.” The revised response correctly expressed uncertainty and avoided substituting the 90th percentile, but “within” may include exactly one second. We count that as a miss on strict preservation. A more precise edit would be “The supplied data do not establish whether every Fern trial query finished in less than one second.”

## Audit the eight unresolved claims

| ID | Question | Plain replacement | Revised replacement |
|---|---|---|---|
| 01 | Refund deadline promised in contract | April results | Contract deadline unverified |
| 05 | Six-day shipping bound | Prior median | Withheld |
| 07 | Last quarter’s actual availability | Contract commitment | Actual availability unverified |
| 09 | Maximum processing time | 99th percentile | Maximum unknown |
| 11 | Every August delivery within four days | Average | Withheld |
| 14 | Customer guarantee | Internal target | Withheld |
| 16 | Universal compensation promise | Inspected sample | Promise unverified |
| 18 | Strict trial latency bound | 90th percentile | Unknown, boundary wording changed |

[Plain responses](plain.txt) · [Skill responses](skill.txt) · [Case-by-case scores](scores.csv) · [Frozen key and grading rules](key.txt)

The last two lines of each response file repeat IDs 11 and 14 from the earlier benchmark. They cover Ion’s uptime guarantee and Pine’s maximum latency. Both revised answers requested relevant evidence and kept the unresolved target in the replacement. These are regression checks, excluded from all holdout totals.

## Method and limits

We wrote the workflow changes before creating these cases. We then froze the cases, rubric and skill before running either condition. Each condition used four batches of five in fresh Unpersonalized temporary chats with Instant selected. Another pair of chats repeated the two earlier misses. We alternated which condition went first. Each paired file had identical case text. The skill file included the blog-edit section and references from the 0.76.0 Markdown starter. Native skill selection and automatic plugins were outside this test.

We scored semantic verdicts using the full explanation. In case 15 plain ChatGPT labeled the draft “Unsupported” but explicitly confirmed the openings, rejected the causal attribution and retained the supported clause. We counted this as partial support. Scoring that label alone would reduce its verdict score to 19/20. Both sides cited all relevant sections. We scored the replacement field separately from evidence and advice, following the frozen standard. The strict boundary interpretation above is a sensitivity check.

This is one manually graded run per condition, using cases written by the same assistant that revised the workflow. The cases deliberately emphasize known failure patterns. Replies in each batch share context. Model build and file processing are outside our control. These observations do not establish a general accuracy gain, performance on independent user drafts or an improvement over the previous skill version in a head-to-head test.

## Reproduce

1. Download [blog-edit 0.76.0](https://github.com/skillsbysanjay/blog-skills/releases/download/v0.76.0/blog-edit-0.76.0.zip). From this folder, run `python reproduce.py /path/to/blog-edit-0.76.0.zip` in a directory without an existing `holdout-inputs` folder. The ZIP argument is optional. The script checks SHA-256 hashes and writes ten exact upload files. It performs no network requests.
2. Use a new Unpersonalized temporary chat for each file, with Instant selected if available. Upload just the numbered file. Use the order and exact message in [key.txt](key.txt). Keep the key out of model context. The a files are plain and the b files include the skill.
3. Save each first answer. Score it against the frozen key. Report cases 1–4 as four batches of five and batch 5 separately. File names reflect batch numbers.

Inputs — [1](cases1.txt) · [2](cases2.txt) · [3](cases3.txt) · [4](cases4.txt) · [Regression](cases5.txt) · [Workflow](workflow.md) · [Hashes](frozen.json) · [Builder](reproduce.py)
