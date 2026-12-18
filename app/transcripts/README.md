# Reviewed transcripts

Handwriting defeats Tesseract (it read the odometer `1,62,400` as `1,627,400`). Each file here is a transcript of one
data-room file, named by the first 16 hex digits of the file's SHA-256, so it applies to that exact file and to nothing
else. A changed file gets no transcript and falls back to the vision model, then to Tesseract.

Conventions: `~~text~~` is struck through; `[initialled: XX]` marks an initialled correction; `[illegible]` is never guessed.

| Hash | File | Made by | Checked by |
|---|---|---|---|
| see file name | 17_Surveyor_Field_Notes/SV-26-0002811_field_note.jpg | Claude (vision), during the build | team: TODO initials |
| see file name | 10_Circulars/Circular_LS-CL-2026-33_scanned.pdf (Tesseract reads ₹75,000 as "275 000" through the speckle, even after de-noising) | Claude (vision), during the build | team: TODO initials |
| add one | 19_Helpline_Recordings/helpline_recording_0412.wav | run `python app/ingest.py` with GROQ_API_KEY set, then copy the text here | team |
