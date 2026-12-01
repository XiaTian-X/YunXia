PYTHON ?= .venv/bin/python
PROTOCOL_REPOSITORY ?= repositories/YunXia-Agreements

.PHONY: test check build skill-test deps-test agreements-check agreements-build skill-install

test:
	$(PYTHON) -B -m unittest discover -s tooling/tests -v

check:
	$(PYTHON) -B tooling/yunxia.py check --test

build:
	$(PYTHON) -B tooling/yunxia.py build

skill-test:
	$(PYTHON) -B -m unittest discover -s tooling/tests -p 'test_yunxia_skill.py' -v

deps-test:
	$(PYTHON) -B -m unittest discover -s tooling/tests -p 'test_ecosystem*.py' -v
	$(PYTHON) -B -m unittest discover -s tooling/tests -p 'test_gradle*.py' -v
	$(PYTHON) -B -m unittest discover -s tooling/tests -p 'test_swift_dependencies.py' -v
	$(PYTHON) -B -m unittest discover -s tooling/tests -p 'test_*locks.py' -v
	$(PYTHON) -B -m unittest discover -s tooling/tests -p 'test_lock_yaml.py' -v

agreements-check:
	$(PYTHON) -B tooling/yunxia.py check --repository $(PROTOCOL_REPOSITORY)

agreements-build: build

skill-install: build
	$(PYTHON) -B tooling/yunxia.py install --update
