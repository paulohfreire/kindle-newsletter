# Kindle journal

Every morning this picks the best new posts from AI engineering blogs, lays
them out as one EPUB with full text, illustrations and charts, and emails it to
a Kindle. It runs on GitHub Actions, so no computer has to stay on.

## Setup

1. **Create a Gmail app password.** Turn on 2-Step Verification for the Google
   account, then create a password at <https://myaccount.google.com/apppasswords>.
2. **Let that Gmail address send to the Kindle.** On Amazon, open Manage Your
   Content and Devices, then Preferences, then Personal Document Settings. Add
   the Gmail address to the Approved Personal Document E-mail List.
3. **Add repository secrets** under Settings, Secrets and variables, Actions:

   | Secret | Value |
   | --- | --- |
   | `GMAIL_ADDRESS` | The Gmail address that sends the journal |
   | `GMAIL_APP_PASSWORD` | The app password from step 1 |
   | `KINDLE_EMAIL` | The Kindle's Send to Kindle address |
   | `ANTHROPIC_API_KEY` | Optional. Lets Claude pick the best articles. Without it the newest from each blog are used |

4. **Send the first issue.** Open Actions, choose Daily journal, then Run workflow.

After that it runs daily from 05:17 Brasília time. GitHub can start scheduled
runs late or skip them, so there are backup times until 10:19. Only one issue
is sent a day.

## Starting it from Google

GitHub's own schedule can skip days. A free Google Apps Script can start the
journal instead, with GitHub's schedule as a backup.

1. Create a [fine-grained token](https://github.com/settings/personal-access-tokens/new)
   with access to only this repository and one permission, Actions: Read and write.
2. Create a project at <https://script.google.com> and paste in
   `google/start-journal.js`.
3. Under Project Settings, add a script property named `GITHUB_TOKEN` holding
   the token.
4. In the editor, run `setup` once and approve the access it asks for.

Google emails you if the script fails, for example when the token expires.

## Changing it

- `sources.yml` holds the blogs, the number of articles and what you like to read.
- The `cron` lines in `.github/workflows/daily.yml` set the times, in UTC.
- `data/library.json` remembers the posts found and which were sent, so nothing
  is sent twice. The workflow updates it.

The finished journal is never committed or uploaded, since it contains other
people's articles. It is for personal reading only.

## Running it locally

Needs Python 3.13 and Google Chrome.

```sh
pip install -r requirements-dev.txt
python -m journal --dry-run   # writes the EPUB to out/ without sending
python -m pytest
```
