# AGENTS.md

## Repository context

This repository is a multi-module Odoo project. Each top-level directory is an addon package, such as `sv_fe/`, `sv_caja/`, `sv_accounting/`, `sv_kardex/`, and `sv_partner/`. Treat each folder as an independent Odoo module with its own `__manifest__.py`, `__init__.py`, business logic, views, data files, and security configuration.

The codebase is not a single Python application; it is a collection of Odoo addons installed into a common Odoo instance. Most changes should be scoped to one addon unless the requirement explicitly spans multiple modules.

## Module conventions

- Every addon usually contains:
  - `__init__.py` for Python imports
  - `__manifest__.py` for metadata, dependencies, and loaded XML files
  - `models/` for business logic and Odoo model definitions
  - `views/` for XML view definitions and menu entries
  - `security/` for access groups/CSV rules
  - `data/` for master data, sequences, and installation records
  - `reports/` or `report/` for QWeb reports
  - `wizard/` for wizards when relevant

- The module definition should be checked before editing a feature: dependencies, version, and loaded files are declared in the module manifest.
- Odoo model code generally follows idiomatic patterns such as `from odoo import api, fields, models`, `_name`, `_description`, and field declaration methods.
- XML files are part of the install/update lifecycle. If a field or action is added in Python, the corresponding view or record XML often needs to be updated or the module may not expose the feature correctly.
- Many modules in this repo use Spanish names and UI text. Keep the existing naming style unless the task clearly requires new terminology.

## Working rules for AI coding agents

- Prefer minimal, module-scoped changes. Avoid broad refactors or edits across unrelated addon folders.
- Read the target addon manifest before changing behavior, especially the `depends` list and `data` list.
- Preserve Odoo compatibility with the module version already declared in the repo. The repo appears to target Odoo 16-style modules.
- When creating or changing models, also review access rights and security records. New models usually require entries in `security/ir.model.access.csv` and, in some cases, `security/security.xml`.
- When modifying data or sequences in `data/*.xml`, check whether the change is an installation record, a demo record, or a real production record. Keep changes safe and reversible.
- Respect existing patterns in adjacent modules before inventing new abstractions or APIs.
- If a change affects a user-facing report or wizard, inspect the matching XML and ensure IDs and references remain valid.
- Do not assume repo-wide tests exist. Validate with the narrowest relevant Odoo sanity checks available for the module being changed.

## Example: `sv_fe`

The `sv_fe` addon is a feature-rich electronic invoicing module. It includes:

- Python logic under `models/`
- XML view definitions under `views/`
- record data under `data/`
- reports under `reports/`
- security via `security/security.xml` and `security/ir.model.access.csv`

This module depends on `base`, `account`, `sv_accounting`, `sv_caja`, and `web` as declared in its `__manifest__.py`, so changes that add or remove model dependencies must be checked carefully.

## Safe change checklist

Before submitting a patch, confirm:

1. The change is in the correct addon folder.
2. The `__manifest__.py` still reflects the real dependencies and loaded files.
3. Any new model has matching security permissions.
4. XML IDs, menu entries, and record references remain consistent.
5. The patch is minimal and directly addresses the requested issue.

## Documentation

There is no project-level README in this workspace, so the module manifests and local source layout are the primary source of truth. When a task is unclear, inspect the nearest module and follow the existing Odoo conventions already used in the same folder.
