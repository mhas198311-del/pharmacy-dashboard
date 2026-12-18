# H2O operations system — rules for anyone changing it

The live app is `system/` (Flask + Jinja + SQLAlchemy, deployed on Render from branch
`claude/project-thread-9hf6w1`). The Streamlit insurance dashboard at the repo root
(`app.py` + xlsx) is a separate, older tool: do not touch it.

## Before every push
- Run `python system/tests/test_all.py`; it must end with `ALL OK`. Add a check there for
  every new rule or screen, and for every bug fixed (so it cannot come back).
- Never push between :07 and :16 past any hour (UTC): the pharmacy PC syncs at :08 and a
  push restarts the server.

## How the code is laid out
- `app/routes/` web routes, one file per section, all on the same blueprint `main`
  (so `url_for("main.<function>")` never changes): `core` (login/home/app install),
  `screens` (data of every `/s/<name>` screen), `orders`, `suppliers`, `cheques`,
  `filing`, `lists`, `insurance`, `marketing`, `admin`, `settings`, `sync`.
  Shared names come from `routes/base.py`; a helper from another section is imported
  at the bottom of the file. A new feature goes in its section file only.
- `app/models.py` all tables. New columns need a line in `models.migrate()` (ALTER TABLE).
- `app/galaxy.py` read-only mirror of the pharmacy program (GalaxyRow); `galaxy.cached(fn)`
  recomputes after each sync. Galaxy is READ-ONLY, always.
- One module per section: `orders.py`, `matching.py`/`pricelists.py`/`whmatch.py` (warehouse
  lists), `cheques.py`, `filing.py`, `insurance.py`, `staff.py`, `community.py`, `attach.py`
  (voice/photo/file), `msgs.py` (WhatsApp wording), `i18n.py` (English UI).
- Screens are templates in `app/templates/screens/` (fixed canvases: PC 1280x760, phone
  390x844). A new screen needs an entry in `app/screens_meta.json`.

## Conventions
- New Arabic UI text needs an English key in `app/i18n_en.json` (keys sorted, one per line).
- Any WhatsApp message goes through `msgs.text()` / `msgs.link()` with an entry in
  `msgs.TEXTS` (editable in PC settings).
- Buttons with real actions carry `data-real` (else interact.js shows a fake "✓ تم").
- Never name a dict key `items` that Jinja iterates; use `rows`.
- Fewest lines, stability first; reuse what exists before adding code.
- Business rules and decisions live in the agreements file kept with the project
  ("اتفاقات نظام H2O.md"); follow it.
