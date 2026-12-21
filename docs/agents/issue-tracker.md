# Issue tracker

Issues and specs live as Markdown files under `.scratch/<feature-slug>/`.

`.scratch/` is committed and `refido/TaskBot` is a public repository, so an
issue file becomes public once its branch is pushed. Treat it like any file
under `docs/`: no real customer numbers, credentials, shop account details, or
real-shop output. Use dummy-shop examples or describe the data instead.

Issues track work; they do not replace the plan records. Owner decisions still
go into the `DEC-nnn` log, findings into the F-number index, and evidence into
`docs/activities/` (see **Plan documents** in [AGENTS.md](../../AGENTS.md)).
An issue links to those records instead of copying them.

## Conventions

- Put the feature spec in `spec.md`.
- Put each implementation ticket in its own `issues/<NN>-<slug>.md`, starting
  at `01`. Never combine tickets in one file.
- Record triage state in a `Status:` line near the top of each ticket. Use
  the strings in [Triage labels](triage-labels.md).
- Append discussion under `## Comments`.

To publish to the tracker, create the spec or ticket file at its designated
path, creating the directory if needed. To fetch a ticket, read the referenced
file; the user normally passes its path or number.

## Wayfinder

- Keep the map in `.scratch/<effort>/map.md` with Notes, Decisions so far,
  and Fog sections. Store child tickets in `issues/<NN>-<slug>.md`, with the
  question in the body.
- Record each ticket's type in a `Type:` line using `research`, `prototype`,
  `grilling`, or `task`.
- Record dependencies in a `Blocked by:` line listing ticket numbers.
  A ticket is unblocked when all listed tickets are resolved.
- Pick the lowest-numbered open, unblocked, unclaimed ticket. Claim it by
  setting its status to `claimed` and saving before any other work.
- Resolve a ticket by appending its answer under `## Answer`, setting its
  status to `resolved`, and adding a one-line gist with a link to the map's
  Decisions so far.
