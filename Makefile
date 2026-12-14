.PHONY: install sintetico pipeline avaliar api test lint fmt limpar

install:
	pip install -e ".[dev]"

sintetico:
	python scripts/gerar_dados_sinteticos.py --n-contratacoes 1200 --seed 42

pipeline:
	python scripts/rodar_pipeline.py

avaliar:
	python scripts/rodar_avaliacao.py

api:
	uvicorn precos.api.main:app --reload --port 8000

test:
	pytest -q --cov=precos --cov-report=term-missing

lint:
	ruff check src tests scripts && mypy src

fmt:
	ruff format src tests scripts && ruff check --fix src tests scripts

limpar:
	rm -rf data/bronze/* data/silver/* data/gold/* && touch data/bronze/.gitkeep data/silver/.gitkeep data/gold/.gitkeep
