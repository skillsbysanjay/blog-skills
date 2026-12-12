# Media plans and downloads

The connected workflow accepts one of these plans:

| Kind | Required fields |
|---|---|
| `hero` | `revision_sha256`, exact `prompt`, proposed `alt`, and one of `gemini-3.1-flash-lite-image`, `gemini-nano-banana-2.1`, `gemini-nano-banana-3`. Optional `rights` records user-supplied usage terms and `reference_sha256` binds an edit to the exact uploaded image. |
| `audio` | `revision_sha256`, `mode` of `full`, `summary`, or `dialogue`, exact `transcript`, `model` of `flash38` or `flash-lite38`, and one provider voice. Dialogue uses an additional `second_voice` and labeled lines starting `Speaker1:` or `Speaker2:`. Use `audio_format` of `wav` or `mp3`. MP3 requires the server encoder. |

The preflight shows the approved provider call count. The audio estimate is based on the transcript and standard published rates. For an image, check the selected model's image and input pricing. Record any account-specific price or quota before obtaining approval. [Gemini API pricing](https://aistudio.google.com/docs/pricing)

The hero archive contains a 1200 × 630 JPEG and a media record with the provider credit, revision digest and asset checksum. Narration returns the chosen audio format, the exact approved transcript and the media record. Audio may need a listening review for pronunciation and intelligibility. Give the user both the audio and transcript for accessibility.

The service treats a repeated approval from the same user as the same attempt. If an earlier run failed and the user explicitly approves a new one, add a distinct `attempt_label` and run preparation again. A media result has the status `media_ready`. The independent editorial and technical delivery checks run separately.
