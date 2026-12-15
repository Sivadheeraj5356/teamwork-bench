.PHONY: status validate lint test test-verified test-drafts check

status:
	uv run python scripts/check_contracts.py status

validate:
	uv run python scripts/check_contracts.py validate

lint:
	uv run python scripts/check_contracts.py lint

test-verified:
	uv run python scripts/check_contracts.py test --status verified

test-drafts:
	uv run python scripts/check_contracts.py test --status draft

test:
ifdef CONTRACT
	uv run python scripts/check_contracts.py test --contract "$(CONTRACT)"
else
	uv run python scripts/check_contracts.py test --status all
endif

check: validate lint
	uv run pytest tests/ -q
	uv run python scripts/check_contracts.py test --status all
