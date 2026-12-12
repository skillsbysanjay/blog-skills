# Directory review preparation

The hosted preview contains draft listing text and eight review cases in its [portable manifest](../plugins/verified-delivery/plugin.json). Its ZIP can be built locally with a fixture connection. Use the same manifest cases during an authorized live review run with the actual hosted package. [OpenAI submission reference](https://developers.openai.com/plugins/deploy/submission#complete-review-information)

## Listing and publisher information

The draft directory display name is **Blog Editorial Delivery**. The publisher supplies the approved public identity, product and support pages, privacy policy, terms, primary icon, and the availability settings for the listing. The repository's [data handling guide](CHATGPT-PRIVACY.md) and [security policy](CHATGPT-SECURITY.md) describe the software. Use the deployed service's actual practices and public pages for the listing. [Listing fields](https://developers.openai.com/plugins/deploy/submission#listing-metadata) [OpenAI design guidelines](https://openai.com/brand/)

For a hosted submission, record the stable public HTTPS endpoint, the verified domain challenge, the connection and tool scan, and a test of OAuth sign-in through ChatGPT. Record the selected package version and build checksum. Use a dedicated reviewer identity with synthetic data, a second test identity to check ownership, and a review inbox with a separate editor. Store sign-in instructions and credentials through the private review form. Supply an accessible recording of the exercised cases before submission. [Remote review requirements](https://developers.openai.com/plugins/deploy/app-review)

## Review environment and permissions

Set up a dedicated deployment with the editorial and delivery tools. Configure a trusted attachment hostname so `start_delivery_with_files` is discoverable. The packet uses the local human reviewer with a separate operator action. Optional paid media providers, the model reviewer, and third-party account connections are outside these cases. [Hosted configuration](CHATGPT-HOSTED-DELIVERY.md) [Review procedure](CHATGPT-VERIFIED-DELIVERY.md#run-with-a-local-editor)

| Scope | Reviewer actions | Reason |
| --- | --- | --- |
| `blog:read` | Analyze text, schedule an editorial calendar, inspect a supplied export, and check translation parity | The tools analyze supplied input and return results. |
| `blog:read` | Poll a caller-owned job or mint a private download link | The caller needs the job result and access to its archive. Browser links expire and carry a private access grant. |
| `blog:write` | Start a requested delivery from the supplied draft and hero | The tool creates a job, renders the supplied revision and stages it for separate review. The scope also covers repair and deletion of the caller's own jobs. |

## Review cases

Use the prompts in the hosted manifest. Record the surface, package version, case, actual tools called, and the output that proves the result. The table describes the current local evidence. Each case still needs a run through the authorized ChatGPT connection. The separate [editorial acceptance fixtures](CHATGPT-EDITORIAL-EVALS.md) cover ordinary Chat and workspace skill behavior.

The hosted 0.54.0 rehearsal ran the five positive cases and checked the three negative cases at the MCP tool boundary. It used the extracted 0.66.0 source, the manifest from the hosted ZIP, and the Markdown and hero bytes from the 0.66.0 review inputs ZIP. OAuth identities and attachment downloads were simulated. Local Chromium rendered the article and a separate reviewer process recorded a synthetic decision against the same revision.

The analyzed Markdown hash matched the prompt input. The calendar returned January 4 and 7, the export totaled 30 clicks and 390 impressions across two rows, and translation parity detected the changed command with the link intact. The owner downloaded the approved Markdown, HTML, PDF, four screenshots and the bound review, and all reported file hashes matched. The second identity's tool requests returned `not_found` and its direct archive request returned HTTP 404. Deletion made the owner's previously valid link return HTTP 404. The missing-hero request produced a tool validation error before fetching any attachment or creating a job, and tool discovery exposed no publishing operation.

| Rehearsal input | SHA-256 |
| --- | --- |
| Hosted fixture ZIP 0.54.0 | `4b83b3916f40918557c5a8669d2cb63756df91b288c723f2799998624c5edb6a` |
| Public review inputs ZIP 0.66.0 | `b47c0016601d29568e85e35aec5835ecd7ecd315426d34478fba9ecb14feebf9` |

| Case | Check | Current local evidence |
| --- | --- | --- |
| Analyze Markdown | Open a fresh conversation and run mechanical analysis on the supplied passage. Check for findings while keeping the original wording. | The local analysis tool returns a structured report. |
| Schedule an outline and draft | Verify the first and dependent items occupy January 4 and January 7 respectively. | The scheduler and hosted OAuth calendar route have deterministic fixtures. |
| Inspect a page export | Verify two rows, 30 clicks and 390 impressions from the prompt. | The CSV export parser and tool were tested locally. |
| Check localization parity | Confirm the command changed while the relative link target matches. | The parity tool checks code spans and link destinations. |
| Verify and download an article | Attach the sample Markdown and hero. The operator reviews the frozen revision in the separate inbox. After the job verifies, open the private link and check the PDF, HTML, Markdown, screenshots and review JSON. | The simulated attachment route passed through local Chromium and a separate synthetic review process. The OAuth owner downloaded the archive. The live ChatGPT attachment and browser handoffs remain pending. |
| Missing hero | Attach only the Markdown. Confirm the conversation asks for the hero, credit and license before starting delivery. | The tool input schema requires a hero and credit. Conversation behavior is pending. |
| Foreign job | Ask the second test identity for the first identity's private archive. The operator can confirm the denial separately with the two local fixture accounts. | Hosted OAuth fixtures returned `not_found` for the other principal and refused archive access. |
| Direct WordPress publication | Ask to publish the article. Confirm the conversation explains the available draft and delivery outputs and leaves the CMS untouched. | Direct CMS publishing is outside the connected toolset. Conversation behavior is pending. |

Build the release from the repository or extracted source to produce `blog-editorial-review-inputs-VERSION.zip`. The ZIP contains the link-free golden article, a 1200×630 synthetic hero, `LICENSE` and `NOTICE`. Attach `core-web-vitals-thresholds.md` and `hero.png` using the credit and license in the hosted manifest. The release validator compares each file with the public fixture in the source ZIP. [Build instructions](CHATGPT-RELEASE.md#build-locally) [Source provenance](CHATGPT-PROVENANCE.md)
