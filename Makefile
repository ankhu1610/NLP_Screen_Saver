PYTHON ?= python
TARGETS := configure bootstrap up down seed etl-live check scan eval eval-offline e2e demo demo-alert local local-demo-alert schema gate-P0 gate-P1 gate-P2 gate-P3 gate-P4 gate-P5 gate-P6 gate-P7 gate-P8
.PHONY: $(TARGETS)
$(TARGETS):
	$(PYTHON) tools/project.py $@
