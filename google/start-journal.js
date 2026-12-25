// Starts the Kindle journal every morning from Google Apps Script.
// Setup steps are in the README. The GitHub token goes in Script Properties
// under the name GITHUB_TOKEN, never in this file.

const REPOSITORY = 'paulohfreire/kindle-newsletter';
const BRANCH = 'claude/admiring-brahmagupta-s892kv';

// Run this once. It sets the daily time and starts today's issue.
function setup() {
  startJournal();
  ScriptApp.getProjectTriggers()
    .filter(trigger => trigger.getHandlerFunction() === 'startJournal')
    .forEach(trigger => ScriptApp.deleteTrigger(trigger));
  ScriptApp.newTrigger('startJournal')
    .timeBased().everyDays(1).atHour(5).nearMinute(30)
    .inTimezone('America/Sao_Paulo').create();
  console.log('Done. The journal will start every day at about 5:30.');
}

function startJournal() {
  const token = PropertiesService.getScriptProperties().getProperty('GITHUB_TOKEN');
  if (!token) throw new Error('Add GITHUB_TOKEN under Project Settings, Script Properties.');
  const response = UrlFetchApp.fetch(
    `https://api.github.com/repos/${REPOSITORY}/actions/workflows/daily.yml/dispatches`, {
      method: 'post',
      contentType: 'application/json',
      headers: { Authorization: `Bearer ${token.trim()}`, Accept: 'application/vnd.github+json' },
      payload: JSON.stringify({ ref: BRANCH, inputs: { once_a_day: 'true' } }),
      muteHttpExceptions: true,
    });
  const code = response.getResponseCode();
  // An error here makes Google email you that the script failed.
  if (code >= 300) throw new Error(`GitHub refused (${code}): ${response.getContentText()}`);
  console.log('GitHub accepted the request.');
}
