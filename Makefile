# DATA INSIGHT AI — developer shortcuts
.PHONY: help install db db-pg seed demo api test workflows screenshots clean

help:
	@echo "make install      install python dependencies"
	@echo "make db           create the SQLite demo database (backend/data/data_insight.db)"
	@echo "make db-pg        create the schema + seed in PostgreSQL (\$$DATABASE_URL)"
	@echo "make demo         regenerate the offline UI snapshot (frontend/js/demo-data.js)"
	@echo "make api          run the API + web UI on http://localhost:8000"
	@echo "make test         API + agent tests (server is started automatically)"
	@echo "make workflows    rebuild the n8n JSON files from the generator"
	@echo "make screenshots  capture UI screenshots (needs: npm i playwright)"

install:
	pip install -r requirements.txt

db:
	python3 scripts/init_db.py --sqlite

db-pg:
	python3 scripts/init_db.py --postgres

demo:
	python3 scripts/build_demo_data.py

api:
	cd backend && python3 -m uvicorn app:app --host 0.0.0.0 --port 8000 --reload

test:
	python3 tests/test_api.py

workflows:
	python3 scripts/build_n8n_workflows.py
	python3 tests/validate_workflows.py

screenshots:
	node tests/screenshots.js

clean:
	rm -f backend/data/data_insight.db
	find . -name "__pycache__" -type d -prune -exec rm -rf {} +
