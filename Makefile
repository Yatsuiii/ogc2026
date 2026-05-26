PYTHON = PYTHONPATH=. python3

.PHONY: install test solve vis tune clean

install:
	pip install -r requirements.txt

test:
	pytest tests/ -v

solve:
	$(PYTHON) scripts/solve.py --generate 50 --mode 2d --time-limit 30

vis:
	$(PYTHON) scripts/solve.py --generate 10 --mode 2d --time-limit 15 --vis
	@echo "saved solution.png"

lns:
	$(PYTHON) scripts/solve.py --generate 50 --mode 2d --time-limit 30 --lns --lns-iters 30

tune:
	$(PYTHON) scripts/tune.py --n-blocks 30 --n-trials 20

clean:
	find . -name "*.pyc" -delete
	find . -name "__pycache__" -type d -exec rm -rf {} +
	rm -f solution.png
