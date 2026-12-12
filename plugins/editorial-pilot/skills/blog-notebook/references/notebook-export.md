# Notebook source handoff

Export a note or report through the notebook interface if that feature is available. Bring the text and relevant citations to ChatGPT. If the export drops passage-level citations, supply their locators or copy the underlying excerpts. For private sources, use titles and document IDs you have permission to share. [Gemini Notebook notes and export](https://support.google.com/gemininotebook/answer/16262519)

The optional checker accepts `title`, optional ISO date `exported_on`, and two lists:

- `sources` contains `id`, `title`, a stable `url` or `document_id`, the `document_revision` when supplied, and an optional ISO publication date.
- `findings` contains `id`, the notebook's `statement`, and `citations` with a `source_id` and optional `locator` or `excerpt`.

A traceable citation identifies the source. An available passage makes it easier to verify the finding. The checker reports lineage from the supplied material without opening sources or deciding whether they support the statement.

## Find passages for a question

Pass the structured export and the question to `find_notebook_evidence`. If the operator enabled attachments, pass one UTF-8 JSON file up to 512 KiB as `export_file` to `find_notebook_evidence_file` with the same question. Use `limit` to return up to 20 passages at a time. Keep the total inline excerpt text below 1 MiB.

The lookup gives priority to exact phrases and overlaps between the question's words and supplied excerpts. It returns the original excerpt, source identity, revision when supplied, locator, and finding IDs. Generated notebook statements can help locate the original export record. They are excluded from the evidence search. An empty result describes this export and may indicate that different wording or additional sources are needed. Live notebook retrieval depends on the provider's supported capabilities. [Gemini Notebook API roadmap](https://developers.google.com/notebook/docs/roadmap)

## Acceptance sample

Supply one statement with a public source and a section locator, one with an internal document ID but no passage, and one with a citation ID missing from the source list. The packet preserves supplied source details and treats the missing ID as an evidence gap.
