# War events

Noteworthy events and campaigns of the war, one record each, in
[`events.json`](events.json). Meant to be shown alongside the charts and in
their detail popout, behind a toggle. **Nothing in the frontend reads it yet.**
Edited by hand: no ingest, no DB, no R2 object, like the
[prisoner exchanges](../pow_exchanges/README.md).

So far it holds ceasefires only: the five in
[Mediazona's review](https://en.zona.media/article/2026/12/13/ceasefires)
(2023–2026) and the Christmas 2026 one. The fields are described in the file's
`_doc.fields`, the known gaps in `_doc.todo`.

## What counts as a ceasefire

A general halt to the fighting that at least one side declared and said it was
observing, whether or not it held. Left out: proposals the other side turned
down before they began, and partial truces (energy, a single town).

## Times

`start` and `end` are instants, not days, because ceasefires begin mid-day and
the datasets keep different calendars (Kyiv or Moscow). `end` is exclusive.
Code that marks whole days has to convert to the dataset's timezone and decide
how much of a day must be covered: in Kyiv time the Christmas 2026 ceasefire
starts at 23:01 on 23 December, a day of heavy strikes that should not be
marked.

## Adding an event

Append a record in `start` order, with a source for every field that states a
fact, each carrying a short verbatim `quote`. Prefer the announcement itself
(Russian MoD, Zelensky, Ukraine's General Staff on Telegram) for times and
terms. A new `type` may need fields of its own: add them to `_doc.fields`.
`src/data/events.test.ts` checks order, ids, times and sources.
