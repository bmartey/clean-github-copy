# Security

## Report a problem

Please do not open a public issue for a security problem. Go to the **Security and quality** tab of this repository and choose **Report a vulnerability**. Only the maintainer can see it.

Say what you did, what happened and which version or commit you used. Do not include your own settings, private words, project names or secrets.

This is a small project looked after in spare time, so a reply may take a few days. Fixes go into the newest version only.

## What counts

- A private word, pattern or secret that the checks should catch reaching the clean folder, a commit or an upload
- A value printed in the output when only the place and kind should be shown
- A repository created public, or an upload to a repository that is not private (or, on Gitea, open without sign-in)
- Changing or deleting files in the person's own project, or outside the tool's folder

A private detail that is not on your private-words list and matches no pattern is not a security problem by itself. Open a normal issue if you think a pattern should catch it.

## How to report

Use private vulnerability reporting: https://github.com/bmartey/clean-github-copy/security/advisories/new

## What happens next

- You get a reply within 7 days.
- A confirmed vulnerability is fixed in a new release, normally within 30 days, and published as a security advisory that credits you unless you would rather not be named.
- Please keep it private until the fix is released (coordinated disclosure).

## Supported versions

Only the latest release gets security fixes.
