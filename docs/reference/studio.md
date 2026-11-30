# `episteme-studio` Package Reference

Run-oriented workbench providing a FastAPI backend (`episteme_studio`) and React/TypeScript frontend for inspecting artifact DAGs, invalidation diffs, schema views, and human-in-the-loop curation workflows.

## Application Factory & Settings

::: episteme_studio.app.create_app
    options:
      show_root_heading: false
      show_root_toc_entry: false

::: episteme_studio.settings.StudioSettings
    options:
      show_root_heading: false
      show_root_toc_entry: false

## Domain Contracts

`episteme-studio` separates pure UI/API domain schemas (`episteme_studio.domain`) from execution adapters (`episteme_studio.adapters`) and reads shared pipeline contracts directly from `episteme_contracts`.
