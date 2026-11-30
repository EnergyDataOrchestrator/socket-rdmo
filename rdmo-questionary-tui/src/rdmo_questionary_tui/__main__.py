"""Allow ``python -m rdmo_questionary_tui`` as an alternative entry point.

The packaged console script is ``rdmo-questionary-tui`` (see ``pyproject.toml``
``[project.scripts]``); this module mirrors it so the package is also runnable
without installing the script:

    python -m rdmo_questionary_tui --help
"""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
