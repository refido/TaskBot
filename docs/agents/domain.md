# Domain docs

TaskBot uses a single domain context. Its glossary and decision record already
exist under their own names, so there is no root `GLOSSARY.md` and no
`docs/adr/`. Do not create either.

## Before exploring, read these

- [`docs/guides/glossary.md`](../guides/glossary.md): shop, owner, and TaskBot
  terms. It lives in `docs/guides/` by owner decision DEC-013.
- [`docs/plans/2026-11-23-decisions.md`](../plans/2026-11-23-decisions.md):
  the numbered, append-only `DEC-nnn` log, which serves as the ADRs. Read the
  decisions that touch the area you work in; follow a row's link when the
  reasoning matters.
- [`docs/guides/where-to-look.md`](../guides/where-to-look.md): the code map
  that uses the glossary terms.

## Where new domain knowledge goes

- **A term:** add a row to the matching glossary table, following its columns.
  Shop texts stay in Indonesian, with the English meaning for reading.
- **A decision:** only the owner decides. Propose it in the
  [owner questions file](../plans/2026-11-26-plan-owner-questions-and-answers.md);
  after the owner answers, append the next `DEC-nnn` row with a link to the
  answer. Never edit or delete an earlier row; supersede it with a new one.

## Use the vocabulary, flag conflicts

Use established glossary terms in tickets, proposals, hypotheses, and tests.
A missing term means either invented language (reconsider) or a real gap (flag
it for domain modeling).

**Customer number.** In all documentation and API descriptions, write
"customer number" in English and "nomor kustomer" in Indonesian, with natural
plurals and grammar. Never use the older identity-number abbreviation as a
word. Keep a machine name only where readers must type or match it, such as a
key, command, path or API field. Paraphrase shop, GUI and status texts that
contain the abbreviation, mark them as summaries and link to the exact text in
the source.

If your output contradicts a decision, say so explicitly instead of silently
overriding it:

> _Contradicts DEC-012 (the API starts read-only and never starts a sale), but
> worth reopening because…_
