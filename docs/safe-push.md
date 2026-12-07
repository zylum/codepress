---
layout: default
title: Safe push
---

{% include nav.html %}

# Safe push

> **Optional layer.** For git repositories. `codepress hook install` switches it on.

`codepress hook install` adds a **pre-push leak check** next to the pre-commit hook. Before git sends anything, it
reads every outgoing commit and asks the remote, without credentials, whether anyone can read it.

It exists because of a real incident. A finished branch went to a public repository with a personal email on every
commit and internal details of a private system in its notes. Every test and gate was green, because none of them
looked at what was being pushed or who could read it.

## What it checks

Every commit the remote does not already have, not just the final files. A secret added in one commit and deleted in
the next is still in the history, and still published.

| Looks for | Where |
|---|---|
| Secrets: private keys, API keys, access tokens, cloud keys, signed tokens, passwords in URLs | Added lines, file names, commit messages, tag messages |
| Author, committer and tagger emails that are not on your approved list | Commit and tag metadata |
| Your private terms: employer, clients, internal system names | Added lines, file names, commit messages, tag messages |

What the remote already holds is read from the remote at push time, not from local tracking branches, which can be
out of date.

## Who can read it

| Remote | Secrets | Emails and terms |
|---|---|---|
| Public | refused | refused |
| Unknown (no answer, or not recognised) | refused | refused: unknown counts as public |
| Private | refused | warning |
| Local path | refused | warning |

The visibility probe uses none of your credentials or git configuration. It judges both the URL git hands the hook
and the remote's configured URLs, because an `insteadOf` rewrite can make a public remote look local.

## Your private settings

They describe you, so they live outside every repository, one entry per line (`#` starts a comment):

```
~/.config/codepress/allowed-emails.txt    emails that may appear on commits you push
~/.config/codepress/private-terms.txt     words that must not reach a public remote
~/.config/codepress/allowed-findings.txt  finding ids a human has approved
```

`CODEPRESS_PRIVATE_DIR` points elsewhere. Without `allowed-emails.txt`, every email counts as unapproved.

## When it refuses

The output names the commit, the kind of finding and the file, plus an id. It never prints the secret, email or term.

- Fix the commits, for example with an interactive rebase, and push again.
- Or, if the finding is fine to publish, add its id to `allowed-findings.txt`. That is a human decision.
- A secret that was ever pushed anywhere must be rotated. Removing it from history is not enough.

If the check cannot run, the push is refused too. `codepress leak-check [--remote NAME|URL] [RANGE]` runs it by hand.

## Limits

- It finds known patterns. It cannot tell that a paragraph describes a weakness in a private system, so notes from
  inspecting private systems belong outside the repository.
- `git push --no-verify` skips every hook, this one included.
- It cannot recall anything already pushed. Making a repository private stops new readers, not existing copies.
