# Lecture Margin · 강의 여백

Source-grounded notes and practice materials for Korean university lectures.

Lecture Margin connects lecture transcripts to the original slides, places annotations beside the relevant text or figure, and keeps the supporting quotation available for review. Students can return to the source page instead of relying on a detached summary.

**한국어:** 강의자료 원본 위에 필기하고, 강의 스크립트의 근거를 확인하며, 요약·연습문제로 이어서 공부하는 개인 학습 앱입니다.

## Learning workflow

1. Create a course and upload lecture materials and transcripts.
2. Select files, chapters, and pages, then request annotations.
3. Inspect the original page, highlights, margin notes, and supporting quotations.
4. Review items marked **검토 필요** rather than treating them as confirmed notes.
5. Generate summaries or exercises and export an annotated PDF.

The application also contains exam-material analysis and question-scope handling. Generated questions expose answers, explanations, and source pages. AI-generated supplementary explanations are distinguished from lecture-supported notes.

## Core engineering

| Problem | Implementation |
| --- | --- |
| Matching a transcript to slides | Context-based alignment using slide content and transcript segments, with cached batch results |
| Placing notes on the original | Text-line IDs, exact quotations, occurrence indices, and local coordinate calculation; visual regions use image coordinates |
| Checking evidence | Local quotation/position checks plus model-based revision and semantic review |
| Handling uncertainty | Unsupported citations or uncertain positions remain review items; invalid highlights are hidden |
| Recovering interrupted work | SQLite checkpoints, reusable completed stages, and request-state records |
| Preserving the source | PDF export keeps original page content and order, with additional space for notes |

Alignment may inspect the full slide outline and surrounding transcript even when annotations are requested for a narrower page range. Visual processing is selective and respects explicit exclusions. Model review can still make mistakes.

## Application boundaries

Lecture Margin is now a standalone classroom service at **http://127.0.0.1:8766**.

[Roost](https://github.com/songjinhu3-star/roost-public) is the separate personal agent workspace on port 8765. It can call classroom operations through a local authenticated bridge. Lecture Margin can also be used through its own interface.

The projects share development history, but this repository's main application no longer serves Roost's general workspace API. See [the service-boundary test](tests/test_service_split.py), [classroom operations](app/classroom_service.py), and [the bridge](app/classroom_bridge.py).

## Run from source

A Windows source setup is shown below. Use Python 3.11 or later, an installed Pi runtime, and a provider account authenticated on the server PC. The current inference subprocess implementation uses Windows-specific process flags.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe run.py
```

Open **http://127.0.0.1:8766** and keep the server process running. Closing the browser does not stop server-side work.

Configure `ROOST_PI_NODE` and `ROOST_PI_CLI` with the local Node executable and Pi CLI entry point when the development defaults do not match your PC. The names are shared with Roost. Authenticate the selected provider through Pi, then choose the classroom models in the application's settings. Notes, summaries, and exercises can use task-specific selections.

The current generation path uses Pi. Older API configuration and historical job records are not instructions to restore the former API-based setup.

### Document prerequisites

- PDF is the simplest input format. PPT/PPTX conversion requires PowerPoint on Windows or LibreOffice; `SOFFICE_PATH` can select LibreOffice.
- Korean PDF output requires a suitable Korean TTF font. Windows Malgun Gothic is supported; `KOREAN_FONT` can specify a font.
- Image-only transcript PDFs require OCR text. Visual understanding of scanned lecture slides is not a guarantee of exact OCR or coordinates.

The [deployment notes](deploy/README.md) contain historical cloud/API and login instructions; those sections predate the current Pi path and should not be treated as a verified current Linux deployment recipe. Review the current runtime before using them. [Windows desktop sources](desktop-windows/) describe the desktop variant. The default source server binds to loopback and is intended for a single user.

## Request state, cancellation, and recovery

Completed stages and valid cached responses are reused when a job resumes. A request whose completion is unknown after transmission is recorded and blocked from automatic retry until the user resolves it.

Cancelling a job prevents subsequent stages from being sent and preserves completed work. It does not guarantee cancellation of a provider request already in flight. Explicitly resume cancelled work when appropriate.

Request records contain the model, stage, transmission state, attempts, and token counts when Pi supplies them. They are not a provider billing statement. Older unfinished jobs can move to a selected Pi model only when their request state permits it.

## Files and deletion

For a source checkout, the default data directory contains:

- `data/files/`: uploaded originals and converted files.
- `data/notes.sqlite3`: source extraction, annotations, evidence, jobs, and request records.
- `data/exports/`: generated PDFs.

`NOTES_DATA_DIR` can override the data location; packaged Windows builds use a separate user-data directory. Back up the complete data directory together.

Deletion is explicit and has different meanings:

| Action | Result |
| --- | --- |
| Delete a lecture material | Removes that original, extraction, previews, dependent notes/results, and associated export caches; other selected files retain their results |
| Delete a transcript | Removes the source and dependent retrieval/cache data; saved quotations and results remain historical, are marked as having a deleted source, and are excluded from new derived work |
| Delete a saved job | Removes that job's results and internal PDFs while preserving originals, other jobs, and request history |
| Delete a course | Hides the course from the list while retaining its stored material and history |

Active work is cancelled and settled before associated deletion. Failed cleanup is shown with a retry option. Downloaded copies and external backups are not removed by these actions. A job whose source files were deleted cannot simply be resumed.

## Code map

- [Original annotations](app/original_notes.py): source-page annotation and revision.
- [Quality checks](app/quality.py): annotation validation.
- [Model gateway](app/providers.py) and [Pi adapter](app/desk_pi.py): structured generation and request handling.
- [Scoped source tools](app/classroom_agent.py): access to pages selected for a job.
- [Exam scope](app/exam_scope.py): requested question ranges and saved-result reconciliation.
- [Tests](tests/): classroom tools, source catalogs, request recovery, UI behavior, and service separation.

## Verification and limitations

```powershell
.\.venv\Scripts\python.exe -m pytest tests
```

Model-facing tests use simulated responses where appropriate. They do not prove factual correctness on arbitrary lectures or successful live provider authentication.

Retrieval can miss relevant passages, especially in large courses or where terminology differs. Ambiguous chapter labels may need manual correction. Visual placement and semantic review remain fallible. Exported page margins may be larger than the originals to fit notes. The application does not provide multi-user account isolation.

The retired “B study materials” workflow is not part of the current interface; existing historical records are retained. Repository contents do not include a user's course uploads, generated study results, credentials, or a complete live data backup.

## Publication preparation

This repository is a sanitized source snapshot with fresh history. See [SETUP_NOTES.md](SETUP_NOTES.md) for local runtime configuration and optional components, [third-party notices](THIRD_PARTY_NOTICES.md), and [license status](LICENSE_STATUS.md). User data, credentials, and machine-specific deployment configuration are not included.
