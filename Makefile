.PHONY: install lint test bench up down validate-cards dashboard

install:
	uv sync

lint:
	uv run ruff check .

test:
	uv run pytest -q

dashboard:
	cd apps/dashboard && npm install && npm run lint && npm test -- --run && npm run build

bench:
	uv run python scripts/make_comparison_plots.py

up:
	docker compose up -d

down:
	docker compose down

validate-cards:
	@fail=0; for f in experiments/model_cards/*.yaml; do \
		if uv run hepato model-card validate "$$f" >/dev/null 2>&1; then \
			echo "OK   $$f"; \
		else \
			echo "FAIL $$f"; fail=1; \
		fi; \
	done; \
	if [ $$fail -ne 0 ]; then exit 1; fi; \
	echo "all model cards valid"