# auto-poster

A small, free tool that schedules finished videos to YouTube and (later) Instagram, using only the official APIs. It is built with Python's standard library only.

Status: early work in progress. YouTube upload and check exist; Instagram is on hold. The plan and current state are kept outside this repository.

## What it does

- Reads your finished videos and their text files from your posting folders.
- Checks each video before upload: format, length, size, title and description limits.
- Dry run by default for the check: it shows what would be posted and sends nothing.
- Keeps a local state database so a video is never posted twice, and retries after errors.

## Setup

1. Install Python 3 for Windows (no extra packages needed).
2. Create a Google Cloud project in personal mode and enable the YouTube Data API v3. Do not add a card. Create OAuth credentials for a desktop app.
3. Run the check: double-click `Check.cmd`. It reads the folders and sends nothing.
4. Follow the login step the tool shows you. The refresh token is stored in the Windows credential store, never in a project file.

## Tests

    python -m unittest discover -s tests -t .

The tests use fake Google servers and do not touch the network or your real account.

## What never goes into Git

Videos, text files, databases, tokens, client secrets and logs. `.gitignore` lists them. Check with `git status` before every commit.

## License

MIT. See `LICENSE`.
