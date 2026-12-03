NAME := pepd
VERSION := $(shell python3 -c "import sys; sys.path.insert(0, 'src'); from common.config import __version__; print(__version__)")
RPMBUILD_DIR := $(CURDIR)/build/rpmbuild
DIST_DIR := $(CURDIR)/dist
STAGE_DIR := $(RPMBUILD_DIR)/SOURCES/$(NAME)-$(VERSION)

.PHONY: all rpm whl image test cov clean

all: rpm

test:
	PYTHONPATH=src pytest

cov:
	pytest --cov-report html --cov=src tests

# pyproject.toml => whl
whl:
	mkdir -p $(STAGE_DIR)/wheels
	@if command -v uv >/dev/null 2>&1; then \
		echo "Using uv to build wheel..."; \
		uv build --wheel --out-dir $(STAGE_DIR)/wheels; \
	else \
		echo "Building wheel with pip..."; \
		python3 -m pip wheel --no-deps -w $(STAGE_DIR)/wheels .; \
	fi
	python3 -m pip wheel -w $(STAGE_DIR)/wheels .

# whl, venv => RPM
rpm: clean whl
	@echo "Building $(NAME)-$(VERSION) RPM (venv + whl)..."
	mkdir -p $(RPMBUILD_DIR)/BUILD $(RPMBUILD_DIR)/RPMS $(RPMBUILD_DIR)/SOURCES $(RPMBUILD_DIR)/SPECS $(RPMBUILD_DIR)/SRPMS
	mkdir -p $(DIST_DIR)

	cp -r config packaging pyproject.toml $(STAGE_DIR)/
	tar -czf $(RPMBUILD_DIR)/SOURCES/$(NAME)-$(VERSION).tar.gz -C $(RPMBUILD_DIR)/SOURCES $(NAME)-$(VERSION)
	rm -rf $(STAGE_DIR)

	cp packaging/$(NAME).spec $(RPMBUILD_DIR)/SPECS/
	rpmbuild -bb \
		--define "_topdir $(RPMBUILD_DIR)" \
		--define "_version $(VERSION)" \
		$(RPMBUILD_DIR)/SPECS/$(NAME).spec

	find $(RPMBUILD_DIR)/RPMS -name "*.rpm" -exec cp {} $(DIST_DIR)/ \;
	@echo "=========================================="
	@echo "RPM successfully generated in $(DIST_DIR):"
	@ls -lh $(DIST_DIR)/*.rpm
	@echo "=========================================="

# docker
image:
	docker build -t registry.example.local/pepd/pepd:$(VERSION) -f packaging/Dockerfile .

clean:
	rm -rf $(CURDIR)/build $(DIST_DIR) ./htmlcov
