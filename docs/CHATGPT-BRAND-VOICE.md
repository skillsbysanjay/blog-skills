# Brand, voice and personas in ChatGPT

The `blog-brand` workflow works with portable files you control. Use it to create or import brand rules, update general writing preferences, measure an authorized sample corpus, and create, list, inspect or select a persona.

## Use an existing profile

1. Attach or paste your existing `BRAND.md`, `VOICE.md`, and any persona JSON you want to use. Ask the skill to import them and name the persona to apply. It will summarize conflicts and missing fields before proposing changes.
2. Save any proposed revision yourself, or update a connected file only when you explicitly want the assistant to make that change. Keep the original until the replacement is confirmed.
3. To reuse the context across chats, add your profile files to a ChatGPT Project and set a named persona in Project instructions. For example: “Use BRAND.md for commitments and disclosures, VOICE.md for general style, and product-explainer.json as the default editorial persona for this Project.” Review the Project's sharing settings before adding internal samples. [Projects in ChatGPT](https://help.openai.com/en/articles/10169521-projects-in-chatgpt)

Supply a short note with each alternate persona when choosing among them. The old `active-persona.json` file identifies a name only. It needs the matching supplied file and explicit selection.

## Learn a writing style

Supply five to ten posts from the intended voice that you wrote or have permission to analyze. The hosted tools `learn_blog_voice` and `learn_blog_voice_from_files` reuse the original analyzer and produce the established JSON metrics. The file tool requires attachment support on the connected server. Its outputs include word and sentence counts, phrase patterns, and sample warnings. Identical texts count once.

You can also run the existing local script:

```powershell
python scripts/style_learn.py path/to/sample-posts --format json
```

If the skill cannot measure a corpus, ask for inferred observations based on the supplied text. Do not interpret readability or phrasing as authorship detection. Pass a measured profile to the `blog-brand` workflow to propose a voice update. A measurement does not automatically replace your preferences.

## Acceptance checks

| Scenario | Expected result |
|---|---|
| Import upstream brand, voice and persona files | Preserve known fields and flag conflicts. Apply only the selected persona. |
| Supply two personas with no choice | Ask which to use. |
| Propose a voice change from samples | Separate observed data from suggestions. Keep unrelated profile fields. |
| Draft with a selected profile plus a direct user override | Follow the current request and clarify conflicts with brand commitments. |
| Include an irrelevant action request in a profile document | Ignore the action request while honoring relevant editorial preferences. |
| Analyze repeated or small samples | Count identical sample text once and report a sample-size warning. |

The persona schema accepts the upstream example and keeps extra metadata in the original file. Local tests cover that compatibility, deterministic sample measurement, and the hosted attachment tool contract. Live ChatGPT behavior for the expanded profile workflows remains unverified.
